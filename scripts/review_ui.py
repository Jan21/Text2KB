#!/usr/bin/env python
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from text2kb.review_app import create_app


def main() -> int:
    parser = argparse.ArgumentParser(description="Run local review UI for Text2KB artifacts.")
    parser.add_argument("--vault", type=Path, default=Path("text2kb_vault"))
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    uvicorn.run(create_app(args.vault), host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
