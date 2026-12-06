#!/usr/bin/env python3
"""OneBot v11 reverse-WS bridge -> Grok Bot webhook routine (LX04 morning path).

Real Grok Bot inbound path (documented): a routine with a *webhook* trigger.
This process:
  1. Speaks standard OneBot v11 reverse WebSocket on a *parallel* port
     (default 6201) so an existing AstrBot reverse-WS (often 6200) stays intact.
  2. Keeps the WebSocket receive loop responsive (heartbeats, Ping/Pong, ACKs)
     while dispatching each message turn asynchronously.
  3. On each private/group message from lx04-onebot, POSTs JSON to the routine
     webhook with Authorization: Bearer <key>.
  4. Waits for the routine run to POST the spoken reply back to this machine's
     local HTTP /v1/reply (or drop a file under runtime/replies/), then returns
     that text to lx04-onebot as send_private_msg / send_group_msg so Path B TTS
     and laoai-orb keep working.

Secrets stay in env vars or gitignored config/secrets.local.json — never commit keys.
A 200 from the webhook only means the routine was *accepted*, not finished.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import re
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib import error as urlerror
from urllib import request as urlrequest
from urllib.parse import parse_qs, urlparse

try:
    from .stdlib_ws import StdlibWebSocketConnection, StdlibWebSocketServer
except ImportError:
    from stdlib_ws import StdlibWebSocketConnection, StdlibWebSocketServer

logger = logging.getLogger("onebot_grokbot_bridge")

_CQ_TAG_RE = re.compile(r"\[CQ:[^\]]+\]")
_SAFE_TURN_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
_PLACEHOLDER_MARKERS = (
    "REPLACE_WITH_",
    "<ROUTINE_ID>",
    "<YOUR_",
    "<WEBHOOK_",
    "<TOKEN>",
)
DEFAULT_WS_HOST = "0.0.0.0"
DEFAULT_WS_PORT = 6201
DEFAULT_REPLY_HOST = "127.0.0.1"
DEFAULT_REPLY_PORT = 6202
DEFAULT_TIMEOUT = 90.0
MAX_REPLY_BODY_BYTES = 1024 * 1024  # 1 MiB


def is_placeholder(value: str) -> bool:
    cleaned = (value or "").strip()
    if not cleaned:
        return True
    upper = cleaned.upper()
    return any(marker in upper for marker in _PLACEHOLDER_MARKERS)


def is_safe_turn_id(turn_id: str) -> bool:
    return bool(_SAFE_TURN_ID_RE.match((turn_id or "").strip()))


def extract_plain_text(message: Any) -> str:
    if isinstance(message, str):
        stripped = _CQ_TAG_RE.sub("", message)
        return (
            stripped.replace("&#91;", "[")
            .replace("&#93;", "]")
            .replace("&#44;", ",")
            .replace("&amp;", "&")
            .strip()
        )
    if isinstance(message, dict):
        if message.get("type") == "text":
            data = message.get("data", {})
            if isinstance(data, dict):
                return str(data.get("text", "")).strip()
        return ""
    if isinstance(message, list):
        parts: list[str] = []
        for seg in message:
            part = extract_plain_text(seg)
            if part:
                parts.append(part)
        return "".join(parts).strip()
    return ""


def load_secrets(path: Path | None) -> dict[str, Any]:
    data: dict[str, Any] = {}
    if path and path.is_file():
        try:
            raw = json.loads(path.read_text(encoding="utf-8-sig"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSON in secrets file {path}: {exc}") from exc
        if isinstance(raw, dict):
            data.update(raw)
    # Env wins over file.
    for key, env in (
        ("webhook_url", "LX04_GROKBOT_WEBHOOK_URL"),
        ("webhook_key", "LX04_GROKBOT_WEBHOOK_KEY"),
        ("access_token", "LX04_ONEBOT_ACCESS_TOKEN"),
        ("reply_token", "LX04_BRIDGE_REPLY_TOKEN"),
        ("speaker_apk_base_url", "LX04_SPEAKER_APK_BASE_URL"),
    ):
        val = os.environ.get(env, "").strip()
        if val:
            data[key] = val
    return data


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


@dataclass
class BridgeConfig:
    ws_host: str = DEFAULT_WS_HOST
    ws_port: int = DEFAULT_WS_PORT
    reply_host: str = DEFAULT_REPLY_HOST
    reply_port: int = DEFAULT_REPLY_PORT
    mode: str = "auto"  # auto | webhook | stub
    webhook_url: str = ""
    webhook_key: str = ""
    access_token: str = ""
    reply_token: str = ""
    reply_timeout: float = DEFAULT_TIMEOUT
    runtime_dir: Path = Path("runtime")
    speaker_apk_base_url: str = ""

    @property
    def has_valid_webhook(self) -> bool:
        url = (self.webhook_url or "").strip()
        key = (self.webhook_key or "").strip()
        if is_placeholder(url) or is_placeholder(key):
            return False
        return url.startswith(("http://", "https://"))

    @property
    def effective_mode(self) -> str:
        if self.mode == "stub":
            return "stub"
        if self.mode == "webhook":
            return "webhook"
        # auto
        if self.has_valid_webhook:
            return "webhook"
        return "stub"


class ReplyInbox:
    """Thread-safe turn_id -> Future[str] filled by HTTP /v1/reply or reply files."""

    def __init__(self, runtime_dir: Path) -> None:
        self._runtime_dir = runtime_dir
        self._replies_dir = runtime_dir / "replies"
        self._replies_dir.mkdir(parents=True, exist_ok=True)
        self._pending: dict[str, asyncio.Future[str]] = {}
        self._lock = asyncio.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None

    @property
    def pending_count(self) -> int:
        return len(self._pending)

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    async def prepare(self, turn_id: str) -> asyncio.Future[str]:
        if not is_safe_turn_id(turn_id):
            raise ValueError(f"Invalid turn_id: {turn_id!r}")
        async with self._lock:
            fut = asyncio.get_running_loop().create_future()
            self._pending[turn_id] = fut
            return fut

    async def register(self, turn_id: str) -> asyncio.Future[str]:
        return await self.prepare(turn_id)

    async def cancel(self, turn_id: str) -> None:
        async with self._lock:
            fut = self._pending.pop(turn_id, None)
            if fut is not None and not fut.done():
                fut.cancel()

    async def complete(self, turn_id: str, text: str) -> bool:
        cleaned = (text or "").strip()
        if not cleaned or not is_safe_turn_id(turn_id):
            return False
        async with self._lock:
            fut = self._pending.get(turn_id)
            path = self._replies_dir / f"{turn_id}.json"
            if fut is None or fut.done():
                # Persist anyway for debugging / late writers.
                _write_json_atomic(path, {"turn_id": turn_id, "text": cleaned, "late": True})
                return False
            fut.set_result(cleaned)
            _write_json_atomic(path, {"turn_id": turn_id, "text": cleaned})
            return True

    def complete_threadsafe(self, turn_id: str, text: str, *, timeout: float = 5.0) -> bool:
        loop = self._loop
        if loop is None:
            raise RuntimeError("ReplyInbox loop not bound")
        cf = asyncio.run_coroutine_threadsafe(self.complete(turn_id, text), loop)
        return bool(cf.result(timeout=timeout))

    async def wait_prepared(self, turn_id: str, fut: asyncio.Future[str], timeout: float) -> str:
        # Also poll file drop in case the routine wrote via Shell without HTTP.
        async def _poll_file() -> None:
            path = self._replies_dir / f"{turn_id}.json"
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline and not fut.done():
                if path.is_file():
                    try:
                        data = json.loads(path.read_text(encoding="utf-8-sig"))
                        if isinstance(data, dict) and not data.get("late"):
                            text = str(data.get("text") or data.get("reply") or "").strip()
                            if text:
                                await self.complete(turn_id, text)
                                return
                    except Exception:
                        pass
                await asyncio.sleep(0.25)

        poll_task = asyncio.create_task(_poll_file())
        try:
            return await asyncio.wait_for(asyncio.shield(fut), timeout=timeout)
        finally:
            poll_task.cancel()
            await asyncio.gather(poll_task, return_exceptions=True)
            async with self._lock:
                self._pending.pop(turn_id, None)

    async def wait(self, turn_id: str, timeout: float) -> str:
        fut = await self.prepare(turn_id)
        return await self.wait_prepared(turn_id, fut, timeout)


def post_webhook(url: str, key: str, payload: dict[str, Any], *, timeout: float = 30.0) -> dict[str, Any]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urlrequest.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "Authorization": f"Bearer {key}",
            "User-Agent": "lx04-grokbot-plugin/onebot-bridge",
        },
        method="POST",
    )
    try:
        with urlrequest.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return {"ok": True, "status": int(resp.status), "body": raw}
    except urlerror.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        return {"ok": False, "status": int(exc.code), "body": detail}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "status": 0, "body": str(exc)}


class ReplyHTTPServer(ThreadingHTTPServer):
    inbox: ReplyInbox
    reply_token: str = ""
    status_provider: Callable[[], dict[str, Any]] | None = None


class ReplyHandler(BaseHTTPRequestHandler):
    server: ReplyHTTPServer  # type: ignore[assignment]

    def log_message(self, format: str, *args) -> None:  # noqa: A003
        logger.info("reply-http " + format, *args)

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _check_auth(self) -> bool:
        expected = (self.server.reply_token or "").strip()
        if not expected:
            return True
        got = self.headers.get("Authorization", "").strip()
        if got == f"Bearer {expected}" or got == expected:
            return True
        self._send_json(401, {"ok": False, "error": "unauthorized"})
        return False

    def do_GET(self) -> None:  # noqa: N802
        if self.path.split("?", 1)[0] in {"/v1/health", "/health"}:
            payload: dict[str, Any] = {"ok": True, "service": "lx04-grokbot-bridge-reply"}
            if self.server.status_provider is not None:
                try:
                    payload.update(self.server.status_provider())
                except Exception as exc:  # noqa: BLE001
                    logger.debug("status_provider error: %s", exc)
            self._send_json(200, payload)
            return
        self._send_json(404, {"ok": False, "error": "not_found"})

    def do_POST(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path not in {"/v1/reply", "/reply"}:
            self._send_json(404, {"ok": False, "error": "not_found"})
            return
        if not self._check_auth():
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._send_json(400, {"ok": False, "error": "invalid Content-Length"})
            return
        if length < 0 or length > MAX_REPLY_BODY_BYTES:
            self._send_json(413, {"ok": False, "error": "payload too large"})
            return
        raw = self.rfile.read(length).decode("utf-8-sig", errors="replace") if length else "{}"
        try:
            data = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            self._send_json(400, {"ok": False, "error": "invalid json"})
            return
        if not isinstance(data, dict):
            self._send_json(400, {"ok": False, "error": "json object required"})
            return
        turn_id = str(data.get("turn_id") or data.get("id") or "").strip()
        text = str(data.get("text") or data.get("reply") or "").strip()
        if not turn_id or not text:
            self._send_json(400, {"ok": False, "error": "turn_id and text required"})
            return
        if not is_safe_turn_id(turn_id):
            self._send_json(400, {"ok": False, "error": "invalid turn_id format"})
            return
        try:
            delivered = self.server.inbox.complete_threadsafe(turn_id, text)
        except Exception as exc:  # noqa: BLE001
            logger.error("reply dispatch failed for turn_id=%s: %s", turn_id, exc)
            self._send_json(500, {"ok": False, "error": "internal_error"})
            return
        self._send_json(200, {"ok": True, "turn_id": turn_id, "delivered": delivered})


class OneBotGrokBotBridge:
    def __init__(self, config: BridgeConfig) -> None:
        self.config = config
        self.inbox = ReplyInbox(config.runtime_dir)
        self._ws: StdlibWebSocketServer | None = None
        self._http: ReplyHTTPServer | None = None
        self._http_thread: threading.Thread | None = None
        self._conns: list[StdlibWebSocketConnection] = []
        self._turn_tasks: set[asyncio.Task[None]] = set()
        self._echo_seq = 0
        self.bound_ws_port: int = config.ws_port
        self.bound_reply_port: int = config.reply_port

    def _status_snapshot(self) -> dict[str, Any]:
        open_conns = [c for c in self._conns if not c.is_closed]
        return {
            "mode": self.config.effective_mode,
            "ws_port": self.bound_ws_port,
            "reply_port": self.bound_reply_port,
            "webhook_configured": self.config.has_valid_webhook,
            "connected_clients": len(open_conns),
            "pending_turns": self.inbox.pending_count,
        }

    def _authorized(self, headers: dict[str, str], request_path: str = "/") -> bool:
        expected = (self.config.access_token or "").strip()
        if not expected:
            return True
        got = headers.get("authorization", "").strip()
        if got == f"Bearer {expected}" or got == expected:
            return True
        query = parse_qs(urlparse(request_path).query)
        token_vals = query.get("access_token", [])
        return any(val.strip() == expected for val in token_vals)

    def _latest_open_conn(self) -> StdlibWebSocketConnection | None:
        for conn in reversed(self._conns):
            if not conn.is_closed:
                return conn
        return None

    async def start(self) -> None:
        loop = asyncio.get_running_loop()
        self.inbox.bind_loop(loop)
        self._http = ReplyHTTPServer((self.config.reply_host, self.config.reply_port), ReplyHandler)
        self.bound_reply_port = int(self._http.server_address[1])
        self._http.inbox = self.inbox
        self._http.reply_token = self.config.reply_token
        self._http.status_provider = self._status_snapshot

        self._http_thread = threading.Thread(target=self._http.serve_forever, daemon=True)
        self._http_thread.start()
        self._ws = StdlibWebSocketServer(self.config.ws_host, self.config.ws_port, self._handle_conn)
        self.bound_ws_port = await self._ws.start()
        mode = self.config.effective_mode
        logger.info(
            "bridge up mode=%s onebot_ws=ws://%s:%s/ws reply_http=http://%s:%s/v1/reply",
            mode,
            self.config.ws_host,
            self.bound_ws_port,
            self.config.reply_host,
            self.bound_reply_port,
        )
        if mode == "stub":
            logger.warning(
                "webhook_url/key missing or still placeholder — stub replies only. "
                "Fill LX04_GROKBOT_WEBHOOK_URL + LX04_GROKBOT_WEBHOOK_KEY (or config/secrets.local.json) for Grok Bot."
            )
        elif not self.config.has_valid_webhook:
            logger.warning(
                "mode=webhook forced, but webhook_url/key missing or still placeholder! "
                "Incoming messages will report a configuration error."
            )

    async def stop(self) -> None:
        for task in list(self._turn_tasks):
            if not task.done():
                task.cancel()
        if self._turn_tasks:
            await asyncio.gather(*list(self._turn_tasks), return_exceptions=True)
            self._turn_tasks.clear()
        if self._ws is not None:
            await self._ws.stop()
            self._ws = None
        self._conns.clear()
        if self._http is not None:
            self._http.shutdown()
            self._http.server_close()
            self._http = None

    async def _handle_conn(self, conn: StdlibWebSocketConnection) -> None:
        if not self._authorized(conn.request_headers, conn.request_path):
            logger.warning("rejected WS client: bad Authorization / access_token")
            await conn.close()
            return
        self._conns.append(conn)
        self_id = conn.request_headers.get("x-self-id", "-")
        role = conn.request_headers.get("x-client-role", "-")
        logger.info("OneBot client connected path=%s self_id=%s role=%s", conn.request_path, self_id, role)
        try:
            while True:
                raw = await conn.recv()
                try:
                    packet = json.loads(raw)
                except json.JSONDecodeError:
                    logger.debug("ignored non-JSON OneBot frame")
                    continue
                if not isinstance(packet, dict):
                    continue
                if "status" in packet and "retcode" in packet:
                    logger.debug("OneBot API ACK echo=%s status=%s", packet.get("echo"), packet.get("status"))
                    continue
                post_type = packet.get("post_type")
                if post_type == "meta_event":
                    logger.debug("OneBot meta_event=%s", packet.get("meta_event_type"))
                    continue
                if post_type != "message":
                    continue
                user_text = extract_plain_text(packet.get("message", packet.get("raw_message", "")))
                if not user_text:
                    continue
                # Dispatch asynchronously so the recv loop stays alive for Ping/Pong and heartbeats.
                task = asyncio.create_task(self._process_message(conn, packet, user_text))
                self._turn_tasks.add(task)
                task.add_done_callback(self._turn_tasks.discard)
        except Exception as exc:
            logger.info("OneBot client closed: %s", exc)
        finally:
            if conn in self._conns:
                self._conns.remove(conn)
            await conn.close()

    async def _process_message(
        self,
        conn: StdlibWebSocketConnection,
        packet: dict[str, Any],
        user_text: str,
    ) -> None:
        try:
            reply_text = await self._answer(user_text, packet)
            await self._send_onebot_reply(conn, packet, reply_text)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.error("error handling message turn: %s", exc)

    def _format_webhook_error_reply(self, status: int) -> str:
        if status in {401, 403}:
            return (
                "已经收到你的话，但单位电脑助手拒绝了这次呼叫。请检查本机 secrets 里的 "
                "webhook 密钥是否复制完整。"
            )
        if status == 404:
            return (
                "已经收到你的话，但 webhook 地址不存在。请核对例程面板里的 URL 是否填对。"
            )
        if status == 429:
            return (
                "已经收到你的话，但 Grok Bot 例程本小时触发次数到了上限，请稍后再试。"
            )
        return (
            "已经收到你的话，但呼叫单位电脑助手失败了。请检查 webhook 例程是否已启用，"
            "以及本机 secrets 里的地址和密钥是否正确。"
        )

    async def _answer(self, user_text: str, packet: dict[str, Any]) -> str:
        mode = self.config.effective_mode
        if mode == "stub":
            return (
                "Grok Bot 桥已在本机就绪，但还没配 webhook。请在 Grok Bot 里建 webhook 例程，"
                "把 URL 和密钥写入本机忽略的 secrets，再把 OneBot 指到本桥端口后重试。"
            )
        if not self.config.has_valid_webhook:
            return (
                "桥当前强制运行在 webhook 模式，但还没填写真实的 webhook 地址和密钥。"
                "请先完善本机 secrets 文件后再试。"
            )
        turn_id = uuid.uuid4().hex
        reply_url = f"http://{self.config.reply_host}:{self.bound_reply_port}/v1/reply"
        reply_file = str((self.config.runtime_dir / "replies" / f"{turn_id}.json").resolve())
        payload = {
            "source": "lx04-grokbot-bridge",
            "turn_id": turn_id,
            "user_text": user_text,
            "message_type": packet.get("message_type", "private"),
            "user_id": packet.get("user_id"),
            "group_id": packet.get("group_id"),
            "reply_http": reply_url,
            "reply_file_hint": reply_file,
            "reply_command_hint": (
                f'python python/send_bridge_reply.py --turn-id {turn_id} --url {reply_url} --text "<REPLY>"'
            ),
            "speaker_apk_base_url": self.config.speaker_apk_base_url,
            "instructions": (
                "Reply in short spoken Chinese (1-3 sentences, no complex Markdown) for an LX04 4-inch speaker. "
                "Then deliver the reply from the connected work computer by running reply_command_hint, "
                'or POSTing JSON {"turn_id":"<turn_id>","text":"<reply>"} to reply_http, '
                "or writing the same JSON to reply_file_hint. "
                "Never put secrets in chat or files."
            ),
        }
        # Prepare inbox BEFORE firing webhook to avoid any fast-reply race condition.
        fut = await self.inbox.prepare(turn_id)
        logger.info("webhook fire turn_id=%s text=%r", turn_id, user_text[:80])
        result = await asyncio.to_thread(
            post_webhook,
            self.config.webhook_url,
            self.config.webhook_key,
            payload,
            timeout=30.0,
        )
        if not result.get("ok"):
            await self.inbox.cancel(turn_id)
            status = int(result.get("status") or 0)
            body_preview = str(result.get("body") or "")[:200]
            logger.error("webhook failed turn_id=%s status=%s body=%r", turn_id, status, body_preview)
            return self._format_webhook_error_reply(status)
        try:
            reply_text = await self.inbox.wait_prepared(turn_id, fut, self.config.reply_timeout)
            logger.info("reply received turn_id=%s len=%d", turn_id, len(reply_text))
            return reply_text
        except asyncio.TimeoutError:
            logger.error("reply timeout turn_id=%s after %.1fs", turn_id, self.config.reply_timeout)
            return (
                "单位电脑助手好像已醒来，但回复没有在时限内回到音箱桥。请看例程运行记录，"
                "确认它有没有把回答 POST 回本机 reply 接口。"
            )

    async def _send_onebot_reply(
        self,
        conn: StdlibWebSocketConnection,
        packet: dict[str, Any],
        reply_text: str,
    ) -> None:
        target = conn if not conn.is_closed else self._latest_open_conn()
        if target is None:
            logger.warning("cannot deliver OneBot reply: no active OneBot client connected")
            return
        if target is not conn:
            logger.info("original WS closed during turn; delivering reply on latest active OneBot connection")
        self._echo_seq += 1
        msg_type = packet.get("message_type", "private")
        if msg_type == "group":
            action = "send_group_msg"
            params: dict[str, Any] = {
                "group_id": packet.get("group_id", 0),
                "message": [{"type": "text", "data": {"text": reply_text}}],
            }
        else:
            action = "send_private_msg"
            params = {
                "user_id": packet.get("user_id", 0),
                "message": [{"type": "text", "data": {"text": reply_text}}],
            }
        api_call = {"action": action, "params": params, "echo": f"grokbot-bridge-{self._echo_seq}"}
        await target.send(json.dumps(api_call, ensure_ascii=False))


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="LX04 OneBot -> Grok Bot webhook bridge")
    p.add_argument("--host", default=DEFAULT_WS_HOST, help="OneBot reverse-WS bind host (default 0.0.0.0)")
    p.add_argument("--port", type=int, default=DEFAULT_WS_PORT, help="OneBot reverse-WS port (default 6201)")
    p.add_argument("--reply-host", default=DEFAULT_REPLY_HOST, help="Local reply HTTP host (default 127.0.0.1)")
    p.add_argument("--reply-port", type=int, default=DEFAULT_REPLY_PORT, help="Local reply HTTP port (default 6202)")
    p.add_argument("--mode", choices=("auto", "webhook", "stub"), default="auto")
    p.add_argument("--secrets", default="config/secrets.local.json")
    p.add_argument("--runtime-dir", default="runtime")
    p.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT, help="Reply wait timeout in seconds (default 90)")
    p.add_argument("-v", "--verbose", action="store_true")
    return p


async def _amain(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    secrets = load_secrets(Path(args.secrets))
    cfg = BridgeConfig(
        ws_host=args.host,
        ws_port=args.port,
        reply_host=args.reply_host,
        reply_port=args.reply_port,
        mode=args.mode,
        webhook_url=str(secrets.get("webhook_url") or ""),
        webhook_key=str(secrets.get("webhook_key") or ""),
        access_token=str(secrets.get("access_token") or ""),
        reply_token=str(secrets.get("reply_token") or ""),
        reply_timeout=float(args.timeout),
        runtime_dir=Path(args.runtime_dir),
        speaker_apk_base_url=str(secrets.get("speaker_apk_base_url") or ""),
    )
    bridge = OneBotGrokBotBridge(cfg)
    await bridge.start()
    logger.info("press Ctrl+C to stop")
    try:
        while True:
            await asyncio.sleep(3600)
    except asyncio.CancelledError:
        pass
    finally:
        await bridge.stop()
    return 0


def main(argv: list[str] | None = None) -> None:
    try:
        raise SystemExit(asyncio.run(_amain(argv)))
    except KeyboardInterrupt:
        raise SystemExit(0) from None


if __name__ == "__main__":
    main()
