from __future__ import annotations

import re
from dataclasses import dataclass, asdict
from pathlib import Path


SEVERITY_PATTERNS = [
    "UVM_FATAL",
    "UVM_ERROR",
    "UVM_WARNING",
    "Error-",
    "ERROR:",
    "Assertion failed",
    "scoreboard mismatch",
    "mismatch",
]

BRACKET_TIME_RE = re.compile(r"^\[(\d+(?:\.\d+)?)\]")
TIME_RE = re.compile(
    r"(?:@\s*|time(?:\s*=|\s+is|\s+)?\s*)(\d+(?:\.\d+)?\s*(?:fs|ps|ns|us|ms|s)?)",
    re.IGNORECASE,
)
COMPONENT_RE = re.compile(r"(?:UVM_(?:ERROR|FATAL|WARNING))\s+@?\s*[^:]*:\s*([A-Za-z0-9_.$:/\[\]-]+)")
SIGNAL_FIELD_RE = re.compile(
    r"\bsignal\s+((?:[A-Za-z_][A-Za-z0-9_$]*\.){2,}[A-Za-z_][A-Za-z0-9_$\[\]:]*)\b",
    re.IGNORECASE,
)
SIGNAL_RE = re.compile(r"\b(?:[A-Za-z_][A-Za-z0-9_$]*\.){2,}[A-Za-z_][A-Za-z0-9_$\[\]:]*\b")
TXN_RE = re.compile(r"\b(?:txn|transaction|id)\s*[:=]\s*([A-Za-z0-9_.-]+)", re.IGNORECASE)
HBM_ASSERT_RE = re.compile(
    r"^\[(?P<outer_time>\d+(?:\.\d+)?)\]\s+"
    r"\[(?P<scope>[A-Za-z0-9_.$:/\[\]-]+)\]\s+"
    r"ERROR:\s+\[(?P<inner_time>\d+(?:\.\d+)?)\]\s+"
    r"Channel\s+(?P<channel>\d+),\s+Bank\s+(?P<bank>\d+):\s+"
    r"(?P<command>\w+)\s+command\s+"
    r"(?P<action>.*?)\s+"
    r"(?P<signal>tsv_[A-Za-z0-9_]*_pc[01])\b",
)


@dataclass
class FailEvent:
    fail_time: str | None
    severity: str
    component: str | None
    message: str
    candidate_signal: str | None
    transaction_id: str | None
    line: int
    metadata: dict

    def to_dict(self) -> dict:
        return asdict(self)


def _severity(line: str) -> str | None:
    for pattern in SEVERITY_PATTERNS:
        if pattern.lower() in line.lower():
            if pattern == "Error-":
                return "VCS_ERROR"
            if pattern == "ERROR:":
                return "ERROR"
            if pattern.lower() == "mismatch":
                return "MISMATCH"
            return pattern.upper().replace(" ", "_")
    return None


def _nearby_time(lines: list[str], index: int) -> str | None:
    for offset in (0, -1, 1, -2, 2):
        pos = index + offset
        if 0 <= pos < len(lines):
            bracket_match = BRACKET_TIME_RE.search(lines[pos])
            if bracket_match:
                return f"{bracket_match.group(1)}ps"
            match = TIME_RE.search(lines[pos])
            if match:
                return match.group(1).replace(" ", "")
    return None


def _hbm_assert_metadata(line: str) -> dict:
    match = HBM_ASSERT_RE.search(line)
    if not match:
        return {}
    data = match.groupdict()
    return {
        "format": "hbm_assert_report",
        "scope": data["scope"],
        "channel": int(data["channel"]),
        "bank": int(data["bank"]),
        "command": data["command"],
        "action": " ".join(data["action"].split()),
        "signal": data["signal"],
        "target_signal": f"{data['scope']}.{data['signal']}",
        "outer_time_ps": data["outer_time"],
        "inner_time_ps": data["inner_time"],
    }


def parse_log(path: Path) -> dict:
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    events: list[FailEvent] = []
    for idx, line in enumerate(lines):
        sev = _severity(line)
        if not sev:
            continue

        component = None
        comp_match = COMPONENT_RE.search(line)
        if comp_match:
            component = comp_match.group(1)

        metadata = _hbm_assert_metadata(line)
        if metadata:
            component = metadata["scope"]

        signal = None
        sig_match = SIGNAL_FIELD_RE.search(line) or SIGNAL_RE.search(line)
        if sig_match:
            signal = sig_match.group(0)
            if sig_match.re is SIGNAL_FIELD_RE:
                signal = sig_match.group(1)
        if metadata.get("target_signal"):
            signal = metadata["target_signal"]

        txn = None
        txn_match = TXN_RE.search(line)
        if txn_match:
            txn = txn_match.group(1)

        events.append(
            FailEvent(
                fail_time=_nearby_time(lines, idx),
                severity=sev,
                component=component,
                message=line.strip(),
                candidate_signal=signal,
                transaction_id=txn,
                line=idx + 1,
                metadata=metadata,
            )
        )

    primary = next((event for event in events if event.fail_time), events[0] if events else None)
    return {
        "log": str(path),
        "event_count": len(events),
        "primary_event": primary.to_dict() if primary else None,
        "events": [event.to_dict() for event in events],
    }


# ---------------------------------------------------------------------------
# HBM2E verification report parser
# ---------------------------------------------------------------------------

# Matches: "Channel[2] @ 15609908"
_CHANNEL_HEADER_RE = re.compile(r"^Channel\[(\d+)\]\s+@\s+(\d+)")
# Matches: "[ERROR] PC0 DQ mismatch! Actual: 0x4Z9Z, Expected: 0xeZ5Z (z_mask=0xFFF0)"
_ERROR_LINE_RE = re.compile(
    r"^\[ERROR\]\s+(PC\d+)\s+(DQ|DBI|ECC|RDQS_t|RDQS_c|PAR|DERR|AERR)\s+mismatch!\s+"
    r"Actual:\s+(0x[0-9A-Fa-fXxZz]+),\s+Expected:\s+(0x[0-9A-Fa-fXxZz]+)"
    r"(?:\s+\(z_mask=(0x[0-9A-Fa-f]+)\))?"
)
# Matches: "[SKIP]  PC0 PAR: comp_valid=0"
_SKIP_LINE_RE = re.compile(r"^\[SKIP\]\s+(PC\d+)\s+(PAR|DERR|AERR):\s+comp_valid=0")
# Matches: "Channel[2] Total Errors: 103"
_SUMMARY_RE = re.compile(r"^Channel\[(\d+)\]\s+Total Errors:\s+(\d+)")
# Matches: "Channel[2] DQ Errors: 65"
_BREAKDOWN_RE = re.compile(r"^Channel\[(\d+)\]\s+(DQ|RDQS|DBI|ECC|PAR|DERR|AERR)\s+Errors:\s+(\d+)")


def _classify_mismatch(actual: str, expected: str) -> str:
    """Classify a mismatch based on Z/X content.

    Returns one of:
    - "z_artifact": both sides have Z/X at identical positions, non-Z bits match
    - "z_mismatch": both sides have Z/X but non-Z bits also differ
    - "real": no Z/X in either value — genuine data mismatch
    """
    has_zx_actual = any(c in "XxZz" for c in actual)
    has_zx_expected = any(c in "XxZz" for c in expected)
    if has_zx_actual or has_zx_expected:
        return "z_mismatch"  # Z-containing — needs waveform to determine if artifact
    return "real"


def parse_hbm2e_report(path: Path) -> dict:
    """Parse an HBM2E verification report (hbm2e_general_report_*.log).

    Returns structured data with per-channel error breakdown, classified
    mismatch events, and triage hints.
    """
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()

    channels: dict[int, dict] = {}
    current_channel: int | None = None
    current_time: str | None = None
    error_events: list[dict] = []
    skip_count = 0
    summary_data: dict[int, dict] = {}

    for line in lines:
        ch_match = _CHANNEL_HEADER_RE.match(line)
        if ch_match:
            current_channel = int(ch_match.group(1))
            current_time = ch_match.group(2)
            if current_channel not in channels:
                channels[current_channel] = {"error_cycles": 0, "signals": {}}
            channels[current_channel]["error_cycles"] += 1
            continue

        err_match = _ERROR_LINE_RE.match(line)
        if err_match and current_channel is not None:
            pc, signal, actual, expected = err_match.group(1), err_match.group(2), err_match.group(3), err_match.group(4)
            z_mask = err_match.group(5)
            category = _classify_mismatch(actual, expected)
            event = {
                "channel": current_channel,
                "time": current_time,
                "pc": pc,
                "signal": signal,
                "actual": actual,
                "expected": expected,
                "z_mask": z_mask,
                "category": category,
            }
            error_events.append(event)
            sig_key = f"{pc}_{signal}"
            channels[current_channel].setdefault("signals", {})
            channels[current_channel]["signals"][sig_key] = channels[current_channel]["signals"].get(sig_key, 0) + 1
            continue

        skip_match = _SKIP_LINE_RE.match(line)
        if skip_match:
            skip_count += 1
            continue

        sum_match = _SUMMARY_RE.match(line)
        if sum_match:
            ch = int(sum_match.group(1))
            summary_data.setdefault(ch, {})["total_errors"] = int(sum_match.group(2))
            continue

        bd_match = _BREAKDOWN_RE.match(line)
        if bd_match:
            ch = int(bd_match.group(1))
            sig = bd_match.group(2)
            summary_data.setdefault(ch, {})[f"{sig.lower()}_errors"] = int(bd_match.group(3))
            continue

    # Classify error events
    real_count = sum(1 for e in error_events if e["category"] == "real")
    z_count = sum(1 for e in error_events if e["category"] in ("z_mismatch", "z_artifact"))

    # Identify dominant failing channel
    if summary_data:
        dominant_ch = max(summary_data, key=lambda ch: summary_data[ch].get("total_errors", 0))
        dominant_errors = summary_data[dominant_ch].get("total_errors", 0)
    else:
        dominant_ch = None
        dominant_errors = 0

    # Triage hints
    triage = []
    if z_count > real_count:
        triage.append("Majority of mismatches contain Z/X values — check dword_remap Z-insertion alignment before treating as real data corruption")
    if skip_count > 0:
        triage.append(f"{skip_count} comparisons were skipped (comp_valid=0) — these are correctly gated")
    if dominant_ch is not None and dominant_errors > 0:
        non_dominant = sum(v.get("total_errors", 0) for ch, v in summary_data.items() if ch != dominant_ch)
        if non_dominant == 0:
            triage.append(f"All errors isolated to Channel[{dominant_ch}] — check channel-specific wiring, remap, and PHY path")

    return {
        "report": str(path),
        "total_error_events": len(error_events),
        "real_mismatches": real_count,
        "z_mismatches": z_count,
        "skipped_comparisons": skip_count,
        "channels_with_errors": sorted(channels.keys()),
        "dominant_channel": dominant_ch,
        "dominant_channel_errors": dominant_errors,
        "channel_summary": {str(ch): data for ch, data in summary_data.items()},
        "channel_detail": {str(ch): data for ch, data in channels.items()},
        "triage_hints": triage,
        "error_events": error_events[:50],  # cap to avoid huge output
    }
