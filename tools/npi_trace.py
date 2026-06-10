#!/usr/bin/env python3
"""NPI Python-based trace script for fsdb-agent.

Replaces trace_topology.tcl and trace_contributors.tcl by using Verdi's
official pynpi Python binding (shipped with Verdi V-2023.12-SP2+).

Environment variables (set by the pipeline before invocation):
  VERDI_HOME     Verdi installation root (e.g. /home/yian/Synopsys/verdi/V-2023.12-SP2)
  KDB_DIR        VCS -kdb database directory (typically simv.daidir)
  FSDB_PATH      FSDB waveform path
  TRACE_SIGNAL   dot-form signal path (e.g. tb_top.u_dut.data)
  TRACE_DEPTH    fan-in / fan-out depth target (integer)
  TRACE_TIME     cursor time for contributor trace (e.g. 125430ns)  [contributors mode only]
  TRACE_OUT      output JSON file path
  TRACE_MODE     "topology" | "contributors" | "waveform" | "both"  (default: both)

The script outputs structured JSON to TRACE_OUT and also prints it to stdout.

Requires:
  - Python 3.6+ (matches Verdi's bundled cpython-36m .so files)
  - $VERDI_HOME/share/NPI/python on sys.path
  - Verdi license available (npi_init / npi_load_design check-out a license)
  - KDB compiled with VCS -kdb flag
"""

from __future__ import print_function

import json
import os
import sys
import traceback


# ---------------------------------------------------------------------------
# Environment bootstrap
# ---------------------------------------------------------------------------
VERDI_HOME = os.environ.get("VERDI_HOME", "")
if VERDI_HOME:
    _pynpi_path = os.path.join(VERDI_HOME, "share", "NPI", "python")
    if _pynpi_path not in sys.path:
        sys.path.insert(0, _pynpi_path)
    # Ensure NPI shared libs are findable (some builds need this)
    _npi_lib = os.path.join(VERDI_HOME, "share", "NPI", "lib", "linux64")
    _ld = os.environ.get("LD_LIBRARY_PATH", "")
    if _npi_lib not in _ld:
        os.environ["LD_LIBRARY_PATH"] = _npi_lib + (":" + _ld if _ld else "")


# ---------------------------------------------------------------------------
# Lazy imports — keep import errors informative
# ---------------------------------------------------------------------------
def _import_pynpi():
    """Import pynpi modules; return (npisys, netlist, waveform, error_msg)."""
    try:
        from pynpi import npisys
        from pynpi import netlist
        from pynpi import waveform
        return npisys, netlist, waveform, None
    except Exception as exc:
        return None, None, None, str(exc)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _hdl_full_name(hdl):
    """Extract the full hierarchical name from an NPI handle."""
    try:
        return hdl.full_name()
    except Exception:
        try:
            return hdl.name()
        except Exception:
            return str(hdl)


def _hdl_info(hdl):
    """Return a dict with basic handle metadata."""
    info = {}
    try:
        info["full_name"] = hdl.full_name()
    except Exception:
        pass
    try:
        info["name"] = hdl.name()
    except Exception:
        pass
    try:
        t = hdl.type(get_enum=False)
        info["type"] = str(t)
    except Exception:
        pass
    try:
        info["size"] = hdl.size()
    except Exception:
        pass
    return info


def _dedupe_signals(signal_list):
    """Remove duplicates while preserving order."""
    seen = set()
    result = []
    for s in signal_list:
        if s and s not in seen:
            seen.add(s)
            result.append(s)
    return result


# ---------------------------------------------------------------------------
# Topology trace (replaces trace_topology.tcl)
# ---------------------------------------------------------------------------
def trace_topology(npisys, netlist_mod, signal, depth):
    """Trace driver / load / fan-in / fan-out using pynpi netlist model.

    Returns a dict with status, signals list, and detailed trace results.
    """
    result = {
        "status": "NO_TRACE_RESULT",
        "signals": [],
        "drivers": [],
        "loads": [],
        "fan_in_regs": [],
        "fan_out_regs": [],
        "errors": [],
    }

    try:
        net_hdl = netlist_mod.get_net(signal)
    except Exception as exc:
        result["status"] = "SIGNAL_NOT_FOUND"
        result["errors"].append("get_net(%s): %s" % (signal, exc))
        return result

    if net_hdl is None:
        result["status"] = "SIGNAL_NOT_FOUND"
        result["errors"].append("get_net(%s) returned None" % signal)
        return result

    all_signals = [signal]
    status_parts = []

    # --- 1. Trace drivers ---
    try:
        drivers = net_hdl.driver_list()
        if drivers:
            drv_names = [_hdl_full_name(d) for d in drivers]
            drv_names = [n for n in drv_names if n]
            result["drivers"] = drv_names
            all_signals.extend(drv_names)
            status_parts.append("TRACED_DRIVERS(%d)" % len(drv_names))
    except Exception as exc:
        result["errors"].append("driver_list: %s" % exc)

    # --- 2. Trace loads ---
    try:
        loads = net_hdl.load_list()
        if loads:
            load_names = [_hdl_full_name(l) for l in loads]
            load_names = [n for n in load_names if n]
            result["loads"] = load_names
            all_signals.extend(load_names)
            status_parts.append("TRACED_LOADS(%d)" % len(load_names))
    except Exception as exc:
        result["errors"].append("load_list: %s" % exc)

    # --- 3. Fan-in register list ---
    try:
        fan_in = net_hdl.fan_in_reg_list(
            stop_at_pin=False,
            report_primary_port=False,
            top_scope_name=None,
        )
        if fan_in:
            fi_names = [_hdl_full_name(f) for f in fan_in]
            fi_names = [n for n in fi_names if n]
            result["fan_in_regs"] = fi_names
            all_signals.extend(fi_names)
            status_parts.append("FAN_IN_REGS(%d)" % len(fi_names))
    except Exception as exc:
        result["errors"].append("fan_in_reg_list: %s" % exc)

    # --- 4. Fan-out register list ---
    try:
        fan_out = net_hdl.fan_out_reg_list(
            stop_at_pin=False,
            report_primary_port=False,
            top_scope_name=None,
        )
        if fan_out:
            fo_names = [_hdl_full_name(f) for f in fan_out]
            fo_names = [n for n in fo_names if n]
            result["fan_out_regs"] = fo_names
            all_signals.extend(fo_names)
            status_parts.append("FAN_OUT_REGS(%d)" % len(fo_names))
    except Exception as exc:
        result["errors"].append("fan_out_reg_list: %s" % exc)

    # --- 5. Recursive driver trace (up to depth levels) ---
    if depth > 1 and result["drivers"]:
        visited = set(all_signals)
        frontier = list(result["drivers"])
        for level in range(1, min(depth, 6)):
            next_frontier = []
            for drv_sig in frontier:
                try:
                    drv_hdl = netlist_mod.get_net(drv_sig)
                    if drv_hdl is None:
                        continue
                    sub_drivers = drv_hdl.driver_list()
                    if sub_drivers:
                        for sd in sub_drivers:
                            nm = _hdl_full_name(sd)
                            if nm and nm not in visited:
                                visited.add(nm)
                                all_signals.append(nm)
                                next_frontier.append(nm)
                except Exception:
                    pass
            frontier = next_frontier
            if not frontier:
                break
        if len(all_signals) > len(result["signals"]) + 1:
            status_parts.append("RECURSIVE_DRIVERS_L%d" % depth)

    result["signals"] = _dedupe_signals(all_signals)
    result["status"] = "_".join(status_parts) if status_parts else "NO_TRACE_MATCHES"

    return result


# ---------------------------------------------------------------------------
# Contributor trace (replaces trace_contributors.tcl)
# ---------------------------------------------------------------------------
def trace_contributors(npisys, netlist_mod, waveform_mod, signal, cursor, depth):
    """Identify active/inactive contributors at a cursor time.

    Uses pynpi netlist driver/load analysis combined with waveform value
    inspection to classify contributors as active (value-changing) or
    inactive (value-stable) at the given cursor time.

    Returns a dict matching the pipeline's contributor schema.
    """
    result = {
        "status": "NO_CONTRIBUTOR_RESULT",
        "active_contributors": [],
        "inactive_contributors": [],
        "generic_contributors": [],
        "errors": [],
    }

    # Get the signal handle
    try:
        net_hdl = netlist_mod.get_net(signal)
    except Exception as exc:
        result["status"] = "SIGNAL_NOT_FOUND"
        result["errors"].append("get_net(%s): %s" % (signal, exc))
        return result

    if net_hdl is None:
        result["status"] = "SIGNAL_NOT_FOUND"
        result["errors"].append("get_net(%s) returned None" % signal)
        return result

    # Gather all contributors (drivers + fan-in)
    contributors = []
    try:
        drivers = net_hdl.driver_list()
        if drivers:
            for d in drivers:
                contributors.append({
                    "signal": _hdl_full_name(d),
                    "role": "driver",
                    "hdl": d,
                })
    except Exception as exc:
        result["errors"].append("driver_list: %s" % exc)

    try:
        fan_in = net_hdl.fan_in_reg_list(
            stop_at_pin=False,
            report_primary_port=False,
            top_scope_name=None,
        )
        if fan_in:
            for f in fan_in:
                nm = _hdl_full_name(f)
                if nm and not any(c["signal"] == nm for c in contributors):
                    contributors.append({
                        "signal": nm,
                        "role": "fan_in_reg",
                        "hdl": f,
                    })
    except Exception as exc:
        result["errors"].append("fan_in_reg_list: %s" % exc)

    if not contributors:
        result["status"] = "NO_CONTRIBUTORS_FOUND"
        return result

    # Try to classify active/inactive via waveform value at cursor time
    wave_file = None
    fsdb_path = os.environ.get("FSDB_PATH", "")
    if fsdb_path and waveform_mod:
        try:
            wave_file = waveform_mod.open(fsdb_path)
        except Exception as exc:
            result["errors"].append("waveform.open(%s): %s" % (fsdb_path, exc))

    cursor_ps = _parse_time_to_ps(cursor) if cursor else None

    # Read FSDB time scale and convert cursor to native units
    fsdb_unit_ps = 1.0
    if wave_file and waveform_mod:
        try:
            raw_unit = waveform_mod.time_scale_unit(wave_file)
            fsdb_unit_ps = _parse_time_scale_unit(raw_unit)
        except Exception:
            pass
    if cursor_ps is not None and fsdb_unit_ps != 1.0:
        cursor_native = _ps_to_native(cursor_ps, fsdb_unit_ps)
    else:
        cursor_native = cursor_ps

    active = []
    inactive = []
    generic = []

    for c in contributors:
        item = {
            "kind": "active",
            "signal": c["signal"],
            "raw": c["role"],
            "source": "pynpi_netlist",
        }
        classified = False
        if wave_file and cursor_native is not None:
            try:
                # Use file-handle API with native time units
                transitions = waveform_mod.sig_value_between(
                    wave_file, c["signal"],
                    max(0, cursor_native - _ps_to_native(1000, fsdb_unit_ps)),
                    cursor_native + _ps_to_native(1000, fsdb_unit_ps)
                )
                if transitions and len(transitions) > 0:
                    item["kind"] = "active"
                    item["samples"] = transitions[:4]
                    active.append(item)
                    classified = True
                else:
                    item["kind"] = "inactive"
                    inactive.append(item)
                    classified = True
            except Exception:
                pass

        if not classified:
            # Without waveform data, use structural heuristic:
            # drivers are typically active, fan-in regs depend on context
            if c["role"] == "driver":
                item["kind"] = "active"
                active.append(item)
            else:
                item["kind"] = "generic"
                generic.append(item)

    if wave_file:
        try:
            waveform_mod.close(wave_file)
        except Exception:
            pass

    result["active_contributors"] = active
    result["inactive_contributors"] = inactive
    result["generic_contributors"] = generic

    if active or inactive:
        result["status"] = "OK_PYNPI_CONTRIBUTORS"
    elif generic:
        result["status"] = "GENERIC_CONTRIBUTORS_ONLY"
    else:
        result["status"] = "NO_CLASSIFIED_CONTRIBUTORS"

    return result


def trace_waveform(waveform_mod, signal, cursor):
    """Read direct FSDB waveform data through pynpi.waveform.

    This mode deliberately does not call npisys.load_design(). It only requires
    npisys.init(), an FSDB path, and an FSDB signal path. It is useful on hosts
    where standalone pynpi cannot load a VCS simv.daidir KDB.
    """
    result = {
        "status": "NO_WAVEFORM_RESULT",
        "signal": signal,
        "fsdb_path": os.environ.get("FSDB_PATH", ""),
        "time_scale": None,
        "value_at_cursor": None,
        "vc_count": None,
        "samples": [],
        "errors": [],
    }
    fsdb_path = result["fsdb_path"]
    if not fsdb_path:
        result["status"] = "NO_FSDB_PATH"
        result["errors"].append("FSDB_PATH environment variable not set")
        return result
    if not os.path.isfile(fsdb_path):
        result["status"] = "FSDB_NOT_FOUND"
        result["errors"].append("FSDB does not exist: %s" % fsdb_path)
        return result

    cursor_ps = _parse_time_to_ps(cursor) if cursor else None
    begin_ps = max(0, cursor_ps - 1000) if cursor_ps is not None else 0
    end_ps = cursor_ps + 1000 if cursor_ps is not None else 1000000

    wave_file = None
    try:
        wave_file = waveform_mod.open(fsdb_path)
        if wave_file is None:
            result["status"] = "FSDB_OPEN_FAILED"
            result["errors"].append("waveform.open returned None")
            return result
        # Read FSDB time scale and convert all times to native units
        fsdb_unit_ps = 1.0
        try:
            raw_unit = waveform_mod.time_scale_unit(wave_file)
            result["time_scale"] = raw_unit
            fsdb_unit_ps = _parse_time_scale_unit(raw_unit)
        except Exception as exc:
            result["errors"].append("time_scale_unit: %s" % exc)

        # Convert ps times to FSDB native units for API calls
        cursor_native = _ps_to_native(cursor_ps, fsdb_unit_ps) if cursor_ps is not None else None
        begin_native = _ps_to_native(begin_ps, fsdb_unit_ps)
        end_native = _ps_to_native(end_ps, fsdb_unit_ps)

        # Use file-handle API: sig_value_at(fh, signal_name, time)
        # Try dot path first, then slash path as fallback
        signal_name = signal
        if cursor_native is not None:
            try:
                result["value_at_cursor"] = waveform_mod.sig_value_at(wave_file, signal_name, cursor_native)
            except Exception as exc:
                # Try slash format as fallback
                alt_name = "/" + signal.replace(".", "/") if "." in signal else signal
                try:
                    result["value_at_cursor"] = waveform_mod.sig_value_at(wave_file, alt_name, cursor_native)
                    signal_name = alt_name
                except Exception:
                    result["errors"].append("sig_value_at: %s" % exc)
        try:
            result["vc_count"] = waveform_mod.sig_vc_count(wave_file, signal_name, begin_native, end_native)
        except Exception as exc:
            result["errors"].append("sig_vc_count: %s" % exc)
        try:
            values = waveform_mod.sig_value_between(wave_file, signal_name, begin_native, end_native)
            result["samples"] = values[:16] if values else []
        except Exception as exc:
            result["errors"].append("sig_value_between: %s" % exc)
        result["window_ps"] = {"begin": begin_ps, "end": end_ps}
        result["status"] = "OK_PYNPI_WAVEFORM"
        return result
    except Exception as exc:
        result["status"] = "WAVEFORM_EXCEPTION"
        result["errors"].append(str(exc))
        result["traceback"] = traceback.format_exc()
        return result
    finally:
        if wave_file is not None:
            try:
                waveform_mod.close(wave_file)
            except Exception:
                pass


def _parse_time_to_ps(time_str):
    """Parse a time string like '125430ns' to picoseconds (integer)."""
    if not time_str:
        return None
    time_str = time_str.strip().lower()
    units = {
        "ps": 1,
        "ns": 1000,
        "us": 1000000,
        "ms": 1000000000,
        "s": 1000000000000,
    }
    for suffix, multiplier in units.items():
        if time_str.endswith(suffix):
            try:
                return int(float(time_str[:-len(suffix)]) * multiplier)
            except ValueError:
                return None
    # No unit suffix — assume raw picoseconds
    try:
        return int(float(time_str))
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# Time scale conversion helpers (matching pynpi_wave_dump.py)
# ---------------------------------------------------------------------------

_UNIT_TO_PS = {
    "fs": 0.001,
    "ps": 1.0,
    "ns": 1000.0,
    "us": 1000000.0,
    "ms": 1000000000.0,
    "s": 1000000000000.0,
}


def _parse_time_scale_unit(unit_str):
    """Return the FSDB time scale unit in picoseconds."""
    if not unit_str:
        return 1.0
    text = str(unit_str).strip().lower()
    import re
    m = re.match(r"^(\d+(?:\.\d+)?)\s*([a-z]+)$", text)
    if m:
        number = float(m.group(1))
        unit = m.group(2)
        if unit in _UNIT_TO_PS:
            return number * _UNIT_TO_PS[unit]
    if text in _UNIT_TO_PS:
        return _UNIT_TO_PS[text]
    return 1.0


def _ps_to_native(ps_value, fsdb_unit_ps):
    """Convert picoseconds to FSDB native time unit."""
    if fsdb_unit_ps is None or fsdb_unit_ps <= 0:
        return ps_value
    return int(round(ps_value / fsdb_unit_ps))


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main():
    kdb_dir = os.environ.get("KDB_DIR", "")
    signal = os.environ.get("TRACE_SIGNAL", "")
    depth = int(os.environ.get("TRACE_DEPTH", "3"))
    cursor = os.environ.get("TRACE_TIME", "")
    trace_out = os.environ.get("TRACE_OUT", "")
    mode = os.environ.get("TRACE_MODE", "both")
    fsdb_path = os.environ.get("FSDB_PATH", "")

    output = {
        "mode": mode,
        "kdb_dir": kdb_dir,
        "fsdb_path": fsdb_path,
        "trace_signal": signal,
        "trace_depth": depth,
        "trace_time": cursor,
        "pynpi_version": "Verdi V-2023.12-SP2",
    }

    # Import pynpi
    npisys, netlist_mod, waveform_mod, import_err = _import_pynpi()
    if import_err:
        output["status"] = "IMPORT_ERROR"
        output["error"] = import_err
        _emit(output, trace_out)
        return 1

    output["pynpi_loaded"] = True

    # Validate inputs
    if mode != "waveform" and not kdb_dir:
        output["status"] = "NO_KDB_DIR"
        output["error"] = "KDB_DIR environment variable not set"
        _emit(output, trace_out)
        return 1

    if not signal:
        output["status"] = "NO_TRACE_SIGNAL"
        output["error"] = "TRACE_SIGNAL environment variable not set"
        _emit(output, trace_out)
        return 1

    if mode != "waveform" and not os.path.isdir(kdb_dir):
        output["status"] = "KDB_DIR_NOT_FOUND"
        output["error"] = "KDB directory does not exist: %s" % kdb_dir
        _emit(output, trace_out)
        return 1

    if mode == "waveform":
        try:
            npisys.init(["pynpi_waveform_probe"])
            output["npi_initialized"] = True
        except Exception as exc:
            output["status"] = "NPI_INIT_FAILED"
            output["error"] = str(exc)
            output["traceback"] = traceback.format_exc()
            _emit(output, trace_out)
            return 1
        output["waveform"] = trace_waveform(waveform_mod, signal, cursor)
        output["status"] = output["waveform"].get("status", "UNKNOWN")
        try:
            npisys.end()
        except Exception:
            pass
        _emit(output, trace_out)
        return 0

    # Initialize NPI and load design
    try:
        npisys.init(["verdi", "-kdb", kdb_dir])
        npisys.load_design(["verdi", "-kdb", kdb_dir])
        output["npi_initialized"] = True
    except Exception as exc:
        output["status"] = "NPI_INIT_FAILED"
        output["error"] = str(exc)
        output["traceback"] = traceback.format_exc()
        _emit(output, trace_out)
        return 1

    # Run requested mode
    try:
        if mode in ("topology", "both"):
            topo = trace_topology(npisys, netlist_mod, signal, depth)
            output["topology"] = topo
            if mode == "topology":
                output["status"] = topo["status"]

        if mode in ("contributors", "both"):
            contrib = trace_contributors(
                npisys, netlist_mod, waveform_mod, signal, cursor, depth
            )
            output["contributors"] = contrib
            if mode == "contributors":
                output["status"] = contrib["status"]

        if mode == "both":
            topo_status = output.get("topology", {}).get("status", "N/A")
            contrib_status = output.get("contributors", {}).get("status", "N/A")
            output["status"] = "TOPO_%s|CONTRIB_%s" % (topo_status, contrib_status)

    except Exception as exc:
        output["status"] = "TRACE_EXCEPTION"
        output["error"] = str(exc)
        output["traceback"] = traceback.format_exc()

    # Cleanup NPI
    try:
        npisys.end()
    except Exception:
        pass

    _emit(output, trace_out)
    return 0


def _emit(output, trace_out):
    """Write JSON to file and stdout."""
    text = json.dumps(output, indent=2, ensure_ascii=False, default=str)
    if trace_out:
        out_dir = os.path.dirname(trace_out)
        if out_dir and not os.path.isdir(out_dir):
            os.makedirs(out_dir, exist_ok=True)
        with open(trace_out, "w") as fp:
            fp.write(text + "\n")
    print(text)


if __name__ == "__main__":
    sys.exit(main() or 0)
