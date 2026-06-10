# FSDB Agent

This repository is the first MVP implementation of the VCS / Verdi / FSDB debug-agent plan in the parent folder report.

The first version deliberately keeps the agent layer small. It builds a deterministic debug package from a simulation case:

```text
sim.log + optional fail.fsdb
  -> case_summary.json
  -> fail_window.json
  -> topology_trace.json
  -> onetrace_contributors.json
  -> signal_list.txt
  -> generated FSDB extraction script
  -> wave_report.json placeholder or tool output
  -> rule_check.json
  -> suspect_ranking.json
  -> report.md
  -> open_case.tcl
```

## Quick Start

```bash
python run_debug.py \
  --case examples/simple_req_ack/case_dir \
  --out debug_out/simple_req_ack \
  --top tb_top.u_dut \
  --fail-signal tb_top.u_dut.u_req_ack.data \
  --depth 3 \
  --pre-window 1000ns \
  --post-window 100ns
```

The default mode does not run VCS, Verdi, or WaveUtils. It only generates files and command scripts. Use `--execute-tools` only inside a prepared VCS/Verdi 2023 environment.

## Verdi OneTrace Contributor Probe

When `--execute-tools --remote <host>` is used and the case contains both
`fail.fsdb` and `simv.daidir`, the pipeline now probes Verdi OneTrace-style
contributor APIs at the fail cursor. The resulting
`onetrace_contributors.json` separates:

- `active_contributors`: contributors Verdi reports as active at the cursor.
- `inactive_contributors`: structurally related contributors that are not active
  at the cursor.
- `generic_contributors`: fallback contributor records when the installed Verdi
  API returns contributors without active/inactive labels.

The Tcl command surface varies by Verdi release, so `tools/trace_contributors.tcl`
records the exact command names it tried. If no batch-accessible contributor API
is available, the artifact reports `NO_CONTRIBUTOR_API` instead of guessing.

When an HBM2E general verification report is present, its first mismatch time is
used as the focus cursor even if `sim.log` also contains earlier simulator noise.

Wave dumping is **PyNPI-first**: the pipeline uploads `tools/pynpi_wave_dump.py`
to the remote Verdi host and reads the original `fail.fsdb` directly through the
`pynpi.waveform` file-handle API (`sig_vc_count` pre-check, then
`sig_value_at`/`sig_value_between`, with `time_scale_unit`-based ps↔native time
conversion), guarded by a 20s timeout. Verified on Verdi V-2023.12-SP2
(2026-06-10): dot-form signal paths, 1ps time scale, end-to-end `status: OK`
in 77ms. On any PyNPI failure the pipeline falls back to per-signal
`fsdbreport` calls so one bad or missing path does not suppress valid signals.
If a sliced `focus.fsdb` has no transitions, the pipeline retries `fsdbreport`
directly on the original `fail.fsdb` within the same bounded time window and
marks the JSON with `fallback_reason`. The final `wave_report.json` records
`wave_backend`, `pynpi_status`, and an ordered `backend_attempts` list with
per-attempt status and `elapsed_ms`.

## Guarded EDA Session Control

`fsdb-agent` includes a small built-in interactive session controller for cases
where direct EDA tool control is needed.

License boundary: do not vendor, copy, import, wrap, or require 2cli in this
repository. The native controller is an independent minimal implementation for
the small command/session subset that `fsdb-agent` needs.

```bash
python3 -m fsdb_agent.eda_session \
  --cwd /path/to/HBM2E_TB \
  --log /tmp/fsdb_agent_ucli.log \
  --cmd help \
  --cmd 'help get' \
  -- out/obj/hbm2e_tb.simv -no_save -ucli +TEST_SEED=1223
```

The session controller waits for known prompts, records a transcript, enforces
timeouts, and blocks dangerous commands such as `run`, `restart`, `force`, and
waveform dump redirection by default. Use `--allow-dangerous` only in an
isolated copied output directory.

## VCS / Verdi 2023 Notes

Source the project EDA environment before executing generated tool scripts:

```bash
which vcs
which verdi
which fsdbextract
which fsdbreport
which fsdb2vcd
```

The MVP generates `run_fsdb_extract.sh` and `open_case.tcl`, but the exact WaveUtils flags and Verdi waveform Tcl commands should be checked against the installed 2023 tool documentation. The 2019 user guide Markdown in the parent folder is useful for concepts and older option names, but local 2023 command help should win when syntax differs.

## Safety Model

- No unrestricted shell execution.
- No automatic full regression runs.
- No deletion of case files.
- No direct LLM access to raw FSDB data.
- EDA tool execution is opt-in via `--execute-tools`.

## Trellis Workflow

This repository is managed with Trellis.

Start each development session with:

```bash
python3 ./.trellis/scripts/get_context.py
```

Read the injected task PRD and the backend specs before changing code:

```bash
cat .trellis/spec/backend/index.md
python3 ./.trellis/scripts/task.py list
```

The current planned iteration is tracked in:

```text
.trellis/tasks/05-10-verdi-2023-waveutils-integration/
```
