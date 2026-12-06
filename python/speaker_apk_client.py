#!/usr/bin/env python3
"""Pure-stdlib client for the LX04 speaker APK LAN API (:8876).

Public endpoints (老爱桌面 / lx04-onebot device APK):
  GET  /v1/health
  POST /v1/show-orb
  POST /v1/speak
  POST /v1/stop

Host :8875 is assist-only and is intentionally not used as the public
proactive-speak entry. No third-party deps; safe to run without installing
lx04-onebot as a Python package.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from typing import Any

DEFAULT_SPEAKER_APK_PORT = 8876
DEFAULT_SPEAKER_APK_BASE_URL = "http://127.0.0.1:8876"
_SPEAKER_ORB_STATES = frozenset({"idle", "listening", "thinking", "speaking", "error"})


def normalize_speaker_apk_url(
    speaker_url: str,
    *,
    default_port: int = DEFAULT_SPEAKER_APK_PORT,
) -> str:
    """Normalize a Speaker APK LAN base URL (defaulting to port 8876)."""
    raw = (speaker_url or "").strip()
    if not raw:
        raise ValueError("speaker_url is required (e.g. http://192.168.1.80:8876)")
    if not raw.startswith(("http://", "https://")):
        raw = f"http://{raw}"
    trimmed = raw.rstrip("/")
    scheme_sep = trimmed.find("://")
    authority = trimmed[scheme_sep + 3 :]
    if "/" in authority:
        authority = authority.split("/", 1)[0]
    if ":" not in authority:
        return f"{trimmed[: scheme_sep + 3]}{authority}:{default_port}"
    return f"{trimmed[: scheme_sep + 3]}{authority}"


def normalize_speaker_orb_state(hint: str) -> str:
    cleaned = (hint or "").strip().lower()
    if cleaned in _SPEAKER_ORB_STATES:
        return cleaned
    if cleaned == "happy":
        return "speaking"
    if cleaned == "sad":
        return "error"
    return "idle"


def chunk_tts_text(text: str, max_chars: int = 80) -> list[str]:
    """Split long replies into sentence-aware chunks suitable for speaker TTS."""
    cleaned = (text or "").strip()
    if not cleaned:
        return []
    limit = max(16, int(max_chars))
    chunks: list[str] = []
    buf = ""
    for ch in cleaned:
        buf += ch
        if len(buf) >= limit and ch in "。！？；\n.!?;":
            chunks.append(buf.strip())
            buf = ""
    if buf.strip():
        chunks.append(buf.strip())
    return chunks


class SpeakerApkClient:
    """HTTP client for http://<speaker-ip>:8876/v1/*."""

    def __init__(self, speaker_url: str = DEFAULT_SPEAKER_APK_BASE_URL, *, timeout: float = 30.0) -> None:
        self.base_url = normalize_speaker_apk_url(speaker_url)
        self.timeout = float(timeout)

    def _request_json(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        data = None
        headers: dict[str, str] = {}
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json; charset=utf-8"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace").strip()
                parsed = json.loads(raw) if raw else {}
                return parsed if isinstance(parsed, dict) else {"ok": True, "data": parsed}
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace").strip()
            detail = body or str(exc)
            try:
                parsed = json.loads(body)
                if isinstance(parsed, dict):
                    detail = str(parsed.get("detail") or parsed.get("error") or detail)
            except Exception:
                pass
            raise RuntimeError(f"Speaker APK HTTP {exc.code} on {method} {path}: {detail}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            raise RuntimeError(f"Speaker APK unreachable at {self.base_url}: {reason}") from exc

    def health(self) -> dict[str, Any]:
        return self._request_json("GET", "/v1/health")

    def show_orb(
        self,
        *,
        state: str = "thinking",
        subtitle: str | None = None,
        user_text: str | None = None,
        keep_orb: bool = True,
        source: str = "grokbot",
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "state": normalize_speaker_orb_state(state),
            "keep_orb": bool(keep_orb),
            "source": source,
        }
        if subtitle is not None:
            payload["subtitle"] = subtitle
        if user_text is not None:
            payload["user_text"] = user_text
        return self._request_json("POST", "/v1/show-orb", payload)

    def speak(
        self,
        text: str = "",
        *,
        audio_url: str | None = None,
        reply_text: str | None = None,
        user_text: str | None = None,
        subtitle: str | None = None,
        keep_orb: bool = True,
        state: str | None = None,
        source: str = "grokbot",
    ) -> dict[str, Any]:
        if not (text or "").strip() and not (audio_url or "").strip():
            raise ValueError("Either text or audio_url must be provided")
        payload: dict[str, Any] = {
            "keep_orb": bool(keep_orb),
            "source": source,
        }
        if text:
            payload["text"] = text
        if audio_url:
            payload["audio_url"] = audio_url
        if reply_text is not None:
            payload["reply_text"] = reply_text
        if subtitle is not None:
            payload["subtitle"] = subtitle
        if user_text is not None:
            payload["user_text"] = user_text
        if state:
            payload["state"] = normalize_speaker_orb_state(state)
        return self._request_json("POST", "/v1/speak", payload)

    def stop(self) -> dict[str, Any]:
        return self._request_json("POST", "/v1/stop", {})


def _print_json(data: dict[str, Any]) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="LX04 speaker APK :8876 helper (Grok Bot companion)")
    parser.add_argument(
        "--base-url",
        default=DEFAULT_SPEAKER_APK_BASE_URL,
        help="Speaker APK LAN base URL (default http://127.0.0.1:8876)",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("health", help="GET /v1/health")

    p_show = sub.add_parser("show-orb", help="POST /v1/show-orb")
    p_show.add_argument("--state", default="thinking")
    p_show.add_argument("--subtitle", default=None)
    p_show.add_argument("--user-text", default=None)
    p_show.add_argument("--no-keep-orb", action="store_true")

    p_speak = sub.add_parser("speak", help="POST /v1/speak")
    p_speak.add_argument("--text", default="")
    p_speak.add_argument("--audio-url", default=None)
    p_speak.add_argument("--reply-text", default=None)
    p_speak.add_argument("--user-text", default="Grok Bot")
    p_speak.add_argument("--subtitle", default=None)
    p_speak.add_argument("--state", default=None)
    p_speak.add_argument("--no-keep-orb", action="store_true")

    sub.add_parser("stop", help="POST /v1/stop")

    p_chunk = sub.add_parser("chunk", help="Preview local TTS sentence chunks (offline)")
    p_chunk.add_argument("--text", required=True)
    p_chunk.add_argument("--max-chars", type=int, default=80)

    args = parser.parse_args(argv)
    if args.cmd == "chunk":
        _print_json({"chunks": chunk_tts_text(args.text, max_chars=args.max_chars)})
        return 0

    client = SpeakerApkClient(args.base_url)
    if args.cmd == "health":
        _print_json(client.health())
    elif args.cmd == "show-orb":
        _print_json(
            client.show_orb(
                state=args.state,
                subtitle=args.subtitle,
                user_text=args.user_text,
                keep_orb=not args.no_keep_orb,
            )
        )
    elif args.cmd == "speak":
        _print_json(
            client.speak(
                text=args.text,
                audio_url=args.audio_url,
                reply_text=args.reply_text,
                user_text=args.user_text,
                subtitle=args.subtitle,
                state=args.state,
                keep_orb=not args.no_keep_orb,
            )
        )
    elif args.cmd == "stop":
        _print_json(client.stop())
    else:
        parser.error(f"unknown command: {args.cmd}")
        return 2
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:  # noqa: BLE001 — CLI boundary
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
