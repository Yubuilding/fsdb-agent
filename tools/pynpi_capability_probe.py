#!/usr/bin/env python3
"""PyNPI capability probe for fsdb-agent.

Runs on the Verdi host (yiandisk) to discover which pynpi.waveform
functions are available, test signal path formats, and cache the result.

Usage:
    VERDI_HOME=... FSDB=/path/to/test.fsdb SIGNAL=tb_top.sig python3 pynpi_capability_probe.py

Output: writes ~/.cache/fsdb_agent/pynpi_capability.json
"""

from __future__ import print_function

import hashlib
import json
import os
import sys
import traceback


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


def main():
    fsdb = os.environ.get("FSDB", "")
    test_signal = os.environ.get("SIGNAL", "")
    verdi_home = os.environ.get("VERDI_HOME", "")
    verdi_key = hashlib.sha256(verdi_home.encode()).hexdigest()[:16]

    result = {
        "verdi_home": verdi_home,
        "verdi_key": verdi_key,
        "waveform_available": False,
        "available_functions": [],
        "required_functions": [
            "open", "close", "sig_value_at", "sig_value_between",
            "sig_vc_count", "time_scale_unit",
        ],
        "missing_functions": [],
        "signal_path_format": None,
        "fsdb_open_ok": False,
        "test_signal": test_signal,
        "errors": [],
    }

    try:
        bootstrap_pynpi_path()
        from pynpi import npisys, waveform
    except ImportError as exc:
        result["errors"].append("import failed: %s" % exc)
        _write_and_print(result)
        return 1

    try:
        all_funcs = [f for f in dir(waveform) if not f.startswith("_")]
        result["available_functions"] = all_funcs
        missing = [f for f in result["required_functions"] if f not in all_funcs]
        result["missing_functions"] = missing
        if not missing:
            result["waveform_available"] = True
    except Exception as exc:
        result["errors"].append("dir(waveform) failed: %s" % exc)
        _write_and_print(result)
        return 1

    if fsdb:
        try:
            npisys.init(["capability_probe"])
            fh = waveform.open(fsdb)
            if fh is not None:
                result["fsdb_open_ok"] = True
                try:
                    result["time_scale_unit"] = str(waveform.time_scale_unit(fh))
                except Exception as exc:
                    result["errors"].append("time_scale_unit: %s" % exc)
                if test_signal:
                    for fmt, name in [
                        ("dot", test_signal),
                        ("slash", "/" + test_signal.replace(".", "/")),
                    ]:
                        try:
                            vc = waveform.sig_vc_count(fh, name, 0, 1000000)
                            result["signal_path_format"] = fmt
                            result["test_vc_count"] = vc
                            break
                        except Exception as exc:
                            result["errors"].append(
                                "sig_vc_count(%s, %s): %s" % (fmt, name, exc)
                            )
                try:
                    waveform.close(fh)
                except Exception:
                    pass
            else:
                result["errors"].append("waveform.open returned None")
        except Exception as exc:
            result["errors"].append("FSDB open failed: %s" % exc)
            result["traceback"] = traceback.format_exc()

    _write_and_print(result)
    return 0 if result["waveform_available"] else 1


def _write_and_print(result):
    cache_dir = os.path.expanduser("~/.cache/fsdb_agent")
    os.makedirs(cache_dir, exist_ok=True)
    cache_path = os.path.join(cache_dir, "pynpi_capability.json")
    with open(cache_path, "w") as fh:
        json.dump(result, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    print(json.dumps(result, indent=2, ensure_ascii=False))
    print("Cached to: %s" % cache_path, file=sys.stderr)


if __name__ == "__main__":
    sys.exit(main())
