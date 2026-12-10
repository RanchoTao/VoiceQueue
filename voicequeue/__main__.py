"""python -m voicequeue [--port 8765] [--data ./data] [--no-browser]"""
from __future__ import annotations

import argparse
from pathlib import Path

from .config import load_dotenv
from .server import serve


def main() -> None:
    ap = argparse.ArgumentParser(prog="voicequeue", description="AI 学你说话写推文，你审一个队列，它按时发。")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--data", type=Path, default=Path("data"), help="数据目录（数据库和设置），默认 ./data")
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()
    load_dotenv(Path(".env"))
    serve(args.data, args.port, not args.no_browser)


if __name__ == "__main__":
    main()
