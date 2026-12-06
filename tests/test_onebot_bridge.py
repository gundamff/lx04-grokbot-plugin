"""Offline unit and mock end-to-end tests for OneBot <-> Grok Bot webhook bridge."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any
from urllib import request as urlrequest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "python"))

from onebot_grokbot_bridge import (  # noqa: E402
    DEFAULT_REPLY_PORT,
    DEFAULT_WS_PORT,
    BridgeConfig,
    OneBotGrokBotBridge,
    ReplyInbox,
    extract_plain_text,
    is_placeholder,
    is_safe_turn_id,
    load_secrets,
    post_webhook,
)
from send_bridge_reply import deliver_reply  # noqa: E402
from stdlib_ws import connect_stdlib_ws  # noqa: E402


class TestHelpers(unittest.TestCase):
    def test_default_ports_avoid_astrbot_6200(self) -> None:
        self.assertEqual(DEFAULT_WS_PORT, 6201)
        self.assertNotEqual(DEFAULT_WS_PORT, 6200)
        self.assertEqual(DEFAULT_REPLY_PORT, 6202)

    def test_extract_plain_text_variants(self) -> None:
        self.assertEqual(
            extract_plain_text([{"type": "text", "data": {"text": "你好"}}, {"type": "image", "data": {}}]),
            "你好",
        )
        self.assertEqual(extract_plain_text("[CQ:at,qq=123] 早上好 &amp; &#91;测试&#93;"), "早上好 & [测试]")
        self.assertEqual(extract_plain_text({"type": "text", "data": {"text": "短句"}}), "短句")

    def test_placeholder_detection_and_effective_mode(self) -> None:
        self.assertTrue(is_placeholder(""))
        self.assertTrue(is_placeholder("REPLACE_WITH_ROUTINE_WEBHOOK_KEY"))
        self.assertTrue(is_placeholder("https://example.invalid/webhook/<ROUTINE_ID>"))
        self.assertFalse(is_placeholder("https://hooks.example.test/r/123"))

        placeholder_cfg = BridgeConfig(
            mode="auto",
            webhook_url="https://example.invalid/webhook/<ROUTINE_ID>",
            webhook_key="REPLACE_WITH_ROUTINE_WEBHOOK_KEY",
        )
        self.assertFalse(placeholder_cfg.has_valid_webhook)
        self.assertEqual(placeholder_cfg.effective_mode, "stub")

        real_cfg = BridgeConfig(
            mode="auto",
            webhook_url="https://hooks.example.test/r/123",
            webhook_key="real-secret-key",
        )
        self.assertTrue(real_cfg.has_valid_webhook)
        self.assertEqual(real_cfg.effective_mode, "webhook")

    def test_turn_id_validation(self) -> None:
        self.assertTrue(is_safe_turn_id("abc_123-XYZ"))
        self.assertFalse(is_safe_turn_id("../escape"))
        self.assertFalse(is_safe_turn_id("a/b"))
        self.assertFalse(is_safe_turn_id(""))


class TestSecrets(unittest.TestCase):
    def test_env_overrides_file_and_handles_utf8_bom(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "secrets.local.json"
            # Write with UTF-8 BOM to simulate Windows PowerShell Set-Content -Encoding UTF8.
            path.write_text(
                json.dumps({"webhook_url": "from-file", "webhook_key": "k", "reply_token": "rt"}),
                encoding="utf-8-sig",
            )
            os.environ["LX04_GROKBOT_WEBHOOK_URL"] = "from-env"
            try:
                data = load_secrets(path)
                self.assertEqual(data["webhook_url"], "from-env")
                self.assertEqual(data["webhook_key"], "k")
                self.assertEqual(data["reply_token"], "rt")
            finally:
                os.environ.pop("LX04_GROKBOT_WEBHOOK_URL", None)

    def test_invalid_json_raises_value_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "broken.json"
            path.write_text("{not valid json", encoding="utf-8")
            with self.assertRaises(ValueError):
                load_secrets(path)


class TestReplyInbox(unittest.IsolatedAsyncioTestCase):
    async def test_http_complete(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            inbox = ReplyInbox(Path(tmp))
            inbox.bind_loop(asyncio.get_running_loop())
            turn_id = "turn-unique-1"
            fut_task = asyncio.create_task(inbox.wait(turn_id, timeout=5))
            await asyncio.sleep(0.1)
            ok = await inbox.complete(turn_id, "答一句")
            self.assertTrue(ok)
            self.assertEqual(await fut_task, "答一句")

    async def test_file_drop_with_utf8_bom_and_reply_alias(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            inbox = ReplyInbox(base)
            inbox.bind_loop(asyncio.get_running_loop())
            turn_id = "turn-file-bom"
            fut_task = asyncio.create_task(inbox.wait(turn_id, timeout=5))
            await asyncio.sleep(0.1)
            reply_file = base / "replies" / f"{turn_id}.json"
            reply_file.write_text(
                json.dumps({"turn_id": turn_id, "reply": "文件回帖成功"}, ensure_ascii=False),
                encoding="utf-8-sig",
            )
            self.assertEqual(await fut_task, "文件回帖成功")


class _MockWebhookState:
    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.last_auth = ""
        self.last_body: dict[str, Any] | None = None
        self.status_code = 200
        self.response_body = '{"accepted":true}'
        self.reply_mode = "none"  # none | http | file
        self.reply_text = "你好，我是单位电脑助手。"
        self.reply_delay = 0.05


_WEBHOOK_STATE = _MockWebhookState()


class _MockWebhookHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:  # noqa: A003
        return

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode("utf-8") if length else "{}"
        payload = json.loads(raw) if raw else {}
        _WEBHOOK_STATE.last_auth = self.headers.get("Authorization", "")
        _WEBHOOK_STATE.last_body = payload

        status = _WEBHOOK_STATE.status_code
        resp_bytes = _WEBHOOK_STATE.response_body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(resp_bytes)))
        self.end_headers()
        self.wfile.write(resp_bytes)

        if status == 200 and _WEBHOOK_STATE.reply_mode in {"http", "file"}:
            mode = _WEBHOOK_STATE.reply_mode
            delay = _WEBHOOK_STATE.reply_delay
            text = _WEBHOOK_STATE.reply_text

            def _deliver() -> None:
                if delay > 0:
                    time.sleep(delay)
                turn_id = str(payload.get("turn_id") or "")
                if mode == "http":
                    deliver_reply(
                        turn_id,
                        text,
                        reply_url=str(payload["reply_http"]),
                        reply_file=None,
                    )
                elif mode == "file":
                    path = Path(str(payload["reply_file_hint"]))
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(
                        json.dumps({"turn_id": turn_id, "text": text}, ensure_ascii=False),
                        encoding="utf-8-sig",
                    )

            threading.Thread(target=_deliver, daemon=True).start()


class TestPostWebhook(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.server = HTTPServer(("127.0.0.1", 0), _MockWebhookHandler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self) -> None:
        _WEBHOOK_STATE.reset()

    def test_bearer(self) -> None:
        result = post_webhook(
            f"http://127.0.0.1:{self.port}/hook",
            "secret-key",
            {"user_text": "hi", "turn_id": "abc"},
        )
        self.assertTrue(result["ok"])
        self.assertEqual(_WEBHOOK_STATE.last_auth, "Bearer secret-key")
        assert _WEBHOOK_STATE.last_body is not None
        self.assertEqual(_WEBHOOK_STATE.last_body["user_text"], "hi")


class TestBridgeE2E(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.webhook_server = HTTPServer(("127.0.0.1", 0), _MockWebhookHandler)
        cls.webhook_port = cls.webhook_server.server_address[1]
        cls.webhook_thread = threading.Thread(target=cls.webhook_server.serve_forever, daemon=True)
        cls.webhook_thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.webhook_server.shutdown()
        cls.webhook_server.server_close()

    def setUp(self) -> None:
        _WEBHOOK_STATE.reset()

    async def test_stub_onebot_roundtrip_and_health(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = BridgeConfig(
                ws_host="127.0.0.1",
                ws_port=0,
                reply_host="127.0.0.1",
                reply_port=0,
                mode="stub",
                runtime_dir=Path(tmp),
            )
            bridge = OneBotGrokBotBridge(cfg)
            await bridge.start()
            try:
                self.assertGreater(bridge.bound_ws_port, 0)
                self.assertGreater(bridge.bound_reply_port, 0)

                conn = await connect_stdlib_ws(f"ws://127.0.0.1:{bridge.bound_ws_port}/ws")
                await asyncio.sleep(0.05)

                health = await asyncio.to_thread(
                    lambda: json.loads(
                        urlrequest.urlopen(
                            f"http://127.0.0.1:{bridge.bound_reply_port}/v1/health",
                            timeout=3,
                        ).read().decode("utf-8")
                    )
                )
                self.assertTrue(health["ok"])
                self.assertEqual(health["mode"], "stub")
                self.assertEqual(health["connected_clients"], 1)
                self.assertFalse(health["webhook_configured"])

                event = {
                    "post_type": "message",
                    "message_type": "private",
                    "user_id": 1,
                    "message": [{"type": "text", "data": {"text": "你好"}}],
                    "raw_message": "你好",
                }
                await conn.send(json.dumps(event, ensure_ascii=False))
                raw = await asyncio.wait_for(conn.recv(), timeout=5)
                packet = json.loads(raw)
                self.assertEqual(packet.get("action"), "send_private_msg")
                text = extract_plain_text(packet["params"]["message"])
                self.assertIn("webhook", text)
                await conn.close()
            finally:
                await bridge.stop()

    async def test_mock_webhook_http_roundtrip_private_and_ping_while_waiting(self) -> None:
        _WEBHOOK_STATE.reply_mode = "http"
        _WEBHOOK_STATE.reply_delay = 0.25
        _WEBHOOK_STATE.reply_text = "单位电脑助手收到，明早可以试聊。"

        with tempfile.TemporaryDirectory() as tmp:
            cfg = BridgeConfig(
                ws_host="127.0.0.1",
                ws_port=0,
                reply_host="127.0.0.1",
                reply_port=0,
                mode="auto",
                webhook_url=f"http://127.0.0.1:{self.webhook_port}/routine",
                webhook_key="mock-routine-key",
                access_token="onebot-tok",
                reply_timeout=5.0,
                runtime_dir=Path(tmp),
            )
            bridge = OneBotGrokBotBridge(cfg)
            await bridge.start()
            try:
                # Verify query-param access_token also works per OneBot v11 spec,
                # while reply HTTP does NOT mistakenly require OneBot's access_token.
                conn = await connect_stdlib_ws(
                    f"ws://127.0.0.1:{bridge.bound_ws_port}/ws?access_token=onebot-tok",
                    headers={"X-Self-ID": "100000001", "X-Client-Role": "Universal"},
                )
                await conn.send(
                    json.dumps(
                        {
                            "post_type": "meta_event",
                            "meta_event_type": "lifecycle",
                            "sub_type": "connect",
                        }
                    )
                )
                await conn.send(
                    json.dumps(
                        {
                            "post_type": "message",
                            "message_type": "private",
                            "user_id": 200000001,
                            "message": [{"type": "text", "data": {"text": "你好，你是谁"}}],
                            "raw_message": "你好，你是谁",
                        },
                        ensure_ascii=False,
                    )
                )
                # Send heartbeat + WS ping while webhook routine is still running.
                await conn.send(json.dumps({"post_type": "meta_event", "meta_event_type": "heartbeat"}))
                await conn.ping(b"keepalive")

                raw = await asyncio.wait_for(conn.recv(), timeout=5)
                packet = json.loads(raw)
                self.assertEqual(packet["action"], "send_private_msg")
                self.assertEqual(packet["params"]["user_id"], 200000001)
                self.assertEqual(
                    extract_plain_text(packet["params"]["message"]),
                    "单位电脑助手收到，明早可以试聊。",
                )
                self.assertEqual(_WEBHOOK_STATE.last_auth, "Bearer mock-routine-key")
                assert _WEBHOOK_STATE.last_body is not None
                self.assertIn(f":{bridge.bound_reply_port}/v1/reply", _WEBHOOK_STATE.last_body["reply_http"])
                await conn.close()
            finally:
                await bridge.stop()

    async def test_mock_webhook_group_and_file_drop_roundtrip(self) -> None:
        _WEBHOOK_STATE.reply_mode = "file"
        _WEBHOOK_STATE.reply_delay = 0.05
        _WEBHOOK_STATE.reply_text = "群聊文件回帖测试通过。"

        with tempfile.TemporaryDirectory() as tmp:
            cfg = BridgeConfig(
                ws_host="127.0.0.1",
                ws_port=0,
                reply_host="127.0.0.1",
                reply_port=0,
                mode="webhook",
                webhook_url=f"http://127.0.0.1:{self.webhook_port}/routine",
                webhook_key="mock-key",
                reply_timeout=5.0,
                runtime_dir=Path(tmp),
            )
            bridge = OneBotGrokBotBridge(cfg)
            await bridge.start()
            try:
                conn = await connect_stdlib_ws(f"ws://127.0.0.1:{bridge.bound_ws_port}/ws")
                await conn.send(
                    json.dumps(
                        {
                            "post_type": "message",
                            "message_type": "group",
                            "group_id": 9988,
                            "user_id": 7,
                            "message": [{"type": "text", "data": {"text": "群消息测试"}}],
                        },
                        ensure_ascii=False,
                    )
                )
                raw = await asyncio.wait_for(conn.recv(), timeout=5)
                packet = json.loads(raw)
                self.assertEqual(packet["action"], "send_group_msg")
                self.assertEqual(packet["params"]["group_id"], 9988)
                self.assertEqual(extract_plain_text(packet["params"]["message"]), "群聊文件回帖测试通过。")
                await conn.close()
            finally:
                await bridge.stop()

    async def test_webhook_error_and_timeout_replies(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = BridgeConfig(
                ws_host="127.0.0.1",
                ws_port=0,
                reply_host="127.0.0.1",
                reply_port=0,
                mode="webhook",
                webhook_url=f"http://127.0.0.1:{self.webhook_port}/routine",
                webhook_key="bad-key",
                reply_timeout=0.4,
                runtime_dir=Path(tmp),
            )
            bridge = OneBotGrokBotBridge(cfg)
            await bridge.start()
            try:
                conn = await connect_stdlib_ws(f"ws://127.0.0.1:{bridge.bound_ws_port}/ws")

                # 1) Webhook returns 401
                _WEBHOOK_STATE.status_code = 401
                await conn.send(
                    json.dumps(
                        {
                            "post_type": "message",
                            "message_type": "private",
                            "user_id": 1,
                            "message": "试一下密钥错误",
                        },
                        ensure_ascii=False,
                    )
                )
                packet1 = json.loads(await asyncio.wait_for(conn.recv(), timeout=5))
                self.assertIn("密钥", extract_plain_text(packet1["params"]["message"]))

                # 2) Webhook accepts (200) but routine never posts back -> timeout
                _WEBHOOK_STATE.reset()
                _WEBHOOK_STATE.reply_mode = "none"
                await conn.send(
                    json.dumps(
                        {
                            "post_type": "message",
                            "message_type": "private",
                            "user_id": 1,
                            "message": "试一下超时",
                        },
                        ensure_ascii=False,
                    )
                )
                packet2 = json.loads(await asyncio.wait_for(conn.recv(), timeout=5))
                self.assertIn("时限", extract_plain_text(packet2["params"]["message"]))
                await conn.close()
            finally:
                await bridge.stop()

    async def test_reconnect_fallback_delivery(self) -> None:
        _WEBHOOK_STATE.reply_mode = "http"
        _WEBHOOK_STATE.reply_delay = 0.25
        _WEBHOOK_STATE.reply_text = "重连后依然收到回复。"

        with tempfile.TemporaryDirectory() as tmp:
            cfg = BridgeConfig(
                ws_host="127.0.0.1",
                ws_port=0,
                reply_host="127.0.0.1",
                reply_port=0,
                mode="webhook",
                webhook_url=f"http://127.0.0.1:{self.webhook_port}/routine",
                webhook_key="mock-key",
                reply_timeout=5.0,
                runtime_dir=Path(tmp),
            )
            bridge = OneBotGrokBotBridge(cfg)
            await bridge.start()
            try:
                conn1 = await connect_stdlib_ws(f"ws://127.0.0.1:{bridge.bound_ws_port}/ws")
                await conn1.send(
                    json.dumps(
                        {
                            "post_type": "message",
                            "message_type": "private",
                            "user_id": 42,
                            "message": "测试重连投递",
                        },
                        ensure_ascii=False,
                    )
                )
                await asyncio.sleep(0.05)
                await conn1.close()
                conn2 = await connect_stdlib_ws(f"ws://127.0.0.1:{bridge.bound_ws_port}/ws")
                packet = json.loads(await asyncio.wait_for(conn2.recv(), timeout=5))
                self.assertEqual(extract_plain_text(packet["params"]["message"]), "重连后依然收到回复。")
                await conn2.close()
            finally:
                await bridge.stop()


class TestSendBridgeReplyHelper(unittest.TestCase):
    def test_file_fallback_when_http_unreachable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fallback = Path(tmp) / "replies" / "turn-fallback-1.json"
            result = deliver_reply(
                "turn-fallback-1",
                "回退写入文件",
                reply_url="http://127.0.0.1:1/v1/reply",
                reply_file=fallback,
                timeout=0.5,
            )
            self.assertTrue(result["ok"])
            self.assertEqual(result["transport"], "file")
            data = json.loads(fallback.read_text(encoding="utf-8"))
            self.assertEqual(data["text"], "回退写入文件")


class TestDocs(unittest.TestCase):
    def test_public_docs_boundaries(self) -> None:
        files = [
            ROOT / "README.md",
            ROOT / "docs" / "morning-try.md",
            ROOT / "docs" / "routine-prompt.md",
            ROOT / "docs" / "architecture.md",
            ROOT / "docs" / "agy-handoff-result.md",
            ROOT / "config" / "secrets.example.json",
            ROOT / "scripts" / "start_bridge.ps1",
        ]
        for path in files:
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("X08E", text, path)
            self.assertNotIn("Nabu", text, path)
            self.assertNotIn("家里 X1", text, path)
            self.assertNotIn("C:\\Users\\", text, path)
            self.assertNotIn("api2.cursor.sh", text, path)

        morning = (ROOT / "docs" / "morning-try.md").read_text(encoding="utf-8")
        self.assertIn("6201", morning)
        self.assertIn("6200", morning)
        self.assertIn("webhook", morning.lower())


if __name__ == "__main__":
    unittest.main()
