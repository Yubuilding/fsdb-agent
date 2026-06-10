# Usage

## Case Layout

```text
case_dir/
  sim.log
  fail.fsdb          # optional for dry-run package generation
  simv.daidir/       # optional VCS -kdb database
  spec_snippet.md    # optional
```

## Generate Debug Package

```bash
python run_debug.py \
  --case case_dir \
  --out debug_out/my_case \
  --top tb_top.u_dut \
  --fail-signal tb_top.u_dut.some_signal \
  --depth 3
```

## In a VCS/Verdi 2023 Environment

After reviewing the generated command script:

```bash
bash debug_out/my_case/run_fsdb_extract.sh
verdi -ssf debug_out/my_case/focus.fsdb -play debug_out/my_case/open_case.tcl
```

Then replace or regenerate `wave_report.json` from `fsdbreport`/WaveUtils output and rerun analysis tools.

## OneTrace Contributor Output

Remote execution with `--execute-tools --remote <host>` also generates
`onetrace_contributors.json` when the case has `simv.daidir` and `fail.fsdb`.
This artifact is the machine-readable place to check whether Verdi exposed
active contributors, inactive contributors, or only generic contributor records
at the fail cursor. Treat `NO_CONTRIBUTOR_API` as a tool-surface limitation, not
as evidence that the signal has no contributors.

For HBM2E verification reports, the first compare mismatch from
`hbm2e_general_report_*.log` is the preferred extraction cursor. This avoids
spending the focus window on unrelated simulator diagnostics in `sim.log`.

Wave CSV generation is per signal. The generated `focus.csv` is an index that
maps each requested signal to a per-signal CSV under `focus_signals/`. If
`focus.fsdb` yields no transitions, remote runs retry the same bounded window
directly against `fail.fsdb` and preserve the reason in `wave_report.json`.

## Guarded Interactive EDA Control

Use the built-in session controller when a case needs a few interactive UCLI
queries.

License boundary: `fsdb-agent` must not depend on 2cli, call 2cli, copy 2cli
code, or vendor any 2cli runtime files. Keep EDA control inside the native
session controller unless a human explicitly runs an external tool outside the
`fsdb-agent` flow.

```bash
python3 -m fsdb_agent.eda_session \
  --cwd case_dir \
  --log debug_out/my_case/ucli_transcript.log \
  --cmd help \
  --cmd 'help get' \
  -- simv -no_save -ucli
```

The controller starts the EDA process, waits for a prompt such as `ucli%`, sends
the requested commands, records a transcript, and closes the session. Commands
that can rerun simulation or rewrite waveform output are blocked by default.
Only use `--allow-dangerous` when running in an isolated copy of the case.
