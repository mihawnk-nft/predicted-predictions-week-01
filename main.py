"""Sandbox entrypoint for predicted-predictions-week-01 (program/v1).

Python 3.13, stdlib only, no network, no secrets. Validates PREDICTED.json
parses as JSON, then copies it byte-for-byte to /output/PREDICTED.json.
Live trading runs on the entrant's own machine via python/bot.py.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import sys


def main() -> int:
    bot_dir = Path(os.environ.get("MAKEFUN_BOT_DIR", "/bot"))
    if not (bot_dir / "PREDICTED.json").exists():
        bot_dir = Path(__file__).resolve().parent
    output_dir = Path(os.environ.get("MAKEFUN_OUTPUT_DIR", "/output"))
    src = bot_dir / "PREDICTED.json"
    try:
        json.loads(src.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"PREDICTED.json unreadable or invalid JSON: {exc}", file=sys.stderr)
        return 1
    output_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, output_dir / "PREDICTED.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
