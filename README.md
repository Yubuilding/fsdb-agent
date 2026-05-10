# FSDB Agent

This repository is the first MVP implementation of the VCS / Verdi / FSDB debug-agent plan in the parent folder report.

The first version deliberately keeps the agent layer small. It builds a deterministic debug package from a simulation case:

```text
sim.log + optional fail.fsdb
  -> case_summary.json
  -> fail_window.json
  -> topology_trace.json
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
