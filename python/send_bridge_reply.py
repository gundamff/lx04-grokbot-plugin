#!/usr/bin/env python3
"""Deliver a spoken reply back to the local OneBot -> Grok Bot bridge.

Designed to be called by a Grok Bot webhook routine via Shell on the machine
running `onebot_grokbot_bridge.py` (or for manual local self-tests).

Tries HTTP POST to `http://127.0.0.1:6202/v1/reply` first; if HTTP fails and
a `--reply-file` (or `--runtime-dir`) is available, falls back to atomic JSON
file drop so the bridge's file poller still delivers the reply.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from pathlib import Path
from typing import Any
from urllib import error as urlerror
from urllib import request as urlrequest

try:
    from .onebot_grokbot_bridge import DEFAULT_REPLY_HOST, DEFAULT_REPLY_PORT, is_safe_turn_id, load_secrets
except ImportError:
    from onebot_grokbot_bridge import DEFAULT_REPLY_HOST, DEFAULT_REPLY_PORT, is_safe_turn_id, load_secrets


def _write_reply_file(path: Path, turn_id: str, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    tmp.write_text(json.dumps({"turn_id": turn_id, "text": text}, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def deliver_reply(
    turn_id: str,
    text: str,
    *,
    reply_url: str = f"http://{DEFAULT_REPLY_HOST}:{DEFAULT_REPLY_PORT}/v1/reply",
    reply_file: Path | None = None,
    reply_token: str = "",
    timeout: float = 10.0,
) -> dict[str, Any]:
    cleaned_id = (turn_id or "").strip()
    cleaned_text = (text or "").strip()
    if not is_safe_turn_id(cleaned_id):
        raise ValueError(f"Invalid turn_id: {turn_id!r}")
    if not cleaned_text:
        raise ValueError("Reply text must not be empty.")

    body = json.dumps({"turn_id": cleaned_id, "text": cleaned_text}, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json; charset=utf-8"}
    if reply_token.strip():
        headers["Authorization"] = f"Bearer {reply_token.strip()}"

    req = urlrequest.Request(reply_url, data=body, headers=headers, method="POST")
    http_error: str | None = None
    try:
        with urlrequest.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace").strip()
            parsed = json.loads(raw) if raw else {"ok": True}
            if isinstance(parsed, dict):
                parsed.setdefault("transport", "http")
                return parsed
            return {"ok": True, "transport": "http", "data": parsed}
    except urlerror.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace").strip()
        http_error = f"HTTP {exc.code}: {detail}"
    except Exception as exc:  # noqa: BLE001
        http_error = str(exc)

    if reply_file is not None:
        _write_reply_file(reply_file, cleaned_id, cleaned_text)
        return {
            "ok": True,
            "transport": "file",
            "turn_id": cleaned_id,
            "path": str(reply_file),
            "http_fallback_reason": http_error,
        }

    raise RuntimeError(f"Failed to POST reply to {reply_url}: {http_error}")


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Send a reply turn back to the local LX04 Grok Bot bridge.")
    p.add_argument("--turn-id", required=True, help="Turn ID from webhook payload")
    p.add_argument("--text", default="", help="Short spoken Chinese reply text")
    p.add_argument("--stdin", action="store_true", help="Read reply text from stdin (avoids shell quoting issues)")
    p.add_argument(
        "--url",
        default=f"http://{DEFAULT_REPLY_HOST}:{DEFAULT_REPLY_PORT}/v1/reply",
        help="Bridge reply HTTP URL (default http://127.0.0.1:6202/v1/reply)",
    )
    p.add_argument("--reply-file", default="", help="Optional fallback JSON file path")
    p.add_argument("--runtime-dir", default="runtime", help="Runtime dir used for fallback file if --reply-file unset")
    p.add_argument("--no-file-fallback", action="store_true", help="Do not write fallback file if HTTP fails")
    p.add_argument("--secrets", default="config/secrets.local.json", help="Optional secrets JSON for reply_token")
    p.add_argument("--timeout", type=float, default=10.0)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    text = sys.stdin.read() if args.stdin else args.text
    secrets: dict[str, Any] = {}
    secrets_path = Path(args.secrets)
    if secrets_path.is_file():
        secrets = load_secrets(secrets_path)
    reply_token = str(secrets.get("reply_token") or os.environ.get("LX04_BRIDGE_REPLY_TOKEN") or "")

    fallback_file: Path | None = None
    if not args.no_file_fallback:
        if args.reply_file:
            fallback_file = Path(args.reply_file)
        else:
            fallback_file = Path(args.runtime_dir) / "replies" / f"{args.turn_id.strip()}.json"

    result = deliver_reply(
        args.turn_id,
        text,
        reply_url=args.url,
        reply_file=fallback_file,
        reply_token=reply_token,
        timeout=float(args.timeout),
    )
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        raise SystemExit(1) from exc
