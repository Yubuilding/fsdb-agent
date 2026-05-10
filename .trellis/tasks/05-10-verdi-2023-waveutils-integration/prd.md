# Integrate VCS/Verdi 2023 WaveUtils Execution

## Purpose

Move `fsdb-agent` from MVP dry-run package generation toward real VCS/Verdi 2023 execution while preserving the project rule that the Agent orchestrates deterministic, reviewable tools rather than freely operating the EDA environment.

## Background

The current implementation can parse `sim.log`, plan a fail window, create a signal list, generate `run_fsdb_extract.sh`, create placeholder `wave_report.json`, rank missing-data suspects, and write `open_case.tcl` plus `report.md`.

The next iteration should verify the real 2023 tool syntax and replace placeholders with checked command integrations.

The 2019 VCS user guide Markdown in the parent folder is useful reference material, but local VCS/Verdi 2023 command behavior is the authority when syntax differs.

## Scope

In scope:

- Detect VCS/Verdi 2023 tool availability:
  - `vcs`
  - `verdi`
  - `fsdbextract`
  - `fsdbreport`
  - `fsdb2vcd`
- Add an environment inspection command or helper.
- Replace generated `fsdbextract` placeholder flags with verified syntax.
- Add a parser for `fsdbreport` or generated VCD text into `wave_report.json`.
- Keep `--execute-tools` opt-in.
- Preserve command scripts for engineer review before execution.
- Update tests with synthetic command-output fixtures.
- Update `docs/verdi_tcl_notes.md` and `README.md`.

Out of scope:

- Full regression execution.
- Automatic license acquisition or long-running farm scheduling.
- Direct LLM reading of raw FSDB.
- MCP/LangGraph orchestration beyond placeholders.
- Committing real FSDB/VCD/simv outputs.

## Acceptance Criteria

- `python3 run_debug.py ...` still works in dry-run mode without Verdi installed.
- In a sourced VCS/Verdi 2023 environment, `--execute-tools` can run the verified extraction command on a small local case.
- `wave_report.json` contains sampled signal changes in the documented schema.
- Failures from EDA tools are captured in JSON status artifacts with return code and stderr.
- Unit tests cover:
  - tool discovery
  - fsdbreport/VCD parsing fixture
  - missing tool fallback
  - dry-run behavior
- Required checks from `.trellis/spec/backend/quality-guidelines.md` pass.

## Related Files

- `run_debug.py`
- `fsdb_agent/pipeline.py`
- `tools/fsdb_extract.py`
- `tools/fsdb_report.py`
- `tools/gen_verdi_tcl.py`
- `docs/verdi_tcl_notes.md`
- `README.md`
- `.trellis/spec/backend/quality-guidelines.md`

## Risks

- Verdi Tcl and WaveUtils options vary by release and install package.
- Server EDA environment may not match local Mac development environment.
- Large FSDB operations can consume license and disk resources if windows are not constrained.

## Implementation Notes

- Add capability detection before execution.
- Prefer generated command files plus captured execution metadata over hidden subprocess logic.
- Keep all heavy EDA execution behind `--execute-tools`.
- Keep tests runnable on machines without EDA tools by using fixtures and dry-run paths.
