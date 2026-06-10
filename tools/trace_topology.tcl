# Verdi batch KDB fan-in trace.
#
# Invoked by the fsdb-agent remote runner as:
#
#   xvfb-run -a verdi -batch -kdb $KDB_DIR -play trace_topology.tcl
#
# Environment in:
#   KDB_DIR        path to VCS -kdb database (typically <case>/simv.daidir)
#   TRACE_SIGNAL   dot-form target signal (e.g. tb_top.u_dut.foo)
#   TRACE_DEPTH    fan-in depth target
#   TRACE_OUT      output text file (consumed by pipeline._parse_trace_output)
#
# Output format:
#   "# key=value" metadata lines, then one signal-path per line (dot-form).
#
# Verdi 2023 exposes several fan-in trace surfaces:
#   - npiSchTraceFanIn  / npiSchTraceFanInStart  / npiSchTraceFanInNext  (NPI iterator)
#   - schTraceFanIn / schTraceFanInByLevel / schTraceFanInForVerdi      (schematic trace)
#   - srcTraceFanIn                                                     (source trace)
# This script tries each, captures whatever returns a non-empty result, and
# leaves status=NO_TRACE_API when nothing works so the Python pipeline can
# fall back to the heuristic topology.

set kdb_dir       $env(KDB_DIR)
set trace_signal  $env(TRACE_SIGNAL)
set trace_depth   $env(TRACE_DEPTH)
set trace_out     $env(TRACE_OUT)

set fp [open $trace_out w]
puts $fp "# kdb_dir=$kdb_dir"
puts $fp "# trace_signal=$trace_signal"
puts $fp "# trace_depth=$trace_depth"
flush $fp

set status "NO_TRACE_API"
set tried [list]
set collected [list]

# 1. NPI iterator pattern (preferred — designed for programmatic use).
if { [info commands npiSchTraceFanInStart] ne "" } {
    lappend tried npiSchTraceFanInStart
    set handle ""
    if { ![catch { set handle [npiSchTraceFanInStart $trace_signal] }] && $handle ne "" } {
        set guard 0
        set limit [expr {$trace_depth * 200 + 50}]
        while { $guard < $limit } {
            if { [catch { set next_item [npiSchTraceFanInNext $handle] }] } { break }
            if { $next_item eq "" || $next_item eq "0" } { break }
            lappend collected $next_item
            incr guard
        }
        catch { npiSchTraceFanInEnd $handle }
        if { [llength $collected] > 0 } { set status "TRACED_npi_iterator" }
    }
}

# 2. One-shot fan-in commands. The first non-empty return wins.
if { $status eq "NO_TRACE_API" } {
    foreach cmd_template {
        {npiSchTraceFanIn $trace_signal $trace_depth}
        {schTraceFanIn $trace_signal $trace_depth}
        {schTraceFanInByLevel $trace_signal $trace_depth}
        {schTraceFanInForVerdi $trace_signal $trace_depth}
        {srcTraceFanIn $trace_signal $trace_depth}
        {npiSrcTraceFanIn $trace_signal $trace_depth}
    } {
        set head [lindex $cmd_template 0]
        if { [info commands $head] eq "" } { continue }
        lappend tried $head
        set raw ""
        if { ![catch { set raw [eval $cmd_template] }] && $raw ne "" } {
            set status "TRACED_$head"
            lappend collected $raw
            break
        }
    }
}

puts $fp "# tried=[join $tried ,]"
puts $fp "# status=$status"

set raw_idx 0
foreach blob $collected {
    set raw_one_line [string map [list "\n" " " "\t" " "] $blob]
    puts $fp "# raw_sample_$raw_idx=[string range $raw_one_line 0 600]"
    incr raw_idx
}

# 3. Best-effort: extract hierarchical names from whatever the trace returned.
#    The pipeline parser de-duplicates and validates, so emitting extra tokens
#    is harmless.
foreach blob $collected {
    foreach token [split $blob " \n\t,;|()\[\]\{\}\""] {
        set token [string trim $token]
        if { $token eq "" } { continue }
        if { [string match "*.*" $token] } {
            puts $fp $token
        }
    }
}

close $fp
exit 0
