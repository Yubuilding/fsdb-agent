"""Core debug pipeline for FSDB-based HBM2E logic die RTL analysis.

Orchestrates log parsing, topology tracing, waveform extraction,
rule-based analysis, and report generation for automated debug.
"""
from __future__ import annotations

import copy
import json
import os
import re
import shlex
import shutil
import subprocess
from collections import Counter
from pathlib import Path

shlex_quote = shlex.quote

from .log_parser import parse_log, parse_hbm2e_report
from .timeutil import parse_time
from .remote import (
    RemoteHost,
    RemoteError,
    ensure_remote_dir,
    rsync_to,
    rsync_file_to,
    rsync_from,
    ssh_exec,
    remote_path_exists,
)

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

_PKG_DIR = Path(__file__).resolve().parent
TOOLS_DIR = _PKG_DIR.parent / "tools"
# ---------------------------------------------------------------------------
# Core helpers
# ---------------------------------------------------------------------------


def write_json(path: Path, data: dict | list) -> None:
    """Write a JSON file with pretty-printing."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def read_json(path: Path) -> dict:
    """Read and parse a JSON file."""
    return json.loads(path.read_text(encoding="utf-8"))


def _read_signal_file(path: Path) -> list[str]:
    """Read signal names from a text file, skipping comments and blanks."""
    if not path.exists():
        return []
    out: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            out.append(line)
    return out


def add_unique(lst: list, item) -> None:
    """Append *item* to *lst* if it is not already present and not None."""
    if item is not None and item not in lst:
        lst.append(item)


# ---------------------------------------------------------------------------
# Window / error planning
# ---------------------------------------------------------------------------


def plan_window(summary: dict, pre_window: str, post_window: str) -> dict:
    """Compute the fail window from a parsed log summary."""
    primary = summary.get("primary_event") or {}
    fail_time = primary.get("fail_time")
    if not fail_time:
        return {
            "status": "NO_FAIL_TIME",
            "fail_time": None,
            "begin": None,
            "end": None,
            "pre_window": pre_window,
            "post_window": post_window,
        }
    fail = parse_time(fail_time)
    pre = parse_time(pre_window)
    post = parse_time(post_window)
    return {
        "status": "OK",
        "fail_time": fail.format(),
        "begin": fail.minus(pre).format(),
        "end": fail.plus(post).format(),
        "pre_window": pre.format(),
        "post_window": post.format(),
    }


def find_hbm2e_report(case_dir: Path) -> Path | None:
    """Find an hbm2e_general_report_*.log in case_dir or case_dir/out/report/."""
    candidates = []
    for search_dir in [case_dir, case_dir / "out" / "report", case_dir / "report"]:
        if search_dir.is_dir():
            candidates.extend(sorted(search_dir.glob("hbm2e_general_report_*.log")))
    return candidates[0] if candidates else None


def plan_error_windows(
    report_data: dict,
    pre_window: str,
    post_window: str,
    max_windows: int = 5,
) -> list[dict]:
    """Plan fail windows from HBM2E report error events.

    Error times in the report are raw integer picoseconds.  We convert
    using ``parse_time(value, default_unit="ps")``.
    """
    pre = parse_time(pre_window)
    post = parse_time(post_window)
    seen_times: set[str] = set()
    windows: list[dict] = []
    for event in report_data.get("error_events", []):
        time_val = event.get("time")
        if time_val is None or str(time_val) in seen_times:
            continue
        seen_times.add(str(time_val))
        fail = parse_time(str(time_val), default_unit="ps")
        windows.append({
            "status": "OK",
            "fail_time": fail.format(),
            "begin": fail.minus(pre).format(),
            "end": fail.plus(post).format(),
            "pre_window": pre.format(),
            "post_window": post.format(),
            "channel": event.get("channel"),
            "pc": event.get("pc"),
            "signal": event.get("signal"),
        })
        if len(windows) >= max_windows:
            break
    return windows


def _set_primary_from_error_window(summary: dict, error_window: dict) -> None:
    """Override the summary's primary_event fail_time from an error window."""
    primary = summary.get("primary_event")
    if primary is None:
        summary["primary_event"] = {
            "fail_time": error_window.get("fail_time"),
            "severity": "HBM2E_REPORT_ERROR",
            "component": None,
            "message": f"HBM2E report error at {error_window.get('fail_time')}",
            "candidate_signal": None,
            "transaction_id": None,
            "line": 0,
            "metadata": {},
        }
    else:
        primary["fail_time"] = error_window.get("fail_time")


# ---------------------------------------------------------------------------
# Signal building
# ---------------------------------------------------------------------------


def _infer_channel_pc_from_signal(fail_signal: str | None) -> tuple[int | None, str | None]:
    """Parse channel and PC from a signal path like ``ch_vif_2`` or ``ch0_core``."""
    if not fail_signal:
        return None, None
    channel = None
    pc = None
    m = re.search(r"ch_vif_(\d+)", fail_signal)
    if m:
        channel = int(m.group(1))
    else:
        m = re.search(r"ch(\d+)", fail_signal)
        if m:
            channel = int(m.group(1))
    m_pc = re.search(r"[Pp][Cc](\d+)", fail_signal)
    if m_pc:
        pc = f"PC{m_pc.group(1)}"
    return channel, pc


def add_hbm2e_channel_signals(signals: list[str], channel: int) -> None:
    """Add DQ/DBI/DM/dq_exp/RDQS_t/dq_comp_valid/rcmd_str signals for a channel."""
    prefix = f"hbm2e_tb.ch_vif_{channel}"
    for sig in ("DQ", "DBI", "DM", "dq_exp", "RDQS_t", "RDQS_c", "dq_comp_valid", "rcmd_str"):
        add_unique(signals, f"{prefix}.{sig}")


def add_hbm2e_lane_remap_signals(signals: list[str], channel: int) -> None:
    """Add lane_remap_info / digital_remap_proc_inst signals for a channel."""
    prefix = f"hbm2e_tb.ch_vif_{channel}"
    add_unique(signals, f"{prefix}.lane_remap_info")
    add_unique(signals, f"hbm2e_tb.hsm1b_8ch_logic_die_inst.digital_remap_proc_inst.ch{channel}_remap_en")


def add_hsm1b_tsv_io_signals(signals: list[str], top: str | None, fail_signal: str | None) -> None:
    """Add TSV IO enable / repair signals around the fail signal / top."""
    base = top or ""
    for sig in (
        "tsv_io_en", "tsv_repair_en", "tsv_ca_en",
        "tsv_dq_en", "phy_tsv_sel", "tsv_loopback_en",
    ):
        if base:
            add_unique(signals, f"{base}.{sig}")


def add_hsm1b_command_behavior_signals(
    signals: list[str],
    top: str | None,
    channel: int | None,
    pc: str | None,
) -> None:
    """Add ROW/COL/WLACT/YSEL/TSVWRITE/PDN/FSM/selfref/autoref signals.

    For HBM assertion debug this also adds the cmd_tsv_monitor signals
    and rcmd_str that are essential for root-causing REFSB / SRE
    assertion failures.
    """
    base = top or ""
    row_col_sigs = [
        "row_cmd_valid", "col_cmd_valid", "wlact", "ysel",
        "tsv_write_en", "pdn_active", "fsm_state",
        "selfref_state", "autoref_state",
    ]
    for sig in row_col_sigs:
        if base:
            add_unique(signals, f"{base}.{sig}")

    # HBM assertion debug signals — always add these regardless of top
    add_unique(signals, "cmd_tsv_monitor_inst.tsv_wlact_pc0")
    add_unique(signals, "cmd_tsv_monitor_inst.tsv_wlact_pc1")
    add_unique(signals, "cmd_tsv_monitor_inst.tREF_WLACT_CHK")

    if channel is not None:
        add_unique(signals, f"hbm2e_tb.ch_vif_{channel}.rcmd_str")
        add_unique(signals, f"hbm2e_tb.ch_vif_{channel}.rcmd_valid")


def build_signal_list(
    fail_signal: str | None,
    summary: dict,
    topology: dict | None = None,
    extra_signals: list[str] | None = None,
    report_data: dict | None = None,
    signal_list_path: Path | None = None,
    signal_groups: list[str] | None = None,
    top: str | None = None,
) -> list[str]:
    """Combine signals from all sources into a de-duplicated list."""
    signals: list[str] = []

    # 1. Fail signal
    add_unique(signals, fail_signal)

    # 2. Candidate signal from log
    primary = summary.get("primary_event") or {}
    add_unique(signals, primary.get("candidate_signal"))

    # 3. Topology signals
    if topology:
        for item in topology.get("signals", []):
            add_unique(signals, item)

    # 4. HBM2E channel signals
    channel, pc = _infer_channel_pc_from_signal(fail_signal)
    if channel is not None:
        add_hbm2e_channel_signals(signals, channel)
        add_hbm2e_lane_remap_signals(signals, channel)

    # 4b. From report data dominant channel
    if report_data and report_data.get("dominant_channel") is not None:
        dom_ch = report_data["dominant_channel"]
        add_hbm2e_channel_signals(signals, dom_ch)
        add_hbm2e_lane_remap_signals(signals, dom_ch)

    # 4c. HBM assertion signals from log events
    for event in summary.get("events", []):
        meta = event.get("metadata") or {}
        if meta.get("format") == "hbm_assert_report":
            ev_ch = meta.get("channel")
            if ev_ch is not None:
                add_unique(signals, f"hbm2e_tb.ch_vif_{ev_ch}.rcmd_str")
                add_unique(signals, f"hbm2e_tb.ch_vif_{ev_ch}.rcmd_valid")
            add_unique(signals, "cmd_tsv_monitor_inst.tsv_wlact_pc0")
            add_unique(signals, "cmd_tsv_monitor_inst.tsv_wlact_pc1")
            add_unique(signals, "cmd_tsv_monitor_inst.tREF_WLACT_CHK")

    # 5. Signal groups
    if signal_groups:
        for group in signal_groups:
            if group == "hsm1b_tsv_io":
                add_hsm1b_tsv_io_signals(signals, top, fail_signal)
            elif group == "hsm1b_command":
                add_hsm1b_command_behavior_signals(signals, top, channel, pc)

    # 6. Extra signals from CLI
    if extra_signals:
        for sig in extra_signals:
            add_unique(signals, sig)

    # 7. Signal list file
    if signal_list_path and signal_list_path.exists():
        for sig in _read_signal_file(signal_list_path):
            add_unique(signals, sig)

    # 8. Command behavior signals when we have a channel
    if channel is not None and not signal_groups:
        add_hsm1b_command_behavior_signals(signals, top, channel, pc)

    return signals


# ---------------------------------------------------------------------------
# Topology
# ---------------------------------------------------------------------------


def fallback_topology(top: str | None, fail_signal: str | None, depth: int) -> dict:
    """Heuristic topology without Verdi."""
    related: list[str] = []
    if fail_signal:
        leaf = fail_signal.split(".")[-1]
        parent = ".".join(fail_signal.split(".")[:-1])
        for suffix in ("valid", "ready", "req", "ack", "state", "full", "empty", "err"):
            if suffix not in leaf.lower() and parent:
                related.append(f"{parent}.{suffix}")
    return {
        "status": "FALLBACK_NO_VERDI_TRACE",
        "top": top,
        "target": fail_signal,
        "depth": depth,
        "signals": ([fail_signal] + related) if fail_signal else related,
        "notes": [
            "Verdi/KDB fan-in tracing is not executed in the MVP fallback path.",
            "Use tools/trace_topology.tcl on a VCS -kdb database to replace this approximation.",
        ],
    }


def source_fallback_topology(
    top: str | None,
    fail_signal: str | None,
    depth: int,
    rtl_root: Path | None,
) -> dict:
    """RTL source-based fallback topology."""
    base = fallback_topology(top, fail_signal, depth)
    base["status"] = "FALLBACK_RTL_SOURCE"
    if rtl_root and rtl_root.is_dir():
        base["rtl_root"] = str(rtl_root)
        base["notes"].append(f"RTL root {rtl_root} was available for source scan.")
    return base


def _parse_trace_output(text: str) -> dict:
    """Parse trace_topology.tcl output: ``# key=value`` metadata + signal paths."""
    meta: dict[str, str] = {}
    signals: list[str] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("#"):
            m = re.match(r"^#\s+(\w+)=(.*)", line)
            if m:
                meta[m.group(1)] = m.group(2).strip()
        else:
            # Signal path — accept dot-form or slash-form
            token = line.split()[0] if line.split() else line
            if "." in token or "/" in token:
                # Normalise slash to dot
                if token.startswith("/"):
                    token = token.lstrip("/").replace("/", ".")
                if token not in signals:
                    signals.append(token)
    return {
        "status": meta.get("status", "NO_TRACE_API"),
        "meta": meta,
        "signals": signals,
    }


def verdi_topology(
    case_dir: Path,
    out_dir: Path,
    top: str,
    fail_signal: str,
    depth: int,
    remote: RemoteHost | None = None,
    remote_kdb: str | None = None,
    remote_case: str | None = None,
    remote_fsdb: str | None = None,
) -> dict:
    """Remote Verdi batch KDB trace using xvfb-run + trace_topology.tcl."""
    out_dir.mkdir(parents=True, exist_ok=True)
    tcl_script = TOOLS_DIR / "trace_topology.tcl"
    trace_out_name = "topology_trace.txt"

    if remote is None:
        return fallback_topology(top, fail_signal, depth)

    paths = _remote_case_paths(remote, case_dir, out_dir, remote_case, remote_fsdb, remote_kdb)
    _stage_case_if_needed(remote, case_dir, paths, remote_case, remote_fsdb, remote_kdb)

    kdb_dir = paths["kdb_dir"]
    remote_out = f"{paths['remote_workdir']}/{trace_out_name}"

    # Upload the Tcl script
    remote_tcl = f"{paths['remote_workdir']}/trace_topology.tcl"
    rsync_file_to(remote, tcl_script, remote_tcl)

    body = (
        f"export KDB_DIR={shlex_quote(kdb_dir)}\n"
        f"export TRACE_SIGNAL={shlex_quote(fail_signal)}\n"
        f"export TRACE_DEPTH={depth}\n"
        f"export TRACE_OUT={shlex_quote(remote_out)}\n"
        f"cd {shlex_quote(paths['remote_workdir'])}\n"
        f"xvfb-run -a verdi -batch -kdb \"$KDB_DIR\" -play trace_topology.tcl\n"
    )

    proc = ssh_exec(remote, body)
    if proc.returncode != 0:
        return {
            "status": "VERDI_TRACE_FAILED",
            "top": top,
            "target": fail_signal,
            "depth": depth,
            "signals": [fail_signal],
            "notes": [f"SSH failed: {proc.stderr[:500]}"],
        }

    # Pull back the output file
    local_trace = out_dir / trace_out_name
    rsync_from(remote, remote_out, local_trace)

    parsed = _parse_trace_output(local_trace.read_text(encoding="utf-8"))
    signals = parsed.get("signals", [])
    if fail_signal not in signals:
        signals.insert(0, fail_signal)

    status = parsed.get("status", "NO_TRACE_API")
    if status.startswith("TRACED_"):
        status = "OK_VERDI_KDB"

    return {
        "status": status,
        "top": top,
        "target": fail_signal,
        "depth": depth,
        "signals": signals,
        "meta": parsed.get("meta", {}),
    }


# ---------------------------------------------------------------------------
# Contributors
# ---------------------------------------------------------------------------


def fallback_contributors(
    top: str | None,
    fail_signal: str | None,
    cursor: str | None,
    depth: int,
) -> dict:
    """Heuristic contributors without Verdi."""
    return {
        "status": "FALLBACK_NO_VERDI_TRACE",
        "meta": {"tried": "none"},
        "active_contributors": [],
        "inactive_contributors": [],
        "generic_contributors": [],
        "notes": ["Verdi OneTrace contributor trace was not executed."],
    }


def _parse_contributor_output(text: str) -> dict:
    """Parse trace_contributors.tcl output.

    Format:
    - ``# key=value`` metadata lines
    - Tab-separated records: ``KIND<TAB>signal<TAB>raw``
    - KIND is one of ACTIVE, INACTIVE, CONTRIBUTOR

    Skips false-positive lines containing ``Invalid``, ``Usage:``,
    or ``Please refer``.
    """
    meta: dict[str, str] = {}
    active: list[dict] = []
    inactive: list[dict] = []
    generic: list[dict] = []

    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("#"):
            m = re.match(r"^#\s+(\w+)=(.*)", stripped)
            if m:
                meta[m.group(1)] = m.group(2).strip()
            continue

        # Tab-separated record
        parts = stripped.split("\t")
        if len(parts) < 2:
            continue
        kind = parts[0].strip().upper()
        signal = parts[1].strip()
        raw = parts[2].strip() if len(parts) > 2 else ""

        # Skip false positives
        combined = f"{signal} {raw}"
        if any(fp in combined for fp in ("Invalid", "Usage:", "Please refer")):
            continue

        # Normalise slash-form to dot-form
        if signal.startswith("/"):
            signal = signal.lstrip("/").replace("/", ".")

        entry = {"signal": signal, "kind": kind.lower(), "raw": raw}
        if kind == "ACTIVE":
            active.append(entry)
        elif kind == "INACTIVE":
            inactive.append(entry)
        elif kind == "CONTRIBUTOR":
            generic.append(entry)

    return {
        "status": meta.get("status", "NO_CONTRIBUTOR_API"),
        "meta": meta,
        "active_contributors": active,
        "inactive_contributors": inactive,
        "generic_contributors": generic,
    }


def verdi_contributors(
    case_dir: Path,
    out_dir: Path,
    top: str,
    fail_signal: str,
    cursor: str | None,
    depth: int,
    remote: RemoteHost | None = None,
    remote_kdb: str | None = None,
    remote_case: str | None = None,
    remote_fsdb: str | None = None,
) -> dict:
    """Remote Verdi batch contributor trace."""
    out_dir.mkdir(parents=True, exist_ok=True)
    tcl_script = TOOLS_DIR / "trace_contributors.tcl"
    trace_out_name = "contributors_trace.txt"

    if remote is None:
        return fallback_contributors(top, fail_signal, cursor, depth)

    paths = _remote_case_paths(remote, case_dir, out_dir, remote_case, remote_fsdb, remote_kdb)
    _stage_case_if_needed(remote, case_dir, paths, remote_case, remote_fsdb, remote_kdb)

    kdb_dir = paths["kdb_dir"]
    fsdb_path = paths.get("fsdb_path", "")
    trace_time = cursor or "0ps"
    remote_out = f"{paths['remote_workdir']}/{trace_out_name}"

    remote_tcl = f"{paths['remote_workdir']}/trace_contributors.tcl"
    rsync_file_to(remote, tcl_script, remote_tcl)

    body = (
        f"export KDB_DIR={shlex_quote(kdb_dir)}\n"
        f"export FSDB_PATH={shlex_quote(fsdb_path)}\n"
        f"export TRACE_SIGNAL={shlex_quote(fail_signal)}\n"
        f"export TRACE_TIME={shlex_quote(trace_time)}\n"
        f"export TRACE_DEPTH={depth}\n"
        f"export TRACE_OUT={shlex_quote(remote_out)}\n"
        f"cd {shlex_quote(paths['remote_workdir'])}\n"
        f"xvfb-run -a verdi -batch -kdb \"$KDB_DIR\" -ssf \"$FSDB_PATH\" -play trace_contributors.tcl\n"
    )

    proc = ssh_exec(remote, body)
    if proc.returncode != 0:
        return fallback_contributors(top, fail_signal, cursor, depth)

    local_trace = out_dir / trace_out_name
    rsync_from(remote, remote_out, local_trace)
    return _parse_contributor_output(local_trace.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# Mismatch classification
# ---------------------------------------------------------------------------


def classify_mismatches(report_data: dict) -> dict:
    """Classify HBM2E report mismatches into real / z_artifact categories."""
    real: list[dict] = []
    z_artifact: list[dict] = []
    for event in report_data.get("error_events", []):
        cat = event.get("category", "real")
        if cat == "real":
            real.append(event)
        else:
            z_artifact.append(event)
    return {
        "real_mismatches": real,
        "z_artifact_mismatches": z_artifact,
        "real_count": len(real),
        "z_artifact_count": len(z_artifact),
    }


# ---------------------------------------------------------------------------
# Script generation
# ---------------------------------------------------------------------------


def generate_extract_script(
    path: Path,
    fsdb: Path,
    signal_file: Path,
    focus_fsdb: Path,
    window: dict,
) -> None:
    """Generate a bash script for fsdbextract using per-signal ``-s`` flags.

    Uses the Verdi 2023 WaveUtils syntax with a bash array approach.
    """
    begin = window.get("begin") or ""
    end = window.get("end") or ""
    script = f"""#!/usr/bin/env bash
set -euo pipefail

# Generated fsdbextract command — Verdi 2023 WaveUtils syntax.
FSDB={str(fsdb)!r}
SIGNALS={str(signal_file)!r}
OUT={str(focus_fsdb)!r}
BEGIN={begin!r}
END={end!r}

# Build per-signal -s arguments from the signal list file.
signal_args=()
while IFS= read -r signal; do
  [[ -z "$signal" || "$signal" == \\#* ]] && continue
  wave_signal="${{signal//./\\/}}"
  signal_args+=("-s" "$wave_signal")
done < "$SIGNALS"

if command -v fsdbextract >/dev/null 2>&1; then
  fsdbextract "$FSDB" -disable_exit_on_error -o "$OUT" \\
    -bt "$BEGIN" -et "$END" \\
    "${{signal_args[@]}}"
elif command -v fsdb2vcd >/dev/null 2>&1; then
  fsdb2vcd "$FSDB" -o "${{OUT%.fsdb}}.vcd" -bt "$BEGIN" -et "$END" \\
    "${{signal_args[@]}}"
else
  echo "No fsdbextract/fsdb2vcd found in PATH. Source the Verdi 2023 environment first." >&2
  exit 127
fi
"""
    path.write_text(script, encoding="utf-8")
    path.chmod(0o755)


def generate_wave_dump_script(
    path: Path,
    focus_fsdb: Path,
    signal_file: Path,
    csv_out: Path,
    json_out: Path,
    parser_script: Path,
    window: dict,
) -> None:
    """Generate a bash script for fsdbreport per-signal wave dump."""
    begin = window.get("begin") or ""
    end = window.get("end") or ""
    script = f"""#!/usr/bin/env bash
set -euo pipefail

# Per-signal fsdbreport wave dump — Verdi 2023 WaveUtils syntax.
FOCUS={str(focus_fsdb)!r}
SIGNALS={str(signal_file)!r}
CSV_DIR={str(csv_out)!r}
JSON_OUT={str(json_out)!r}
PARSER={str(parser_script)!r}
BEGIN={begin!r}
END={end!r}

mkdir -p "$CSV_DIR"

while IFS= read -r signal; do
  [[ -z "$signal" || "$signal" == \\#* ]] && continue
  slash_signal="${{signal//./\\/}}"
  safe_name="${{signal//./_}}"
  csv_file="${{CSV_DIR}}/${{safe_name}}.csv"
  fsdbreport "$FOCUS" -s "$slash_signal" \\
    --csv-index -bt "$BEGIN" -et "$END" \\
    -o "$csv_file"
done < "$SIGNALS"

# Parse per-signal CSVs into a single wave_report.json
if [ -f "$PARSER" ]; then
  python3 "$PARSER" "$CSV_DIR" "$JSON_OUT"
fi
"""
    path.write_text(script, encoding="utf-8")
    path.chmod(0o755)


def generate_csv_parser_script(path: Path) -> None:
    """Generate a Python script that parses per-signal CSV into wave_report.json."""
    script = '''#!/usr/bin/env python3
"""Parse per-signal fsdbreport CSV files into wave_report.json."""
import csv
import json
import os
import sys


def main():
    csv_dir = sys.argv[1] if len(sys.argv) > 1 else "."
    json_out = sys.argv[2] if len(sys.argv) > 2 else "wave_report.json"

    signals = {}
    for fname in sorted(os.listdir(csv_dir)):
        if not fname.endswith(".csv"):
            continue
        signal = fname[:-4].replace("_", ".")
        changes = []
        fpath = os.path.join(csv_dir, fname)
        try:
            with open(fpath, "r") as fh:
                reader = csv.reader(fh)
                for row in reader:
                    if len(row) >= 2:
                        changes.append({"time": row[0].strip(), "value": row[1].strip()})
        except Exception:
            pass
        signals[signal] = changes

    report = {
        "schema_version": 1,
        "status": "OK" if any(signals.values()) else "NO_WAVE_DATA",
        "signals": signals,
    }
    with open(json_out, "w") as fh:
        json.dump(report, fh, indent=2, ensure_ascii=False)
        fh.write("\\n")
    print(json.dumps({"status": report["status"], "json": json_out}))


if __name__ == "__main__":
    main()
'''
    path.write_text(script, encoding="utf-8")
    path.chmod(0o755)


def generate_pynpi_wave_dump_script(path: Path) -> None:
    """Copy the standalone pynpi_wave_dump.py tool to the output directory.

    The tool lives at tools/pynpi_wave_dump.py in the fsdb-agent repo.
    It uses the correct file-handle API for Verdi V-2023.12-SP2:
      waveform.open() -> fh, sig_value_at(fh, name, t),
      sig_value_between(fh, name, b, e), sig_vc_count(fh, name, b, e),
      time_scale_unit(fh).
    """
    tool = TOOLS_DIR / "pynpi_wave_dump.py"
    if not tool.exists():
        raise FileNotFoundError(f"PyNPI wave dump tool not found: {tool}")
    shutil.copy2(tool, path)
    path.chmod(0o755)


# ---------------------------------------------------------------------------
# Remote helpers
# ---------------------------------------------------------------------------


def _remote_case_paths(
    host: RemoteHost,
    case_dir: Path,
    out_dir: Path,
    remote_case: str | None,
    remote_fsdb: str | None,
    remote_kdb: str | None,
) -> dict:
    """Compute remote paths for case staging."""
    workdir = host.workdir
    case_name = case_dir.name or "case"

    if remote_case:
        case_remote = remote_case
    else:
        case_remote = f"{workdir}/{case_name}"

    if remote_fsdb:
        fsdb_path = remote_fsdb
    else:
        fsdb_path = f"{case_remote}/fail.fsdb"

    if remote_kdb:
        kdb_dir = remote_kdb
    else:
        kdb_dir = f"{case_remote}/simv.daidir"

    return {
        "remote_workdir": workdir,
        "case_dir": case_remote,
        "kdb_dir": kdb_dir,
        "fsdb_path": fsdb_path,
    }


def _stage_case_if_needed(
    remote: RemoteHost,
    case_dir: Path,
    paths: dict,
    remote_case: str | None,
    remote_fsdb: str | None,
    remote_kdb: str | None,
) -> None:
    """Rsync case directory to remote if needed."""
    remote_workdir = paths["remote_workdir"]
    ensure_remote_dir(remote, remote_workdir)

    if not remote_case and case_dir.is_dir():
        remote_case_dir = paths["case_dir"]
        ensure_remote_dir(remote, remote_case_dir)
        rsync_to(remote, case_dir, remote_case_dir)


# ---------------------------------------------------------------------------
# Wave helpers
# ---------------------------------------------------------------------------


def _wave_has_transitions(wave: dict) -> bool:
    """Check if any signal has non-empty changes in the wave report."""
    for signal, changes in wave.get("signals", {}).items():
        if changes:
            return True
    return False


def _read_wave_json_or_skeleton(json_path: Path, skeleton: dict) -> dict:
    """Read wave JSON or return a skeleton copy."""
    if json_path.exists():
        try:
            return read_json(json_path)
        except Exception:
            pass
    return copy.deepcopy(skeleton)


# ---------------------------------------------------------------------------
# FSDB operations
# ---------------------------------------------------------------------------


def fsdb_extract(
    case_dir: Path,
    out_dir: Path,
    signal_file: Path,
    window: dict,
    execute: bool = False,
    remote: RemoteHost | None = None,
    remote_fsdb: str | None = None,
    remote_case: str | None = None,
    remote_kdb: str | None = None,
) -> dict:
    """Run fsdbextract — locally or on a remote Verdi host."""
    fsdb = case_dir / "fail.fsdb"
    focus = out_dir / "focus.fsdb"
    command_script = out_dir / "run_fsdb_extract.sh"
    generate_extract_script(command_script, fsdb, signal_file, focus, window)

    result = {
        "status": "COMMAND_GENERATED",
        "fsdb": str(fsdb),
        "focus_fsdb": str(focus),
        "command_script": str(command_script),
        "executed": False,
    }

    if remote and execute:
        paths = _remote_case_paths(remote, case_dir, out_dir, remote_case, remote_fsdb, remote_kdb)
        _stage_case_if_needed(remote, case_dir, paths, remote_case, remote_fsdb, remote_kdb)
        rsync_file_to(remote, command_script, f"{paths['remote_workdir']}/run_fsdb_extract.sh")
        rsync_file_to(remote, signal_file, f"{paths['remote_workdir']}/signal_list.txt")

        body = (
            f"cd {shlex_quote(paths['remote_workdir'])}\n"
            f"bash run_fsdb_extract.sh\n"
        )
        proc = ssh_exec(remote, body)
        result["executed"] = True
        result["returncode"] = proc.returncode
        if proc.returncode == 0:
            result["status"] = "OK"
            rsync_from(remote, f"{paths['remote_workdir']}/focus.fsdb", focus)
        else:
            result["status"] = "FAILED"
        return result

    if not fsdb.exists():
        result["status"] = "MISSING_FSDB"
        return result
    if not execute:
        result["status"] = "SKIPPED_EXECUTE_FALSE"
        return result

    proc = subprocess.run([str(command_script)], cwd=out_dir, text=True, capture_output=True, check=False)
    result.update({"executed": True, "returncode": proc.returncode, "stdout": proc.stdout, "stderr": proc.stderr})
    result["status"] = "OK" if proc.returncode == 0 and focus.exists() else "FAILED"
    return result


def fsdb_report(
    out_dir: Path,
    signal_file: Path,
    window: dict,
    execute: bool = False,
    remote: RemoteHost | None = None,
    case_dir: Path | None = None,
    remote_fsdb: str | None = None,
    remote_case: str | None = None,
    remote_kdb: str | None = None,
) -> dict:
    """Wave dump with PyNPI priority + fsdbreport fallback.

    When *remote* and *execute* are set, tries PyNPI first (via
    ``run_pynpi_wave_dump.py`` on the remote host) and falls back to
    ``fsdbreport`` if PyNPI is unavailable.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    focus = out_dir / "focus.fsdb"
    signals = _read_signal_file(signal_file) if signal_file.exists() else []

    # Generate scripts
    wave_script = out_dir / "run_wave_dump.sh"
    csv_dir = out_dir / "csv"
    json_out = out_dir / "wave_report.json"
    parser_script = out_dir / "parse_wave_csv.py"
    pynpi_script = out_dir / "run_pynpi_wave_dump.py"

    generate_wave_dump_script(wave_script, focus, signal_file, csv_dir, json_out, parser_script, window)
    generate_csv_parser_script(parser_script)
    generate_pynpi_wave_dump_script(pynpi_script)

    begin = window.get("begin") or "0ps"
    end = window.get("end") or "0ps"

    report_skeleton = {
        "schema_version": 1,
        "status": "NO_WAVE_DATA",
        "focus_fsdb": str(focus),
        "signals": {signal: [] for signal in signals},
        "command_script": str(wave_script),
        "pynpi_script": str(pynpi_script),
        "backend_attempts": [],
        "notes": [
            "Wave extraction is environment-specific; generated scripts are ready for Verdi 2023 adjustment."
        ],
    }

    if not execute:
        write_json(json_out, report_skeleton)
        return report_skeleton

    # Remote execution path
    if remote:
        # Derive remote FSDB path from case_dir when not explicitly provided
        if not remote_fsdb and case_dir:
            case_name = case_dir.name or "case"
            remote_case_dir = remote_case or f"{remote.workdir}/{case_name}"
            remote_fsdb_path = f"{remote_case_dir}/fail.fsdb"
        else:
            remote_fsdb_path = remote_fsdb or ""
        remote_workdir = remote.workdir

        def _track(attempts, backend, status, **kw):
            attempts.append({"backend": backend, "status": status, **kw})

        _pynpi_info: dict = {}

        # --- Try PyNPI first ---
        def try_remote_pynpi() -> dict | None:
            """Try running PyNPI wave dump on the remote host."""
            if not remote_fsdb_path:
                return None
            if not remote_path_exists(remote, remote_fsdb_path):
                return None

            # Upload scripts
            rsync_file_to(remote, pynpi_script, f"{remote_workdir}/run_pynpi_wave_dump.py")
            rsync_file_to(remote, signal_file, f"{remote_workdir}/signal_list.txt")

            body = (
                f"cd {shlex_quote(remote_workdir)}\n"
                f"export FSDB={shlex_quote(remote_fsdb_path)}\n"
                f"export SIGNALS={shlex_quote(remote_workdir)}/signal_list.txt\n"
                f"export JSON={shlex_quote(remote_workdir)}/wave_report.json\n"
                f"export BEGIN={shlex_quote(begin)}\n"
                f"export END={shlex_quote(end)}\n"
                f"timeout 20s python3 run_pynpi_wave_dump.py\n"
            )

            try:
                import time as _time
                _t0 = _time.monotonic()
                proc = ssh_exec(remote, body)
                _elapsed = int((_time.monotonic() - _t0) * 1000)
            except Exception:
                return None

            _pynpi_info["returncode"] = proc.returncode
            _pynpi_info["elapsed_ms"] = _elapsed
            if proc.returncode != 0:
                return None

            # Pull back the JSON
            try:
                rsync_from(remote, f"{remote_workdir}/wave_report.json", json_out)
            except Exception:
                return None

            wave_data = _read_wave_json_or_skeleton(json_out, report_skeleton)
            wave_data["wave_backend"] = "pynpi.waveform"
            # Preserve fine-grained status from pynpi_wave_dump.py
            wave_data["pynpi_status"] = wave_data.get("status", "UNKNOWN")
            wave_data["status"] = "OK_REMOTE_PYNPI"
            wave_data["backend_attempts"] = report_skeleton["backend_attempts"] + [
                {"backend": "pynpi.waveform", "status": "OK", **_pynpi_info},
            ]
            return wave_data

        pynpi_result = try_remote_pynpi()
        if pynpi_result is not None:
            write_json(json_out, pynpi_result)
            return pynpi_result

        _track(report_skeleton["backend_attempts"], "pynpi.waveform", "FAILED",
               **{k: v for k, v in _pynpi_info.items()})
        if remote_fsdb_path:
            report_skeleton["backend_attempts"][-1]["fsdb"] = remote_fsdb_path

        # --- Fallback: fsdbreport on remote ---
        rsync_file_to(remote, wave_script, f"{remote_workdir}/run_wave_dump.sh")
        rsync_file_to(remote, signal_file, f"{remote_workdir}/signal_list.txt")

        body = (
            f"cd {shlex_quote(remote_workdir)}\n"
            f"bash ./run_wave_dump.sh\n"
        )
        import time as _time
        _t0 = _time.monotonic()
        proc = ssh_exec(remote, body)
        _elapsed = int((_time.monotonic() - _t0) * 1000)
        if proc.returncode == 0:
            try:
                rsync_from(remote, f"{remote_workdir}/wave_report.json", json_out)
                wave_data = _read_wave_json_or_skeleton(json_out, report_skeleton)
                wave_data["wave_backend"] = "fsdbreport"
                wave_data["status"] = "OK_REMOTE_FSDBREPORT"
                wave_data["backend_attempts"] = report_skeleton["backend_attempts"] + [
                    {"backend": "fsdbreport", "status": "OK", "elapsed_ms": _elapsed},
                ]
                write_json(json_out, wave_data)
                return wave_data
            except Exception:
                pass
        _track(report_skeleton["backend_attempts"], "fsdbreport", "FAILED",
               returncode=proc.returncode, elapsed_ms=_elapsed)
        write_json(json_out, report_skeleton)
        return report_skeleton

    # Local execution path
    if focus.exists() and shutil.which("fsdbreport"):
        proc = subprocess.run([str(wave_script)], cwd=out_dir, text=True, capture_output=True, check=False)
        if proc.returncode == 0 and json_out.exists():
            wave_data = _read_wave_json_or_skeleton(json_out, report_skeleton)
            wave_data["wave_backend"] = "fsdbreport"
            wave_data["status"] = "OK_LOCAL_FSDBREPORT"
            write_json(json_out, wave_data)
            return wave_data

    write_json(json_out, report_skeleton)
    return report_skeleton


# ---------------------------------------------------------------------------
# Analysis
# ---------------------------------------------------------------------------


def analyze_waveform(wave_report: dict) -> dict:
    """Rule checks: wave_data_missing, x_z_propagation, stuck_signal."""
    events: list[dict] = []
    for signal, changes in wave_report.get("signals", {}).items():
        if not changes:
            events.append({
                "rule": "wave_data_missing",
                "status": "UNKNOWN",
                "signal": signal,
                "time": None,
                "details": "No sampled values are available for this signal.",
            })
            continue
        values = [str(item.get("value", "")).lower() for item in changes if isinstance(item, dict)]
        for item, value in zip(changes, values):
            if "x" in value or "z" in value:
                events.append({
                    "rule": "x_z_propagation",
                    "status": "VIOLATION",
                    "signal": signal,
                    "time": item.get("time"),
                    "details": f"Signal contains unknown/high-Z value {item.get('value')!r}.",
                })
                break
        unique_values = set(values)
        if len(unique_values) <= 1 and len(changes) > 1:
            events.append({
                "rule": "stuck_signal",
                "status": "WARNING",
                "signal": signal,
                "time": changes[0].get("time"),
                "details": "Signal did not change in the extracted window.",
            })
    return {"event_count": len(events), "events": events}


def summarize_hbm_assertions(summary: dict) -> dict:
    """Analyze HBM assertion events from a parsed log summary."""
    assertions: list[dict] = []
    for event in summary.get("events", []):
        meta = event.get("metadata") or {}
        if meta.get("format") == "hbm_assert_report":
            assertions.append({
                "time": event.get("fail_time"),
                "severity": event.get("severity"),
                "component": event.get("component"),
                "message": event.get("message"),
                "channel": meta.get("channel"),
                "bank": meta.get("bank"),
                "command": meta.get("command"),
                "action": meta.get("action"),
                "signal": meta.get("signal"),
                "target_signal": meta.get("target_signal"),
                "scope": meta.get("scope"),
            })
    return {
        "count": len(assertions),
        "assertions": assertions,
        "commands": list({a["command"] for a in assertions if a.get("command")}),
        "channels": sorted({a["channel"] for a in assertions if a.get("channel") is not None}),
    }


def hbm_log_conclusion(assertions: list[dict], extraction: dict) -> str:
    """Generate HBM assertion conclusion text for the report."""
    if not assertions:
        return ""

    first = assertions[0]
    cmd = first.get("command", "UNKNOWN")
    lines = [
        f"The first HBM assertion is `{cmd}`.",
        "",
        "This assertion failure pattern typically indicates a timing issue in the ",
        "row-command-to-WLACT response latency path. The recommended debug approach is to ",
        "prioritize row-command-to-WLACT response latency investigation.",
        "",
    ]

    # Summarise all assertions
    for idx, a in enumerate(assertions):
        lines.append(
            f"- Assertion {idx+1}: Channel {a.get('channel')}, Bank {a.get('bank')}: "
            f"`{a.get('command')}` — {a.get('action', '')} `{a.get('signal', '')}`"
        )

    return "\n".join(lines)


def rank_suspects(analysis: dict, fail_signal: str | None) -> list[dict]:
    """Rank suspect signals by score."""
    weights = {"x_z_propagation": 100, "wave_data_missing": 20, "stuck_signal": 30}
    ranked: list[dict] = []
    for event in analysis.get("events", []):
        score = weights.get(event.get("rule"), 10)
        if fail_signal and event.get("signal") == fail_signal:
            score += 25
        ranked.append({
            "rank": 0,
            "score": score,
            "signal": event.get("signal"),
            "time": event.get("time"),
            "reason": event.get("details"),
            "evidence": [event.get("rule")],
        })
    ranked.sort(key=lambda item: item["score"], reverse=True)
    for idx, item in enumerate(ranked, start=1):
        item["rank"] = idx
    return ranked


# ---------------------------------------------------------------------------
# Output generation
# ---------------------------------------------------------------------------


def gen_verdi_tcl(out_dir: Path, signals: list[str], window: dict, cursor: str | None) -> Path:
    """Generate Verdi replay Tcl script."""
    path = out_dir / "open_case.tcl"
    lines = [
        "# Generated Verdi waveform replay script.",
        "# Review commands against your VCS/Verdi 2023 installation.",
        "wvCreateWindow",
        f"wvOpenFile {out_dir / 'focus.fsdb'}",
    ]
    for signal in signals:
        lines.append(f"wvAddSignal {signal}")
    if window.get("begin") and window.get("end"):
        lines.append(f"wvZoom -from {window['begin']} -to {window['end']}")
    if cursor:
        lines.append(f"wvSetCursor -time {cursor}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def gen_rerun_dump_suggestion(out_dir: Path, signals: list[str], window: dict) -> Path:
    """Generate rerun suggestion script."""
    path = out_dir / "rerun_dump_suggestion.sh"
    lines = [
        "#!/usr/bin/env bash",
        "set -euo pipefail",
        "# Add these scopes/signals to the next focused dump pass.",
        f"# Suggested window: {window.get('begin')} -> {window.get('end')}",
    ]
    for signal in signals:
        lines.append(f"echo {signal!r}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    path.chmod(0o755)
    return path


def gen_report(
    out_dir: Path,
    case_dir: Path,
    summary: dict,
    window: dict,
    topology: dict,
    extraction: dict,
    analysis: dict,
    suspects: list[dict],
    assertion_summary: dict | None = None,
    contributors: dict | None = None,
    report_data: dict | None = None,
    error_windows: list[dict] | None = None,
) -> Path:
    """Generate the Markdown debug report.

    Always includes:
    - OneTrace Active/Inactive Contributors section
    - HBM Assertion 结论 section when assertion_summary has HBM assertions
    """
    path = out_dir / "report.md"
    primary = summary.get("primary_event") or {}

    lines = [
        "# Debug Report",
        "",
        "## 1. Case 摘要",
        "",
        f"- Case: `{case_dir}`",
        f"- Fail time: `{primary.get('fail_time') or 'N/A'}`",
        f"- Severity: `{primary.get('severity') or 'N/A'}`",
        f"- Message: {primary.get('message') or 'N/A'}",
        "",
        "## 2. Fail Window",
        "",
        f"- Begin: `{window.get('begin') or 'N/A'}`",
        f"- End: `{window.get('end') or 'N/A'}`",
        "",
    ]

    # Error windows from HBM2E report
    if error_windows:
        lines.append("### Error Windows (from HBM2E report)")
        lines.append("")
        for idx, ew in enumerate(error_windows):
            lines.append(
                f"- Window {idx+1}: `{ew.get('begin')}` → `{ew.get('end')}` "
                f"(fail_time=`{ew.get('fail_time')}`, channel={ew.get('channel')})"
            )
        lines.append("")

    lines.extend([
        "## 3. KDB 拓扑回溯路径",
        "",
        f"- Status: `{topology.get('status')}`",
        f"- Target: `{topology.get('target')}`",
        "",
        "## 4. 波形提取",
        "",
        f"- Status: `{extraction.get('status')}`",
        f"- Script: `{extraction.get('command_script')}`",
        "",
        "## 5. 波形规则检查",
        "",
        f"- Events: `{analysis.get('event_count', 0)}`",
        "",
        "## 6. 可疑点排序",
        "",
    ])

    if suspects:
        for item in suspects[:10]:
            lines.append(f"{item['rank']}. `{item['signal']}` score={item['score']} - {item['reason']}")
    else:
        lines.append("No suspects ranked yet. Add wave data or run Verdi extraction.")

    lines.append("")

    # HBM2E report section
    if report_data:
        lines.extend([
            "## 6b. HBM2E Verification Report Summary",
            "",
            f"- Total error events: `{report_data.get('total_error_events', 0)}`",
            f"- Real mismatches: `{report_data.get('real_mismatches', 0)}`",
            f"- Z mismatches: `{report_data.get('z_mismatches', 0)}`",
            f"- Dominant channel: `{report_data.get('dominant_channel')}`",
            "",
        ])
        if report_data.get("triage_hints"):
            lines.append("### Triage Hints")
            lines.append("")
            for hint in report_data["triage_hints"]:
                lines.append(f"- {hint}")
            lines.append("")

    # HBM Assertion section
    if assertion_summary and assertion_summary.get("count", 0) > 0:
        lines.extend([
            "## 6c. HBM Assertion 结论",
            "",
        ])
        conclusion = hbm_log_conclusion(assertion_summary.get("assertions", []), extraction)
        if conclusion:
            lines.append(conclusion)
        else:
            lines.append("No HBM assertion conclusion available.")
        lines.append("")

        # When all suspects are only wave_data_missing (no real wave data),
        # we consider them not waveform-based suspects.
        has_waveform_suspects = any(
            any(e != "wave_data_missing" for e in s.get("evidence", []))
            for s in suspects
        )
        if not has_waveform_suspects:
            lines.append("no waveform-based suspects are ranked")
            lines.append("")

    # OneTrace contributors section — always included
    lines.extend([
        "## 7. OneTrace Active/Inactive Contributors",
        "",
    ])
    if contributors:
        status = contributors.get("status", "N/A")
        lines.append(f"- Status: `{status}`")
        lines.append("")
        for label, key in [
            ("Active", "active_contributors"),
            ("Inactive", "inactive_contributors"),
            ("Generic", "generic_contributors"),
        ]:
            items = contributors.get(key, [])
            if items:
                lines.append(f"### {label} Contributors")
                lines.append("")
                for item in items:
                    lines.append(f"- `{item.get('signal')}` — {item.get('raw', '')}")
                lines.append("")
        if not any(contributors.get(k) for k in ("active_contributors", "inactive_contributors", "generic_contributors")):
            lines.append("No contributors found.")
            lines.append("")
    else:
        lines.append("OneTrace contributor trace was not executed (fallback mode).")
        lines.append("")

    lines.extend([
        "## 8. Agent 建议",
        "",
        "先用生成的 `run_fsdb_extract.sh` 在 VCS/Verdi 2023 环境中裁剪 focus FSDB，再补齐 `wave_report.json` 后重新运行分析。",
        "",
        "## 9. Verdi 回放",
        "",
        "```bash",
        f"verdi -ssf {out_dir / 'focus.fsdb'} -play {out_dir / 'open_case.tcl'}",
        "```",
    ])

    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# Main pipeline
# ---------------------------------------------------------------------------


def run_pipeline(
    case_dir: Path,
    out_dir: Path,
    top: str | None,
    fail_signal: str | None,
    depth: int,
    pre_window: str,
    post_window: str,
    extra_signals: list[str] | None = None,
    signal_list: Path | None = None,
    signal_groups: list[str] | None = None,
    rtl_root: Path | None = None,
    execute_tools: bool = False,
    remote_host: str | None = None,
    remote_fsdb: str | None = None,
    remote_kdb: str | None = None,
    remote_case: str | None = None,
) -> dict:
    """Orchestrate the full debug pipeline.

    Steps:
    1. Parse sim.log (and optional HBM2E report)
    2. Plan fail window(s)
    3. Run / fallback topology trace
    4. Build signal list
    5. Generate extraction and wave dump scripts
    6. Run / skip waveform extraction
    7. Analyse waveforms
    8. Rank suspects
    9. Generate Verdi replay Tcl and report
    """
    out_dir.mkdir(parents=True, exist_ok=True)

    # -- Remote host setup --
    remote: RemoteHost | None = None
    if remote_host:
        remote = RemoteHost(alias=remote_host)

    # -- 1. Parse sim.log --
    log_path = case_dir / "sim.log"
    if not log_path.exists():
        raise FileNotFoundError(f"Missing required log file: {log_path}")

    summary = parse_log(log_path)
    write_json(out_dir / "case_summary.json", summary)

    # -- 1b. HBM2E report --
    report_data: dict | None = None
    error_windows: list[dict] = []
    hbm2e_report_path = find_hbm2e_report(case_dir)
    if hbm2e_report_path:
        report_data = parse_hbm2e_report(hbm2e_report_path)
        write_json(out_dir / "hbm2e_report.json", report_data)
        error_windows = plan_error_windows(report_data, pre_window, post_window)
        if error_windows:
            write_json(out_dir / "error_windows.json", error_windows)
            # Override primary fail time from first error window
            _set_primary_from_error_window(summary, error_windows[0])
            write_json(out_dir / "case_summary.json", summary)

    # -- 1c. HBM assertion summary --
    assertion_summary = summarize_hbm_assertions(summary)

    # -- 2. Plan fail window --
    window = plan_window(summary, pre_window, post_window)
    # Use the first error window if available, else the log-based window
    if error_windows:
        window = error_windows[0]
    write_json(out_dir / "fail_window.json", window)

    # -- 3. Topology --
    if remote and execute_tools:
        topology = verdi_topology(
            case_dir, out_dir, top or "", fail_signal or "", depth,
            remote=remote, remote_kdb=remote_kdb, remote_case=remote_case,
            remote_fsdb=remote_fsdb,
        )
    elif rtl_root:
        topology = source_fallback_topology(top, fail_signal, depth, rtl_root)
    else:
        topology = fallback_topology(top, fail_signal, depth)
    write_json(out_dir / "topology_trace.json", topology)

    # -- 4. Build signal list --
    signals = build_signal_list(
        fail_signal, summary, topology,
        extra_signals=extra_signals,
        report_data=report_data,
        signal_list_path=signal_list,
        signal_groups=signal_groups,
        top=top,
    )
    signal_file = out_dir / "signal_list.txt"
    signal_file.write_text("\n".join(signals) + "\n", encoding="utf-8")

    # -- 5. Generate scripts --
    extraction = fsdb_extract(
        case_dir, out_dir, signal_file, window,
        execute=execute_tools, remote=remote,
        remote_fsdb=remote_fsdb, remote_case=remote_case, remote_kdb=remote_kdb,
    )
    write_json(out_dir / "fsdb_extract.json", extraction)

    # -- 6. Wave dump --
    wave = fsdb_report(
        out_dir, signal_file, window,
        execute=execute_tools, remote=remote,
        case_dir=case_dir, remote_fsdb=remote_fsdb,
        remote_case=remote_case, remote_kdb=remote_kdb,
    )

    # -- 7. Analyse --
    analysis = analyze_waveform(wave)
    write_json(out_dir / "rule_check.json", analysis)

    # -- 8. Rank suspects --
    suspects = rank_suspects(analysis, fail_signal)
    write_json(out_dir / "suspect_ranking.json", suspects)

    # -- 8b. Contributors --
    cursor = (summary.get("primary_event") or {}).get("fail_time")
    if remote and execute_tools:
        contributors = verdi_contributors(
            case_dir, out_dir, top or "", fail_signal or "", cursor, depth,
            remote=remote, remote_kdb=remote_kdb, remote_case=remote_case,
            remote_fsdb=remote_fsdb,
        )
    else:
        contributors = fallback_contributors(top, fail_signal, cursor, depth)
    write_json(out_dir / "onetrace_contributors.json", contributors)

    # -- 9. Verdi replay Tcl --
    gen_verdi_tcl(out_dir, signals, window, cursor)
    gen_rerun_dump_suggestion(out_dir, signals, window)

    # -- 10. Report --
    report = gen_report(
        out_dir, case_dir, summary, window, topology,
        extraction, analysis, suspects,
        assertion_summary=assertion_summary,
        contributors=contributors,
        report_data=report_data,
        error_windows=error_windows,
    )

    return {
        "case_summary": str(out_dir / "case_summary.json"),
        "fail_window": str(out_dir / "fail_window.json"),
        "topology_trace": str(out_dir / "topology_trace.json"),
        "signal_list": str(signal_file),
        "report": str(report),
        "onetrace_contributors": str(out_dir / "onetrace_contributors.json"),
    }
