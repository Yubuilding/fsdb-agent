#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path

from fsdb_agent.pipeline import fsdb_extract


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", required=True, type=Path)
    parser.add_argument("--out-dir", required=True, type=Path)
    parser.add_argument("--signals", required=True, type=Path)
    parser.add_argument("--window", required=True, type=Path)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()

    window = json.loads(args.window.read_text(encoding="utf-8"))
    data = fsdb_extract(args.case, args.out_dir, args.signals, window, execute=args.execute)
    print(json.dumps(data, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

