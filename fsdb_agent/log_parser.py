from __future__ import annotations

import re
from dataclasses import dataclass, asdict
from pathlib import Path


SEVERITY_PATTERNS = [
    "UVM_FATAL",
    "UVM_ERROR",
    "UVM_WARNING",
    "Error-",
    "Assertion failed",
    "scoreboard mismatch",
    "mismatch",
]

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


@dataclass
class FailEvent:
    fail_time: str | None
    severity: str
    component: str | None
    message: str
    candidate_signal: str | None
    transaction_id: str | None
    line: int

    def to_dict(self) -> dict:
        return asdict(self)


def _severity(line: str) -> str | None:
    for pattern in SEVERITY_PATTERNS:
        if pattern.lower() in line.lower():
            if pattern == "Error-":
                return "VCS_ERROR"
            if pattern.lower() == "mismatch":
                return "MISMATCH"
            return pattern.upper().replace(" ", "_")
    return None


def _nearby_time(lines: list[str], index: int) -> str | None:
    for offset in (0, -1, 1, -2, 2):
        pos = index + offset
        if 0 <= pos < len(lines):
            match = TIME_RE.search(lines[pos])
            if match:
                return match.group(1).replace(" ", "")
    return None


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

        signal = None
        sig_match = SIGNAL_FIELD_RE.search(line) or SIGNAL_RE.search(line)
        if sig_match:
            signal = sig_match.group(0)
            if sig_match.re is SIGNAL_FIELD_RE:
                signal = sig_match.group(1)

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
            )
        )

    primary = next((event for event in events if event.fail_time), events[0] if events else None)
    return {
        "log": str(path),
        "event_count": len(events),
        "primary_event": primary.to_dict() if primary else None,
        "events": [event.to_dict() for event in events],
    }
