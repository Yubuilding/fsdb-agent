#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description="Create a deterministic rule skeleton from a SPEC snippet.")
    parser.add_argument("spec", type=Path)
    parser.add_argument("--rule-name", default="manual_spec_rule")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    text = args.spec.read_text(encoding="utf-8", errors="replace")
    rule = {
        "rule_name": args.rule_name,
        "status": "DRAFT_NEEDS_ENGINEER_BINDING",
        "source_spec": str(args.spec),
        "signals": {},
        "check": text.strip(),
        "notes": [
            "Bind concrete signal paths before executing.",
            "LLM-generated or human-written rules must be checked by deterministic Python code.",
        ],
    }
    rendered = json.dumps(rule, indent=2, ensure_ascii=False) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered, encoding="utf-8")
    else:
        print(rendered, end="")


if __name__ == "__main__":
    main()

