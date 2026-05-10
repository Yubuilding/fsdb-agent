#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path

from fsdb_agent.pipeline import fsdb_report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", required=True, type=Path)
    parser.add_argument("--signals", required=True, type=Path)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()

    data = fsdb_report(args.out_dir, args.signals, execute=args.execute)
    print(json.dumps(data, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

