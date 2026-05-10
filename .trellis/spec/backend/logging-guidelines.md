# Logging Guidelines

This project currently uses CLI output and generated JSON artifacts instead of a logging framework.

## CLI Output

- `run_debug.py` prints a small JSON map of generated artifact paths.
- Tool wrappers should print machine-readable JSON where possible.
- Long-running future tools should print concise progress, but durable evidence belongs in JSON/Markdown artifacts.

## Artifact Logging

Generated artifacts are the primary audit trail:

- `case_summary.json` records parsed log events.
- `fsdb_extract.json` records extraction command and execution status.
- `rule_check.json` records deterministic rule events.
- `report.md` is the human-facing summary.

## What to Log

- Case path, fail time, severity, and selected fail signal.
- Generated EDA command scripts.
- Tool availability and execution status.
- Rule violations with signal, time, and evidence.

## What NOT to Log

- API tokens, license tokens, usernames/passwords, or internal server credentials.
- Full raw FSDB contents.
- Large RTL source dumps or proprietary customer snippets in generated examples.

## Future Logging

If structured logging is added, prefer Python stdlib `logging` and keep JSON artifacts as the stable interface between pipeline stages.
