#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path

from fsdb_agent.pipeline import plan_window


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("case_summary", type=Path)
    parser.add_argument("--pre-window", default="1000ns")
    parser.add_argument("--post-window", default="100ns")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    data = json.loads(args.case_summary.read_text(encoding="utf-8"))
    window = plan_window(data, args.pre_window, args.post_window)
    text = json.dumps(window, indent=2, ensure_ascii=False) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    else:
        print(text, end="")


if __name__ == "__main__":
    main()

