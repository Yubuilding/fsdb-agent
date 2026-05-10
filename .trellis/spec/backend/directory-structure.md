# Directory Structure

This project is a Python-first VCS / Verdi / FSDB debug package generator. It is not a web backend and does not have HTTP routes, ORM models, or service containers. Treat "backend" in Trellis as the deterministic tool layer described in the project report.

## Directory Layout

```text
fsdb-agent/
├── run_debug.py                  # Main CLI entrypoint for the MVP pipeline
├── fsdb_agent/                   # Importable deterministic Python library
│   ├── log_parser.py             # UVM/VCS log parsing
│   ├── pipeline.py               # Pipeline orchestration and artifact generation
│   └── timeutil.py               # Unit-safe time parsing and formatting
├── tools/                        # Thin CLI wrappers around fsdb_agent helpers
├── configs/                      # Project defaults, rule templates, safety whitelist
├── docs/                         # Operator-facing usage and Verdi notes
├── examples/                     # Small runnable cases, not production data
├── tests/                        # stdlib unittest tests
├── agent/                        # Phase-2/3 placeholders for MCP and graph orchestration
└── .trellis/                     # Workflow, specs, task PRDs, journals
```

## Module Organization

- Put reusable logic in `fsdb_agent/`.
- Keep scripts in `tools/` as thin adapters: parse arguments, call library functions, print or write JSON.
- Keep orchestration in `run_debug.py`; do not duplicate pipeline steps in multiple scripts.
- Keep project rules and defaults in `configs/`.
- Keep EDA-tool-specific notes in `docs/` or generated shell/Tcl artifacts, not hidden inside Python comments.
- Keep future MCP/LangGraph code isolated under `agent/` until the deterministic tool layer is stable.

## Naming Conventions

- Python modules and scripts use `snake_case.py`.
- Generated debug artifacts use the report-defined names: `case_summary.json`, `fail_window.json`, `topology_trace.json`, `signal_list.txt`, `wave_report.json`, `rule_check.json`, `suspect_ranking.json`, `report.md`, `open_case.tcl`.
- Task directories under `.trellis/tasks/` should use a short slug that names the work, for example `verdi-2023-waveutils-integration`.

## Examples

- `fsdb_agent/pipeline.py` is the canonical MVP pipeline.
- `tools/parse_uvm_log.py` is the expected pattern for tool wrappers.
- `examples/simple_req_ack/case_dir/sim.log` is the minimal sample case layout.

## Anti-Patterns

- Do not place durable project logic directly in generated `debug_out/` artifacts.
- Do not let an Agent write arbitrary shell runners outside `tools/` or generated per-case scripts.
- Do not mix real customer RTL/FSDB data into `examples/`; use small synthetic examples only.
