from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

from .log_parser import parse_log
from .timeutil import parse_time


def write_json(path: Path, data: dict | list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def plan_window(summary: dict, pre_window: str, post_window: str) -> dict:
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


def build_signal_list(fail_signal: str | None, summary: dict, topology: dict | None = None) -> list[str]:
    signals: list[str] = []
    for candidate in [
        fail_signal,
        (summary.get("primary_event") or {}).get("candidate_signal"),
    ]:
        if candidate and candidate not in signals:
            signals.append(candidate)
    if topology:
        for item in topology.get("signals", []):
            if item and item not in signals:
                signals.append(item)
    return signals


def fallback_topology(top: str | None, fail_signal: str | None, depth: int) -> dict:
    related = []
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
        "signals": [fail_signal] + related if fail_signal else related,
        "notes": [
            "Verdi/KDB fan-in tracing is not executed in the MVP fallback path.",
            "Use tools/trace_topology.tcl on a VCS -kdb database to replace this approximation.",
        ],
    }


def generate_extract_script(
    path: Path,
    fsdb: Path,
    signal_file: Path,
    focus_fsdb: Path,
    window: dict,
) -> None:
    begin = window.get("begin") or ""
    end = window.get("end") or ""
    script = f"""#!/usr/bin/env bash
set -euo pipefail

# Generated command candidates. Check your VCS 2023 / Verdi WaveUtils syntax.
FSDB={str(fsdb)!r}
SIGNALS={str(signal_file)!r}
OUT={str(focus_fsdb)!r}
BEGIN={begin!r}
END={end!r}

if command -v fsdbextract >/dev/null 2>&1; then
  fsdbextract -i "$FSDB" -o "$OUT" -bt "$BEGIN" -et "$END" -f "$SIGNALS"
elif command -v fsdb2vcd >/dev/null 2>&1; then
  fsdb2vcd "$FSDB" -o "${{OUT%.fsdb}}.vcd" -bt "$BEGIN" -et "$END" -f "$SIGNALS"
else
  echo "No fsdbextract/fsdb2vcd found in PATH. Source the Verdi 2023 environment first." >&2
  exit 127
fi
"""
    path.write_text(script, encoding="utf-8")
    path.chmod(0o755)


def fsdb_extract(
    case_dir: Path,
    out_dir: Path,
    signal_file: Path,
    window: dict,
    execute: bool = False,
) -> dict:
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


def fsdb_report(out_dir: Path, signal_file: Path, execute: bool = False) -> dict:
    focus = out_dir / "focus.fsdb"
    signals = [line.strip() for line in signal_file.read_text(encoding="utf-8").splitlines() if line.strip()]
    script = out_dir / "run_fsdb_report.sh"
    report_path = out_dir / "wave_report.json"
    script.write_text(
        f"""#!/usr/bin/env bash
set -euo pipefail
echo "Replace this stub with your VCS 2023 fsdbreport command for {focus}" >&2
exit 127
""",
        encoding="utf-8",
    )
    script.chmod(0o755)
    report = {
        "status": "NO_WAVE_DATA",
        "focus_fsdb": str(focus),
        "signals": {signal: [] for signal in signals},
        "command_script": str(script),
        "notes": ["Wave extraction is environment-specific; generated scripts are ready for Verdi 2023 adjustment."],
    }
    if execute and focus.exists() and shutil.which("fsdbreport"):
        report["status"] = "FSDBREPORT_AVAILABLE_NOT_IMPLEMENTED"
    write_json(report_path, report)
    return report


def analyze_waveform(wave_report: dict) -> dict:
    events = []
    for signal, changes in wave_report.get("signals", {}).items():
        if not changes:
            events.append(
                {
                    "rule": "wave_data_missing",
                    "status": "UNKNOWN",
                    "signal": signal,
                    "time": None,
                    "details": "No sampled values are available for this signal.",
                }
            )
            continue
        values = [str(item.get("value", "")).lower() for item in changes if isinstance(item, dict)]
        for item, value in zip(changes, values):
            if "x" in value or "z" in value:
                events.append(
                    {
                        "rule": "x_z_propagation",
                        "status": "VIOLATION",
                        "signal": signal,
                        "time": item.get("time"),
                        "details": f"Signal contains unknown/high-Z value {item.get('value')!r}.",
                    }
                )
                break
        unique_values = set(values)
        if len(unique_values) <= 1 and len(changes) > 1:
            events.append(
                {
                    "rule": "stuck_signal",
                    "status": "WARNING",
                    "signal": signal,
                    "time": changes[0].get("time"),
                    "details": "Signal did not change in the extracted window.",
                }
            )
    return {"event_count": len(events), "events": events}


def rank_suspects(analysis: dict, fail_signal: str | None) -> list[dict]:
    weights = {"x_z_propagation": 100, "wave_data_missing": 20, "stuck_signal": 30}
    ranked = []
    for event in analysis.get("events", []):
        score = weights.get(event.get("rule"), 10)
        if fail_signal and event.get("signal") == fail_signal:
            score += 25
        ranked.append(
            {
                "rank": 0,
                "score": score,
                "signal": event.get("signal"),
                "time": event.get("time"),
                "reason": event.get("details"),
                "evidence": [event.get("rule")],
            }
        )
    ranked.sort(key=lambda item: item["score"], reverse=True)
    for idx, item in enumerate(ranked, start=1):
        item["rank"] = idx
    return ranked


def gen_verdi_tcl(out_dir: Path, signals: list[str], window: dict, cursor: str | None) -> Path:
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


def gen_report(out_dir: Path, case_dir: Path, summary: dict, window: dict, topology: dict, extraction: dict, analysis: dict, suspects: list[dict]) -> Path:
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
    ]
    if suspects:
        for item in suspects[:10]:
            lines.append(f"{item['rank']}. `{item['signal']}` score={item['score']} - {item['reason']}")
    else:
        lines.append("No suspects ranked yet. Add wave data or run Verdi extraction.")
    lines.extend(
        [
            "",
            "## 7. Agent 建议",
            "",
            "先用生成的 `run_fsdb_extract.sh` 在 VCS/Verdi 2023 环境中裁剪 focus FSDB，再补齐 `wave_report.json` 后重新运行分析。",
            "",
            "## 8. Verdi 回放",
            "",
            "```bash",
            f"verdi -ssf {out_dir / 'focus.fsdb'} -play {out_dir / 'open_case.tcl'}",
            "```",
        ]
    )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def run_pipeline(
    case_dir: Path,
    out_dir: Path,
    top: str | None,
    fail_signal: str | None,
    depth: int,
    pre_window: str,
    post_window: str,
    execute_tools: bool = False,
) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    log_path = case_dir / "sim.log"
    if not log_path.exists():
        raise FileNotFoundError(f"Missing required log file: {log_path}")

    summary = parse_log(log_path)
    write_json(out_dir / "case_summary.json", summary)

    window = plan_window(summary, pre_window, post_window)
    write_json(out_dir / "fail_window.json", window)

    topology = fallback_topology(top, fail_signal, depth)
    write_json(out_dir / "topology_trace.json", topology)

    signals = build_signal_list(fail_signal, summary, topology)
    signal_file = out_dir / "signal_list.txt"
    signal_file.write_text("\n".join(dict.fromkeys(signals)) + "\n", encoding="utf-8")

    extraction = fsdb_extract(case_dir, out_dir, signal_file, window, execute=execute_tools)
    write_json(out_dir / "fsdb_extract.json", extraction)

    wave = fsdb_report(out_dir, signal_file, execute=execute_tools)
    analysis = analyze_waveform(wave)
    write_json(out_dir / "rule_check.json", analysis)

    suspects = rank_suspects(analysis, fail_signal)
    write_json(out_dir / "suspect_ranking.json", suspects)

    gen_verdi_tcl(out_dir, signals, window, (summary.get("primary_event") or {}).get("fail_time"))
    gen_rerun_dump_suggestion(out_dir, signals, window)
    report = gen_report(out_dir, case_dir, summary, window, topology, extraction, analysis, suspects)

    return {
        "case_summary": str(out_dir / "case_summary.json"),
        "fail_window": str(out_dir / "fail_window.json"),
        "topology_trace": str(out_dir / "topology_trace.json"),
        "signal_list": str(signal_file),
        "report": str(report),
    }
