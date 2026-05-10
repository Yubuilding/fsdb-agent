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

