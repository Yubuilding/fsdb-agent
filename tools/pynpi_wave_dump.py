#!/usr/bin/env python3
"""PyNPI direct FSDB waveform reader for fsdb-agent.

Runs on the Verdi host (yiandisk) where pynpi is available.
Uses the CORRECT file-handle API for Verdi V-2023.12-SP2:
  - waveform.open(fsdb_path) returns a file handle
  - waveform.sig_value_at(fh, signal_name, time)
  - waveform.sig_value_between(fh, signal_name, begin, end)
  - waveform.sig_vc_count(fh, signal_name, begin, end)
  - waveform.time_scale_unit(fh)

Environment variables (set by the pipeline):
  FSDB       FSDB path
  SIGNALS    path to signal list file (one signal per line)
  JSON       output wave_report.json path
  BEGIN      window begin time (e.g. "100ns", "99999000ps")
  END        window end time

Outputs wave_report.json with schema_version: 1.

Python 3.6 compatible (matches Verdi's bundled cpython).
"""

from __future__ import print_function

import json
import os
import re
import sys
import time
import traceback


UNIT_TO_PS = {
    "fs": 0.001,
    "ps": 1.0,
    "ns": 1000.0,
    "us": 1000000.0,
    "ms": 1000000000.0,
    "s": 1000000000000.0,
}


# ---------------------------------------------------------------------------
# Bootstrap pynpi onto sys.path and LD_LIBRARY_PATH
# ---------------------------------------------------------------------------

def bootstrap_pynpi_path():
    verdi_home = os.environ.get("VERDI_HOME", "")
    if not verdi_home:
        return
    pynpi_path = os.path.join(verdi_home, "share", "NPI", "python")
    if pynpi_path not in sys.path:
        sys.path.insert(0, pynpi_path)
    npi_lib = os.path.join(verdi_home, "share", "NPI", "lib", "linux64")
    ld_path = os.environ.get("LD_LIBRARY_PATH", "")
    if npi_lib not in ld_path:
        os.environ["LD_LIBRARY_PATH"] = npi_lib + (":" + ld_path if ld_path else "")


# ---------------------------------------------------------------------------
# Time helpers
# ---------------------------------------------------------------------------

def parse_time_ps(value, default_unit="ns"):
    """Parse a time string like '100ns' or '99999000ps' to integer picoseconds."""
    if value is None:
        return 0
    text = str(value).strip()
    if not text:
        return 0
    match = re.match(r"^([+-]?\d+(?:\.\d+)?)\s*([A-Za-z]+)?$", text)
    if not match:
        raise ValueError("Cannot parse time value: %r" % value)
    number = float(match.group(1))
    unit = (match.group(2) or default_unit).lower()
    if unit not in UNIT_TO_PS:
        raise ValueError("Unsupported time unit %r in %r" % (unit, value))
    return max(0, int(round(number * UNIT_TO_PS[unit])))


def ps_to_fsdb_unit(ps_value, fsdb_unit_ps):
    """Convert a picosecond value to the FSDB's native time unit."""
    if fsdb_unit_ps is None or fsdb_unit_ps <= 0:
        return ps_value  # assume ps if unknown
    return int(round(ps_value / fsdb_unit_ps))


def fsdb_unit_to_ps(value, fsdb_unit_ps):
    """Convert an FSDB native time value to picoseconds."""
    if fsdb_unit_ps is None or fsdb_unit_ps <= 0:
        return value
    return int(round(value * fsdb_unit_ps))


def _parse_time_scale_unit(unit_str):
    """Return the FSDB time scale unit in picoseconds.

    time_scale_unit() may return strings like 'ps', '1ps', '1ns', '10ps', etc.
    """
    if not unit_str:
        return 1.0  # default to ps
    text = str(unit_str).strip().lower()
    match = re.match(r"^(\d+(?:\.\d+)?)\s*([a-z]+)$", text)
    if match:
        number = float(match.group(1))
        unit = match.group(2)
        if unit in UNIT_TO_PS:
            return number * UNIT_TO_PS[unit]
    # Try bare unit
    if text in UNIT_TO_PS:
        return UNIT_TO_PS[text]
    return 1.0  # fallback: assume ps


# ---------------------------------------------------------------------------
# Signal path helpers
# ---------------------------------------------------------------------------

def dot_to_slash(signal):
    """Convert 'tb_top.u_dut.data' to '/tb_top/u_dut/data'."""
    if signal.startswith("/"):
        return signal
    return "/" + signal.replace(".", "/")


def slash_to_dot(signal):
    """Convert '/tb_top/u_dut/data' to 'tb_top.u_dut.data'."""
    if not signal.startswith("/"):
        return signal
    return signal.lstrip("/").replace("/", ".")


def read_signals(path):
    """Read unique non-comment signal names from a file."""
    out = []
    with open(path, "r") as fh:
        for line in fh:
            line = line.strip()
            if line and not line.startswith("#") and line not in out:
                out.append(line)
    return out


def normalize_value(value):
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return str(value)


def change_to_dict(change, fsdb_unit_ps):
    """Convert a waveform value-change tuple/dict to a standard dict."""
    if isinstance(change, (list, tuple)) and len(change) >= 2:
        raw_t = change[0]
        v = change[1]
        t_ps = fsdb_unit_to_ps(int(raw_t), fsdb_unit_ps)
        return {"time": "%dps" % t_ps, "value": normalize_value(v)}
    if isinstance(change, dict):
        t = change.get("time", change.get("t", 0))
        v = change.get("value", change.get("v", ""))
        t_ps = fsdb_unit_to_ps(int(t), fsdb_unit_ps)
        return {"time": "%dps" % t_ps, "value": normalize_value(v)}
    return {"time": "0ps", "value": normalize_value(change)}


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    t_start = time.time()
    fsdb = os.environ.get("FSDB", "")
    signal_file = os.environ.get("SIGNALS", "")
    json_out = os.environ.get("JSON", "wave_report.json")
    begin_ps = parse_time_ps(os.environ.get("BEGIN", "0ps"))
    end_ps = parse_time_ps(os.environ.get("END", "0ps"))
    if end_ps <= begin_ps:
        end_ps = begin_ps + 1

    report = {
        "schema_version": 1,
        "status": "NO_TRANSITIONS",
        "source": "pynpi.waveform",
        "source_fsdb": fsdb,
        "signals": {},
        "meta": {
            "mode": "pynpi_waveform",
            "begin": "%dps" % begin_ps,
            "end": "%dps" % end_ps,
            "signals": {},
            "elapsed_ms": 0,
        },
        "backend_attempts": [],
    }

    # -- bootstrap and import --
    try:
        bootstrap_pynpi_path()
        from pynpi import npisys
        from pynpi import waveform
    except ImportError as exc:
        report["status"] = "PYNPI_API_ERROR"
        report["error"] = "pynpi import failed: %s" % exc
        report["traceback"] = traceback.format_exc()
        _write_report(report, json_out, t_start)
        return 1

    # -- init NPI --
    try:
        npisys.init(["pynpi_wave_dump"])
    except Exception as exc:
        report["status"] = "PYNPI_API_ERROR"
        report["error"] = "npisys.init failed: %s" % exc
        report["traceback"] = traceback.format_exc()
        _write_report(report, json_out, t_start)
        return 1

    # -- open FSDB --
    fh = None
    fsdb_unit_ps = 1.0  # default: ps
    try:
        fh = waveform.open(fsdb)
        if fh is None:
            report["status"] = "FSDB_OPEN_FAILED"
            report["error"] = "waveform.open returned None for %s" % fsdb
            _write_report(report, json_out, t_start)
            return 1
        try:
            raw_unit = waveform.time_scale_unit(fh)
            report["meta"]["time_scale"] = str(raw_unit)
            fsdb_unit_ps = _parse_time_scale_unit(raw_unit)
        except Exception as exc:
            report["meta"]["time_scale"] = "unknown"
            report["meta"]["time_scale_error"] = str(exc)
            fsdb_unit_ps = 1.0
    except Exception as exc:
        report["status"] = "FSDB_OPEN_FAILED"
        report["error"] = "waveform.open raised: %s" % exc
        report["traceback"] = traceback.format_exc()
        _write_report(report, json_out, t_start)
        return 1

    # Convert pipeline times (ps) to FSDB native time unit
    begin_native = ps_to_fsdb_unit(begin_ps, fsdb_unit_ps)
    end_native = ps_to_fsdb_unit(end_ps, fsdb_unit_ps)

    # -- process each signal --
    signals = read_signals(signal_file)
    per_signal_statuses = []  # track status of each signal

    for signal in signals:
        report["signals"][signal] = []
        sig_meta = {}
        # Try both dot and slash path formats
        signal_variants = [signal]
        alt = dot_to_slash(signal) if "." in signal else slash_to_dot(signal)
        if alt != signal:
            signal_variants.append(alt)

        sig_found = False
        active_name = signal  # the name that actually worked

        for variant in signal_variants:
            try:
                # vc_count pre-check: cheap query before full read
                vc = waveform.sig_vc_count(fh, variant, begin_native, end_native)
                sig_found = True
                active_name = variant
                sig_meta["full_name"] = variant
                sig_meta["vc_count"] = vc
                break
            except Exception:
                continue

        if not sig_found:
            sig_meta["error"] = "signal not found in FSDB (tried: %s)" % ", ".join(signal_variants)
            report["meta"]["signals"][signal] = sig_meta
            per_signal_statuses.append("SIGNAL_NOT_FOUND")
            continue

        # vc_count found the signal — now read values
        try:
            if vc == 0:
                # No transitions in window; record value at begin only
                try:
                    val = waveform.sig_value_at(fh, active_name, begin_native)
                    report["signals"][signal] = [
                        {"time": "%dps" % begin_ps, "value": normalize_value(val)}
                    ]
                    sig_meta["change_count"] = 0
                except Exception as exc:
                    sig_meta["value_at_begin_error"] = str(exc)
                    sig_meta["change_count"] = 0
                per_signal_statuses.append("NO_TRANSITIONS")
            else:
                # Has transitions — read value at begin + all changes
                sampled = []
                try:
                    val_at = waveform.sig_value_at(fh, active_name, begin_native)
                    sampled.append({"time": "%dps" % begin_ps, "value": normalize_value(val_at)})
                except Exception as exc:
                    sig_meta["value_at_begin_error"] = str(exc)

                changes = waveform.sig_value_between(fh, active_name, begin_native, end_native)
                for change in (changes or []):
                    item = change_to_dict(change, fsdb_unit_ps)
                    if sampled and item == sampled[-1]:
                        continue
                    sampled.append(item)

                report["signals"][signal] = sampled
                sig_meta["change_count"] = len(sampled)
                per_signal_statuses.append("OK")
        except Exception as exc:
            sig_meta["error"] = str(exc)
            per_signal_statuses.append("PYNPI_API_ERROR")

        report["meta"]["signals"][signal] = sig_meta

    # -- compute global status --
    report["status"] = _compute_global_status(per_signal_statuses)

    # -- cleanup --
    try:
        waveform.close(fh)
    except Exception:
        pass
    try:
        npisys.end()
    except Exception:
        pass

    _write_report(report, json_out, t_start)
    return 0 if report["status"] in ("OK", "NO_TRANSITIONS", "PARTIAL") else 1


def _compute_global_status(statuses):
    """Derive global status from per-signal status list."""
    if not statuses:
        return "NO_TRANSITIONS"
    unique = set(statuses)
    if unique == {"OK"}:
        return "OK"
    if unique == {"NO_TRANSITIONS"}:
        return "NO_TRANSITIONS"
    if unique == {"SIGNAL_NOT_FOUND"}:
        return "SIGNAL_NOT_FOUND"
    if "PYNPI_API_ERROR" in unique:
        return "PYNPI_API_ERROR"
    # Mixed statuses
    if "OK" in unique:
        return "PARTIAL"
    return "PARTIAL"


def _write_report(report, json_out, t_start):
    report["meta"]["elapsed_ms"] = int((time.time() - t_start) * 1000)
    with open(json_out, "w") as fh:
        json.dump(report, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    print(json.dumps({"status": report["status"], "json": json_out}))


if __name__ == "__main__":
    sys.exit(main())
