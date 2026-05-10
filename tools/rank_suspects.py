#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path

from fsdb_agent.pipeline import rank_suspects


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("rule_check", type=Path)
    parser.add_argument("--fail-signal", default=None)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    analysis = json.loads(args.rule_check.read_text(encoding="utf-8"))
    data = rank_suspects(analysis, args.fail_signal)
    text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    else:
        print(text, end="")


if __name__ == "__main__":
    main()

