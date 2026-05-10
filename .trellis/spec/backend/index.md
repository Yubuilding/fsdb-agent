# Backend Development Guidelines

This project is a local Python CLI and deterministic EDA-tool wrapper for VCS / Verdi / FSDB debug workflows.

## Read Order

1. [Directory Structure](./directory-structure.md)
2. [Quality Guidelines](./quality-guidelines.md)
3. [Error Handling](./error-handling.md)
4. [Logging Guidelines](./logging-guidelines.md)
5. [Database Guidelines](./database-guidelines.md)

## Project-Specific Summary

- The first layer is deterministic Python/Tcl/shell tooling.
- The Agent layer is a later orchestration layer and must call whitelisted tools only.
- The system targets VCS/Verdi 2023, while the 2019 manual Markdown in the parent folder is secondary reference material.
- Generated debug output is ignored by Git; source code, specs, examples, and tests are versioned.

## Required Checks

```bash
PYTHONPYCACHEPREFIX=/private/tmp/fsdb_agent_pycache python3 -m compileall -q run_debug.py fsdb_agent tools agent tests
PYTHONPYCACHEPREFIX=/private/tmp/fsdb_agent_pycache python3 -m unittest discover -s tests
python3 run_debug.py --case examples/simple_req_ack/case_dir --out debug_out/simple_req_ack --top tb_top.u_dut --fail-signal tb_top.u_dut.u_req_ack.data
```

## Status

All backend guideline files are filled for the current MVP. Revisit these specs when the project adds real Verdi 2023 command execution, MCP tools, or graph orchestration.
