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
    parser.add_argument("--signal", action="append", default=[], help="Additional signal path to dump. May be repeated.")
    parser.add_argument("--signal-list", type=Path, default=None, help="Text file with one additional signal path per line.")
    parser.add_argument(
        "--signal-group",
        action="append",
        default=[],
        choices=["hsm1b_tsv_io", "hsm1b_command"],
        help="Project signal bundle to add around the fail signal/top.",
    )
    parser.add_argument("--depth", type=int, default=3, help="Fan-in trace depth target.")
    parser.add_argument("--pre-window", default="1000ns", help="Time before fail event.")
    parser.add_argument("--post-window", default="100ns", help="Time after fail event.")
    parser.add_argument("--rtl-root", type=Path, default=None, help="RTL source root for source-based fan-in fallback.")
    parser.add_argument("--remote-fsdb", default=None, help="Remote FSDB path to use directly instead of rsyncing case/fail.fsdb.")
    parser.add_argument("--remote-kdb", default=None, help="Remote simv.daidir path to use directly for Verdi trace.")
    parser.add_argument("--remote-case", default=None, help="Remote prepared case directory containing fail.fsdb/simv.daidir.")
    parser.add_argument(
        "--execute-tools",
        action="store_true",
        help="Actually run generated EDA tool scripts when available. Default only generates commands.",
    )
    parser.add_argument(
        "--remote",
        default=None,
        help="SSH alias (e.g. yiandisk) for running VCS/Verdi remotely. Requires --execute-tools.",
    )
    args = parser.parse_args()

    result = run_pipeline(
        case_dir=args.case,
        out_dir=args.out,
        top=args.top,
        fail_signal=args.fail_signal,
        extra_signals=args.signal,
        signal_list=args.signal_list,
        signal_groups=args.signal_group,
        depth=args.depth,
        pre_window=args.pre_window,
        post_window=args.post_window,
        rtl_root=args.rtl_root,
        execute_tools=args.execute_tools,
        remote_host=args.remote,
        remote_fsdb=args.remote_fsdb,
        remote_kdb=args.remote_kdb,
        remote_case=args.remote_case,
    )
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
