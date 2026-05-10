#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path

from fsdb_agent.pipeline import gen_verdi_tcl


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", required=True, type=Path)
    parser.add_argument("--signals", required=True, type=Path)
    parser.add_argument("--window", required=True, type=Path)
    parser.add_argument("--cursor", default=None)
    args = parser.parse_args()

    signals = [line.strip() for line in args.signals.read_text(encoding="utf-8").splitlines() if line.strip()]
    window = json.loads(args.window.read_text(encoding="utf-8"))
    path = gen_verdi_tcl(args.out_dir, signals, window, args.cursor)
    print(path)


if __name__ == "__main__":
    main()

