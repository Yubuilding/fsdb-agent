# Quality Guidelines

The core quality target is reproducible EDA debugging. The Agent layer must orchestrate deterministic tools, not invent facts about waveforms or Verdi behavior.

## Required Patterns

- Keep reusable logic in `fsdb_agent/` and CLI adapters thin.
- Add or update unit tests for log parsing, time handling, schema changes, and pipeline output.
- Keep EDA tool execution opt-in with `--execute-tools`.
- Generate shell/Tcl scripts for engineer review before running expensive VCS/Verdi actions.
- Preserve evidence in JSON and Markdown artifacts.
- Prefer local VCS/Verdi 2023 command help over older manuals when syntax conflicts.

## Forbidden Patterns

- No unrestricted shell execution from an Agent.
- No automatic full regression runs.
- No deletion of case input files.
- No direct LLM reading of raw FSDB binary content.
- No committing real `*.fsdb`, `*.vcd`, `simv.daidir/`, or generated `debug_out/`.
- No claiming root cause from missing wave data.

## Testing Requirements

Before committing code changes, run:

```bash
PYTHONPYCACHEPREFIX=/private/tmp/fsdb_agent_pycache python3 -m compileall -q run_debug.py fsdb_agent tools agent tests
PYTHONPYCACHEPREFIX=/private/tmp/fsdb_agent_pycache python3 -m unittest discover -s tests
python3 run_debug.py --case examples/simple_req_ack/case_dir --out debug_out/simple_req_ack --top tb_top.u_dut --fail-signal tb_top.u_dut.u_req_ack.data
```

Use `/private/tmp` for Python cache output when the environment blocks writes to the default user cache.

## Code Review Checklist

- Does the change preserve the deterministic-tool boundary?
- Are generated artifacts stable and documented?
- Are VCS/Verdi 2023 assumptions explicit and reviewable?
- Are tests updated for parser or pipeline behavior?
- Are sensitive or bulky EDA artifacts excluded from Git?
