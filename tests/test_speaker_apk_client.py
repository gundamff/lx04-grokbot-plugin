"""Offline unit tests for the Grok Bot companion helpers (no real speaker required)."""

from __future__ import annotations

import json
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "python"))

from speaker_apk_client import (  # noqa: E402
    SpeakerApkClient,
    chunk_tts_text,
    normalize_speaker_apk_url,
    normalize_speaker_orb_state,
)


class TestHelpers(unittest.TestCase):
    def test_normalize_url_adds_default_port(self) -> None:
        self.assertEqual(
            normalize_speaker_apk_url("http://192.168.1.80"),
            "http://192.168.1.80:8876",
        )

    def test_normalize_orb_state(self) -> None:
        self.assertEqual(normalize_speaker_orb_state("thinking"), "thinking")
        self.assertEqual(normalize_speaker_orb_state("happy"), "speaking")
        self.assertEqual(normalize_speaker_orb_state("???"), "idle")

    def test_chunk_tts_text(self) -> None:
        chunks = chunk_tts_text(
            "这是第一句比较完整的内容。这是第二句同样需要单独成段的内容。这是第三句收尾。",
            max_chars=12,
        )
        self.assertGreaterEqual(len(chunks), 2)
        self.assertTrue(all(chunks))


class _Handler(BaseHTTPRequestHandler):
    last_path = ""
    last_body: dict | None = None

    def log_message(self, format: str, *args) -> None:  # noqa: A003
        return

    def do_GET(self) -> None:  # noqa: N802
        type(self).last_path = self.path
        body = json.dumps({"ok": True, "speaking": False, "orb_state": "idle"}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode("utf-8") if length else ""
        type(self).last_path = self.path
        type(self).last_body = json.loads(raw) if raw else {}
        body = json.dumps({"ok": True, "path": self.path}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class TestSpeakerApkClientHttp(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.server = HTTPServer(("127.0.0.1", 0), _Handler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()

    def test_health_and_speak(self) -> None:
        client = SpeakerApkClient(f"http://127.0.0.1:{self.port}", timeout=2.0)
        health = client.health()
        self.assertTrue(health.get("ok"))
        self.assertEqual(_Handler.last_path, "/v1/health")
        spoke = client.speak("你好", user_text="test", source="grokbot")
        self.assertTrue(spoke.get("ok"))
        self.assertEqual(_Handler.last_path, "/v1/speak")
        assert _Handler.last_body is not None
        self.assertEqual(_Handler.last_body.get("text"), "你好")
        self.assertEqual(_Handler.last_body.get("source"), "grokbot")


class TestRepoBoundary(unittest.TestCase):
    def test_skill_files_exist(self) -> None:
        for name in ("lx04-speaker-ux", "lx04-proactive-speak", "lx04-grokbot-setup"):
            skill = ROOT / "skills" / name / "SKILL.md"
            self.assertTrue(skill.is_file(), skill)
            text = skill.read_text(encoding="utf-8")
            self.assertTrue(text.startswith("---\n"))
            self.assertIn("name:", text)
            self.assertIn("description:", text)

    def test_no_license_file_yet(self) -> None:
        self.assertFalse((ROOT / "LICENSE").exists())

    def test_readme_states_scaffold(self) -> None:
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertTrue("脚手架" in readme or "桥" in readme)
        self.assertIn("lx04-onebot", readme)
        self.assertIn("8876", readme)
        self.assertNotIn("X08E", readme)
        self.assertNotIn("Nabu", readme)


if __name__ == "__main__":
    unittest.main()
