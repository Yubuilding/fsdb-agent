#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path

from fsdb_agent.pipeline import run_pipeline


def main() -> None:
    parser = argparse.ArgumentParser(description="Build a focused VCS/Verdi/FSDB debug package.")
    parser.add_argument("--case", required=True, type=Path, help="Case directory containing sim.log and optional fail.fsdb.")
    parser.add_argument("--out", type=Path, default=Path("debug_out"), help="Output debug directory.")
    parser.add_argument("--top", default=None, help="DUT top instance, for example tb_top.u_dut.")
    parser.add_argument("--fail-signal", default=None, help="Known failing signal path.")
    parser.add_argument("--depth", type=int, default=3, help="Fan-in trace depth target.")
    parser.add_argument("--pre-window", default="1000ns", help="Time before fail event.")
    parser.add_argument("--post-window", default="100ns", help="Time after fail event.")
    parser.add_argument(
        "--execute-tools",
        action="store_true",
        help="Actually run generated EDA tool scripts when available. Default only generates commands.",
    )
    args = parser.parse_args()

    result = run_pipeline(
        case_dir=args.case,
        out_dir=args.out,
        top=args.top,
        fail_signal=args.fail_signal,
        depth=args.depth,
        pre_window=args.pre_window,
        post_window=args.post_window,
        execute_tools=args.execute_tools,
    )
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

