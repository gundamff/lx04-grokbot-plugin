"""Offline tests for OneBot <-> Grok Bot webhook bridge helpers."""

from __future__ import annotations

import asyncio
import json
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib import request as urlrequest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "python"))

from onebot_grokbot_bridge import (  # noqa: E402
    BridgeConfig,
    OneBotGrokBotBridge,
    ReplyInbox,
    extract_plain_text,
    load_secrets,
    post_webhook,
)
from stdlib_ws import StdlibWebSocketConnection, connect_stdlib_ws  # noqa: E402


class TestExtract(unittest.TestCase):
    def test_segments(self) -> None:
        self.assertEqual(
            extract_plain_text([{"type": "text", "data": {"text": "你好"}}]),
            "你好",
        )


class TestSecrets(unittest.TestCase):
    def test_env_overrides_file(self) -> None:
        path = ROOT / "runtime" / "tmp-secrets.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"webhook_url": "from-file", "webhook_key": "k"}), encoding="utf-8")
        import os

        os.environ["LX04_GROKBOT_WEBHOOK_URL"] = "from-env"
        try:
            data = load_secrets(path)
            self.assertEqual(data["webhook_url"], "from-env")
            self.assertEqual(data["webhook_key"], "k")
        finally:
            os.environ.pop("LX04_GROKBOT_WEBHOOK_URL", None)
            path.unlink(missing_ok=True)


class TestReplyInbox(unittest.IsolatedAsyncioTestCase):
    async def test_http_complete(self) -> None:
        import shutil
        base = ROOT / "runtime" / "test-inbox-fresh"
        if base.exists():
            shutil.rmtree(base)
        inbox = ReplyInbox(base)
        inbox.bind_loop(asyncio.get_running_loop())
        turn_id = "turn-unique-1"
        fut_task = asyncio.create_task(inbox.wait(turn_id, timeout=5))
        await asyncio.sleep(0.2)
        ok = await inbox.complete(turn_id, "答一句")
        self.assertTrue(ok)
        self.assertEqual(await fut_task, "答一句")


class _WebhookHandler(BaseHTTPRequestHandler):
    last_auth = ""
    last_body: dict | None = None

    def log_message(self, format: str, *args) -> None:  # noqa: A003
        return

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode("utf-8") if length else "{}"
        type(self).last_auth = self.headers.get("Authorization", "")
        type(self).last_body = json.loads(raw)
        body = b'{"accepted":true}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class TestPostWebhook(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.server = HTTPServer(("127.0.0.1", 0), _WebhookHandler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()

    def test_bearer(self) -> None:
        result = post_webhook(
            f"http://127.0.0.1:{self.port}/hook",
            "secret-key",
            {"user_text": "hi", "turn_id": "abc"},
        )
        self.assertTrue(result["ok"])
        self.assertEqual(_WebhookHandler.last_auth, "Bearer secret-key")
        assert _WebhookHandler.last_body is not None
        self.assertEqual(_WebhookHandler.last_body["user_text"], "hi")


class TestBridgeStubE2E(unittest.IsolatedAsyncioTestCase):
    async def test_stub_onebot_roundtrip(self) -> None:
        cfg = BridgeConfig(
            ws_host="127.0.0.1",
            ws_port=0,
            reply_host="127.0.0.1",
            reply_port=0,
            mode="stub",
            runtime_dir=ROOT / "runtime" / "stub-e2e",
        )
        # Pick free reply port
        probe = HTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
        cfg.reply_port = probe.server_address[1]
        probe.server_close()

        bridge = OneBotGrokBotBridge(cfg)
        await bridge.start()
        assert bridge._ws is not None
        ws_port = bridge._ws.bound_port
        try:
            conn = await connect_stdlib_ws(f"ws://127.0.0.1:{ws_port}/ws")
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


class TestDocs(unittest.TestCase):
    def test_morning_doc(self) -> None:
        text = (ROOT / "docs" / "morning-try.md").read_text(encoding="utf-8")
        self.assertIn("6201", text)
        self.assertIn("6200", text)
        self.assertIn("webhook", text.lower())
        self.assertNotIn("X08E", text)
        self.assertNotIn("Nabu", text)
        self.assertNotIn("家里 X1", text)


if __name__ == "__main__":
    unittest.main()
