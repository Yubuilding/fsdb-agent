# Verdi Tcl Notes

The checked-in Tcl is a template, not a claim that every command is valid in every Verdi release.

For VCS/Verdi 2023, validate:

- database open command for `simv.daidir` or KDB
- nTrace fan-in command name and output capture
- OneTrace active/inactive contributor command names and output capture
- `wvOpenFile`, `wvAddSignal`, `wvZoom`, `wvSetCursor` behavior
- FSDB extraction flags for `fsdbextract`, `fsdbreport`, or `fsdb2vcd`

The report in the parent folder and the 2019 Markdown manual are reference material. Local 2023 help and installed command behavior are the final authority.

`tools/trace_contributors.tcl` is a probing script, not a hardcoded claim that a
specific OneTrace Tcl/NPI command exists. It records `tried` and `status` in the
generated `onetrace_contributors.json` path so engineers can bind the script to
the exact Verdi 2023 command exposed on yiandisk.

When contributor probing returns `NO_CONTRIBUTOR_API`, inspect
`available_trace_commands` in the raw `onetrace_contributors.txt`; it is a
bounded inventory of Trace/Driver/Load/Contributor-like commands visible in the
batch Verdi session.
