# Error Handling

The MVP is a local CLI toolchain. Errors should be clear, deterministic, and safe for engineers running debug jobs around expensive EDA tools.

## Principles

- Fail early for missing required inputs such as `case_dir/sim.log`.
- Generate reviewable command scripts when EDA tools are unavailable instead of silently pretending extraction succeeded.
- Do not delete or mutate case inputs while handling errors.
- Keep JSON status artifacts explicit: use statuses such as `MISSING_FSDB`, `SKIPPED_EXECUTE_FALSE`, `NO_WAVE_DATA`, `FAILED`, or `OK`.

## Patterns

- Library functions may raise standard Python exceptions for programmer errors, for example `FileNotFoundError` for a missing required log.
- CLI wrappers should print JSON or human-readable paths and let non-zero exceptions surface.
- EDA command execution results should be captured into JSON fields: `executed`, `returncode`, `stdout`, `stderr`, and `status`.

## Examples

- `fsdb_agent.pipeline.fsdb_extract()` returns `MISSING_FSDB` when `fail.fsdb` is absent.
- `fsdb_agent.pipeline.plan_window()` returns `NO_FAIL_TIME` if log parsing cannot find a fail time.
- `tools/spec_to_rule.py` marks generated rules as `DRAFT_NEEDS_ENGINEER_BINDING`.

## Common Mistakes

- Do not classify generated command scripts as successful wave extraction.
- Do not hide Verdi/VCS command failures; preserve return code and stderr.
- Do not make the Agent infer root cause from missing data.
