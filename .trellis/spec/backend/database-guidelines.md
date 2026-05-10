# Database Guidelines

This project currently has no application database, ORM, migrations, or persistent service state. Treat FSDB, JSON reports, Markdown reports, and Trellis task files as file-based artifacts, not as database records.

## File-Based State

- Input case state lives under a user-provided `case_dir/`.
- Generated analysis state lives under `debug_out/<case-name>/`.
- Trellis workflow state lives under `.trellis/tasks/` and `.trellis/workspace/`.
- Do not write hidden state outside the repository except for temporary test output under `/private/tmp`.

## Artifact Contracts

The following JSON files are stable contracts between tools:

- `case_summary.json`
- `fail_window.json`
- `topology_trace.json`
- `fsdb_extract.json`
- `wave_report.json`
- `rule_check.json`
- `suspect_ranking.json`

When changing one of these schemas, update the producer, consumer, tests, and docs together.

## Migration Policy

There are no database migrations. If artifact schemas evolve:

1. Add a version field if backward compatibility is needed.
2. Keep existing fields stable when practical.
3. Document the changed artifact shape in `docs/usage.md`.
4. Add a fixture or unit test that proves old assumptions still hold or are intentionally replaced.

## Naming Conventions

- JSON keys use `snake_case`.
- File paths in JSON should be rendered as strings.
- Time values should be stored with explicit units, usually `ns`.

## Common Mistakes

- Treating `debug_out/` as source of truth. It is generated output and ignored by Git.
- Adding an external database before there is a real multi-user need.
- Changing report JSON shape without updating tests and downstream tools.
