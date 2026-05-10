#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path

from fsdb_agent.pipeline import gen_report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", required=True, type=Path)
    parser.add_argument("--out-dir", required=True, type=Path)
    args = parser.parse_args()

    out = args.out_dir
    report = gen_report(
        out,
        args.case,
        json.loads((out / "case_summary.json").read_text(encoding="utf-8")),
        json.loads((out / "fail_window.json").read_text(encoding="utf-8")),
        json.loads((out / "topology_trace.json").read_text(encoding="utf-8")),
        json.loads((out / "fsdb_extract.json").read_text(encoding="utf-8")),
        json.loads((out / "rule_check.json").read_text(encoding="utf-8")),
        json.loads((out / "suspect_ranking.json").read_text(encoding="utf-8")),
    )
    print(report)


if __name__ == "__main__":
    main()
