#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path

from fsdb_agent.pipeline import fallback_topology


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--top", default=None)
    parser.add_argument("--signal", required=True)
    parser.add_argument("--depth", type=int, default=3)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    data = fallback_topology(args.top, args.signal, args.depth)
    text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    else:
        print(text, end="")


if __name__ == "__main__":
    main()

