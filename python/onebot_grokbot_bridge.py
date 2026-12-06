#!/usr/bin/env python3
"""OneBot v11 reverse-WS bridge -> Grok Bot webhook routine (LX04 morning path).

Real Grok Bot inbound path (documented): a routine with a *webhook* trigger.
This process:
  1. Speaks standard OneBot v11 reverse WebSocket on a *parallel* port
     (default 6201) so an existing AstrBot reverse-WS (often 6200) stays intact.
  2. On each private/group message from lx04-onebot, POSTs JSON to the routine
     webhook with Authorization: Bearer <key>.
  3. Waits for the routine run to POST the spoken reply back to this machine's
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
import time
import uuid
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib import error as urlerror
from urllib import request as urlrequest

from stdlib_ws import StdlibWebSocketConnection, StdlibWebSocketServer

logger = logging.getLogger("onebot_grokbot_bridge")

_CQ_TAG_RE = re.compile(r"\[CQ:[^\]]+\]")
DEFAULT_WS_HOST = "0.0.0.0"
DEFAULT_WS_PORT = 6201
DEFAULT_REPLY_HOST = "127.0.0.1"
DEFAULT_REPLY_PORT = 6202
DEFAULT_TIMEOUT = 90.0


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
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            data.update(raw)
    # Env wins over file.
    for key, env in (
        ("webhook_url", "LX04_GROKBOT_WEBHOOK_URL"),
        ("webhook_key", "LX04_GROKBOT_WEBHOOK_KEY"),
        ("access_token", "LX04_ONEBOT_ACCESS_TOKEN"),
        ("speaker_apk_base_url", "LX04_SPEAKER_APK_BASE_URL"),
    ):
        val = os.environ.get(env, "").strip()
        if val:
            data[key] = val
    return data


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
    reply_timeout: float = DEFAULT_TIMEOUT
    runtime_dir: Path = Path("runtime")
    speaker_apk_base_url: str = ""

    @property
    def effective_mode(self) -> str:
        if self.mode == "stub":
            return "stub"
        if self.mode == "webhook":
            return "webhook"
        # auto
        if self.webhook_url and self.webhook_key:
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

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    async def register(self, turn_id: str) -> asyncio.Future[str]:
        async with self._lock:
            fut = asyncio.get_running_loop().create_future()
            self._pending[turn_id] = fut
            return fut

    async def complete(self, turn_id: str, text: str) -> bool:
        cleaned = (text or "").strip()
        if not cleaned:
            return False
        async with self._lock:
            fut = self._pending.get(turn_id)
            if fut is None or fut.done():
                # Persist anyway for debugging / late writers.
                path = self._replies_dir / f"{turn_id}.json"
                path.write_text(
                    json.dumps({"turn_id": turn_id, "text": cleaned, "late": True}, ensure_ascii=False),
                    encoding="utf-8",
                )
                return False
            fut.set_result(cleaned)
            path = self._replies_dir / f"{turn_id}.json"
            path.write_text(
                json.dumps({"turn_id": turn_id, "text": cleaned}, ensure_ascii=False),
                encoding="utf-8",
            )
            return True

    def complete_threadsafe(self, turn_id: str, text: str) -> None:
        loop = self._loop
        if loop is None:
            raise RuntimeError("ReplyInbox loop not bound")
        asyncio.run_coroutine_threadsafe(self.complete(turn_id, text), loop)

    async def wait(self, turn_id: str, timeout: float) -> str:
        fut = await self.register(turn_id)
        # Also poll file drop in case the routine wrote via Shell without HTTP.
        async def _poll_file() -> None:
            path = self._replies_dir / f"{turn_id}.json"
            deadline = time.time() + timeout
            while time.time() < deadline and not fut.done():
                if path.is_file():
                    try:
                        data = json.loads(path.read_text(encoding="utf-8"))
                        text = str(data.get("text") or "").strip()
                        if text:
                            await self.complete(turn_id, text)
                            return
                    except Exception:
                        pass
                await asyncio.sleep(0.4)

        poll_task = asyncio.create_task(_poll_file())
        try:
            return await asyncio.wait_for(asyncio.shield(fut), timeout=timeout)
        finally:
            poll_task.cancel()
            async with self._lock:
                self._pending.pop(turn_id, None)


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
    access_token: str = ""


class ReplyHandler(BaseHTTPRequestHandler):
    server: ReplyHTTPServer  # type: ignore[assignment]

    def log_message(self, format: str, *args) -> None:  # noqa: A003
        logger.info("reply-http " + format, *args)

    def _check_auth(self) -> bool:
        expected = (self.server.access_token or "").strip()
        if not expected:
            return True
        got = self.headers.get("Authorization", "").strip()
        if got == f"Bearer {expected}" or got == expected:
            return True
        self.send_response(401)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"ok":false,"error":"unauthorized"}')
        return False

    def do_GET(self) -> None:  # noqa: N802
        if self.path.split("?", 1)[0] in {"/v1/health", "/health"}:
            body = json.dumps({"ok": True, "service": "lx04-grokbot-bridge-reply"}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(404)
        self.end_headers()

    def do_POST(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path not in {"/v1/reply", "/reply"}:
            self.send_response(404)
            self.end_headers()
            return
        if not self._check_auth():
            return
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode("utf-8") if length else "{}"
        try:
            data = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            data = {}
        turn_id = str(data.get("turn_id") or data.get("id") or "").strip()
        text = str(data.get("text") or data.get("reply") or "").strip()
        if not turn_id or not text:
            body = b'{"ok":false,"error":"turn_id and text required"}'
            self.send_response(400)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.server.inbox.complete_threadsafe(turn_id, text)
        body = json.dumps({"ok": True, "turn_id": turn_id}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class OneBotGrokBotBridge:
    def __init__(self, config: BridgeConfig) -> None:
        self.config = config
        self.inbox = ReplyInbox(config.runtime_dir)
        self._ws: StdlibWebSocketServer | None = None
        self._http: ReplyHTTPServer | None = None
        self._http_thread = None
        self._echo_seq = 0

    def _authorized(self, headers: dict[str, str]) -> bool:
        expected = (self.config.access_token or "").strip()
        if not expected:
            return True
        got = headers.get("authorization", "").strip()
        return got == f"Bearer {expected}" or got == expected

    async def start(self) -> None:
        loop = asyncio.get_running_loop()
        self.inbox.bind_loop(loop)
        self._http = ReplyHTTPServer((self.config.reply_host, self.config.reply_port), ReplyHandler)
        self._http.inbox = self.inbox
        self._http.access_token = self.config.access_token
        import threading

        self._http_thread = threading.Thread(target=self._http.serve_forever, daemon=True)
        self._http_thread.start()
        self._ws = StdlibWebSocketServer(self.config.ws_host, self.config.ws_port, self._handle_conn)
        await self._ws.start()
        mode = self.config.effective_mode
        logger.info(
            "bridge up mode=%s onebot_ws=ws://%s:%s/ws reply_http=http://%s:%s/v1/reply",
            mode,
            self.config.ws_host,
            self._ws.bound_port,
            self.config.reply_host,
            self.config.reply_port,
        )
        if mode == "stub":
            logger.warning(
                "webhook_url/key missing — stub replies only. "
                "Fill LX04_GROKBOT_WEBHOOK_URL + LX04_GROKBOT_WEBHOOK_KEY (or secrets.local.json) for Grok Bot."
            )

    async def stop(self) -> None:
        if self._ws is not None:
            await self._ws.stop()
            self._ws = None
        if self._http is not None:
            self._http.shutdown()
            self._http.server_close()
            self._http = None

    async def _handle_conn(self, conn: StdlibWebSocketConnection) -> None:
        if not self._authorized(conn.request_headers):
            logger.warning("rejected WS client: bad Authorization")
            await conn.close()
            return
        logger.info("OneBot client connected path=%s", conn.request_path)
        try:
            while True:
                raw = await conn.recv()
                packet = json.loads(raw)
                if not isinstance(packet, dict):
                    continue
                if "status" in packet and "retcode" in packet:
                    continue
                post_type = packet.get("post_type")
                if post_type == "meta_event":
                    continue
                if post_type != "message":
                    continue
                user_text = extract_plain_text(packet.get("message", packet.get("raw_message", "")))
                if not user_text:
                    continue
                reply_text = await self._answer(user_text, packet)
                await self._send_onebot_reply(conn, packet, reply_text)
        except Exception as exc:
            logger.debug("client closed: %s", exc)
        finally:
            await conn.close()

    async def _answer(self, user_text: str, packet: dict[str, Any]) -> str:
        mode = self.config.effective_mode
        if mode == "stub":
            return (
                "Grok Bot 桥已在本机就绪，但还没配 webhook。请在 Grok Bot 里建 webhook 例程，"
                "把 URL 和密钥写入本机忽略的 secrets，再把 OneBot 指到本桥端口后重试。"
            )
        turn_id = uuid.uuid4().hex
        reply_url = f"http://{self.config.reply_host}:{self.config.reply_port}/v1/reply"
        payload = {
            "source": "lx04-grokbot-bridge",
            "turn_id": turn_id,
            "user_text": user_text,
            "message_type": packet.get("message_type", "private"),
            "user_id": packet.get("user_id"),
            "reply_http": reply_url,
            "reply_file_hint": str((self.config.runtime_dir / "replies" / f"{turn_id}.json").resolve()),
            "speaker_apk_base_url": self.config.speaker_apk_base_url,
            "instructions": (
                "Reply in short spoken Chinese for an LX04 4-inch speaker. "
                "Then deliver the reply by POSTing JSON "
                '{"turn_id":"<turn_id>","text":"<reply>"} to reply_http '
                "from the work computer (Shell on that machine), "
                "or write the same JSON to reply_file_hint. "
                "Do not put secrets in chat."
            ),
        }
        logger.info("webhook fire turn_id=%s text=%r", turn_id, user_text[:80])
        result = await asyncio.to_thread(
            post_webhook,
            self.config.webhook_url,
            self.config.webhook_key,
            payload,
            timeout=30.0,
        )
        if not result.get("ok"):
            logger.error("webhook failed: %s", result)
            return (
                "已经收到你的话，但呼叫单位电脑助手失败了。请检查 webhook 例程是否已启用，"
                "以及本机 secrets 里的地址和密钥是否正确。"
            )
        try:
            return await self.inbox.wait(turn_id, self.config.reply_timeout)
        except asyncio.TimeoutError:
            logger.error("reply timeout turn_id=%s", turn_id)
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
        self._echo_seq += 1
        msg_type = packet.get("message_type", "private")
        if msg_type == "group":
            action = "send_group_msg"
            params = {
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
        await conn.send(json.dumps(api_call, ensure_ascii=False))


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="LX04 OneBot -> Grok Bot webhook bridge")
    p.add_argument("--host", default=DEFAULT_WS_HOST, help="OneBot reverse-WS bind host")
    p.add_argument("--port", type=int, default=DEFAULT_WS_PORT, help="OneBot reverse-WS port (default 6201)")
    p.add_argument("--reply-host", default=DEFAULT_REPLY_HOST)
    p.add_argument("--reply-port", type=int, default=DEFAULT_REPLY_PORT)
    p.add_argument("--mode", choices=("auto", "webhook", "stub"), default="auto")
    p.add_argument("--secrets", default="config/secrets.local.json")
    p.add_argument("--runtime-dir", default="runtime")
    p.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)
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
