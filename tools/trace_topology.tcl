# Minimal Verdi/KDB fan-in trace template.
#
# This is intentionally conservative because Tcl APIs differ across Verdi
# releases. Validate commands with your VCS/Verdi 2023 installation first.
#
# Expected variables:
#   env(KDB_DIR)       VCS -kdb database or simv.daidir path
#   env(TRACE_SIGNAL)  target signal path
#   env(TRACE_DEPTH)   fan-in depth
#   env(TRACE_OUT)     output text path

set kdb_dir $env(KDB_DIR)
set trace_signal $env(TRACE_SIGNAL)
set trace_depth $env(TRACE_DEPTH)
set trace_out $env(TRACE_OUT)

set fp [open $trace_out w]
puts $fp "KDB_DIR=$kdb_dir"
puts $fp "TRACE_SIGNAL=$trace_signal"
puts $fp "TRACE_DEPTH=$trace_depth"
puts $fp ""
puts $fp "TODO: replace this template with verified Verdi 2023 nTrace Tcl commands."
puts $fp "Suggested manual check: open design with -kdb, run fan-in trace for TRACE_SIGNAL, export path."
close $fp

