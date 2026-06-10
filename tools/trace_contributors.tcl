# Verdi batch OneTrace contributor probe.
#
# Invoked by the fsdb-agent remote runner as:
#
#   xvfb-run -a verdi -batch -kdb $KDB_DIR -ssf $FSDB_PATH -play trace_contributors.tcl
#
# Environment in:
#   KDB_DIR        path to VCS -kdb database (typically <case>/simv.daidir)
#   FSDB_PATH      path to the FSDB that covers TRACE_TIME
#   TRACE_SIGNAL   dot-form target signal (e.g. tb_top.u_dut.foo)
#   TRACE_TIME     cursor time (e.g. 20240000ps)
#   TRACE_DEPTH    contributor trace depth target
#   TRACE_OUT      output text file (consumed by pipeline._parse_contributor_output)
#
# Output format:
#   "# key=value" metadata lines, then tab-separated records:
#   ACTIVE<TAB><signal-or-token><TAB><raw command output>
#   INACTIVE<TAB><signal-or-token><TAB><raw command output>
#   CONTRIBUTOR<TAB><signal-or-token><TAB><raw command output>
#
# Verdi's GUI OneTrace can classify active and inactive contributors at a
# waveform cursor. Tcl/NPI command names vary by release and installed feature
# set, so this script probes candidate command names and records what exists.

set kdb_dir       $env(KDB_DIR)
set fsdb_path     $env(FSDB_PATH)
set trace_signal  $env(TRACE_SIGNAL)
set trace_time    $env(TRACE_TIME)
set trace_depth   $env(TRACE_DEPTH)
set trace_out     $env(TRACE_OUT)

set fp [open $trace_out w]
puts $fp "# kdb_dir=$kdb_dir"
puts $fp "# fsdb_path=$fsdb_path"
puts $fp "# trace_signal=$trace_signal"
puts $fp "# trace_time=$trace_time"
puts $fp "# trace_depth=$trace_depth"
flush $fp

set tried [list]
set status "NO_CONTRIBUTOR_API"
set active_raw [list]
set inactive_raw [list]
set generic_raw [list]
set trace_errors [list]

if { [catch {
    set available [list]
    foreach pattern [list *OneTrace* *oneTrace* *Trace* *trace* *Contributor* *contributor* *Driver* *driver* *Load* *load* *Cone* *cone*] {
        foreach cmd [info commands $pattern] {
            if { [lsearch -exact $available $cmd] < 0 } {
                lappend available $cmd
            }
        }
    }
    puts $fp "# available_trace_commands=[join [lrange [lsort $available] 0 120] ,]"
} inv_err] } {
    puts $fp "# command_inventory_error=$inv_err"
}
flush $fp

proc try_collect {cmd_template tried_var out_var errors_var} {
    upvar $tried_var tried
    upvar $out_var collected
    upvar $errors_var trace_errors
    set head [lindex $cmd_template 0]
    if { [info commands $head] eq "" } { return 0 }
    lappend tried $head
    set raw ""
    if { [catch { set raw [uplevel 1 $cmd_template] } err] } {
        lappend trace_errors "$head:$err"
        return 0
    }
    if { $raw eq "" || $raw eq "0" } { return 0 }
    set raw_lower [string tolower $raw]
    set head_lower [string tolower $head]
    if { [string match "*usage:*" $raw_lower] || [string match "*invalid $head_lower*" $raw_lower] } {
        lappend trace_errors "$head:$raw"
        return 0
    }
    lappend collected $raw
    return 1
}

proc try_iterator {start_cmd next_cmd end_cmd trace_signal trace_depth tried_var out_var errors_var} {
    upvar $tried_var tried
    upvar $out_var collected
    upvar $errors_var trace_errors
    if { [info commands $start_cmd] eq "" || [info commands $next_cmd] eq "" } { return 0 }
    lappend tried $start_cmd
    set handle ""
    set err ""
    if { [catch { set handle [$start_cmd $trace_signal] } err] || $handle eq "" || $handle eq "0" } {
        lappend trace_errors "$start_cmd:$err"
        return 0
    }
    set local [list]
    set guard 0
    set limit [expr {$trace_depth * 200 + 50}]
    while { $guard < $limit } {
        if { [catch { set next_item [$next_cmd $handle] } err] } {
            lappend trace_errors "$next_cmd:$err"
            break
        }
        if { $next_item eq "" || $next_item eq "0" } { break }
        lappend local $next_item
        incr guard
    }
    if { $end_cmd ne "" && [info commands $end_cmd] ne "" } {
        catch { $end_cmd $handle }
    }
    if { [llength $local] == 0 } { return 0 }
    lappend collected [join $local " "]
    return 1
}

proc has_signal_token {blobs} {
    foreach blob $blobs {
        foreach token [split $blob " \n\t,;|()\[\]\{\}\""] {
            set token [string trim $token]
            if { $token eq "" } { continue }
            if { [string match "*.*" $token] || [string match "*/*" $token] } {
                return 1
            }
        }
    }
    return 0
}

# Cursor/wave setup is best-effort. Some Verdi builds expose wv/db commands in
# batch, others do not; contributor commands may still consume TRACE_TIME args.
foreach setup_cmd {
    {wvOpenFile $fsdb_path}
    {wvSetCursor -time $trace_time}
    {debLoadSimResult $fsdb_path}
    {nWaveOpenDatabase $fsdb_path}
} {
    set head [lindex $setup_cmd 0]
    if { [info commands $head] ne "" } {
        catch { eval $setup_cmd }
    }
}

# Candidate commands for active and inactive contributors. These are deliberately
# probed instead of assumed; the generated metadata tells the next run which API
# exists on the installed Verdi release.
foreach cmd_template {
    {npiOneTraceActiveContributors $trace_signal $trace_time $trace_depth}
    {npiTraceActiveContributors $trace_signal $trace_time $trace_depth}
    {npiSrcTraceActiveContributors $trace_signal $trace_time $trace_depth}
    {oneTraceActiveContributors $trace_signal $trace_time $trace_depth}
    {srcTraceActiveContributors $trace_signal $trace_time $trace_depth}
    {schTraceActiveContributors $trace_signal $trace_time $trace_depth}
    {traceActiveContributors $trace_signal $trace_time $trace_depth}
    {pdmlTraceActiveDriver $trace_signal}
    {pdmlTraceActiveDriver $trace_signal $trace_time}
    {pdmlTraceHDLActiveDriver $trace_signal}
    {pdmlTraceHDLActiveDriver $trace_signal $trace_time}
    {pdmlTracePowerActiveDriver $trace_signal}
    {pdmlTracePowerActiveDriver $trace_signal $trace_time}
} {
    if { [try_collect $cmd_template tried active_raw trace_errors] } {
        set status "TRACED_ACTIVE_CONTRIBUTORS"
        break
    }
}

foreach cmd_template {
    {npiOneTraceInactiveContributors $trace_signal $trace_time $trace_depth}
    {npiTraceInactiveContributors $trace_signal $trace_time $trace_depth}
    {npiSrcTraceInactiveContributors $trace_signal $trace_time $trace_depth}
    {oneTraceInactiveContributors $trace_signal $trace_time $trace_depth}
    {srcTraceInactiveContributors $trace_signal $trace_time $trace_depth}
    {schTraceInactiveContributors $trace_signal $trace_time $trace_depth}
    {traceInactiveContributors $trace_signal $trace_time $trace_depth}
    {pdmlShowTraceUnknownReason $trace_signal}
    {pdmlShowTraceUnknownReason $trace_signal $trace_time}
} {
    if { [try_collect $cmd_template tried inactive_raw trace_errors] } {
        if { $status eq "NO_CONTRIBUTOR_API" } { set status "TRACED_INACTIVE_CONTRIBUTORS" }
        break
    }
}

# Generic contributor APIs may already include active/inactive labels in their
# raw text. The Python parser preserves raw records and performs a light label
# split when possible. Continue into this path when active/inactive commands
# returned only a GUI status/window token rather than a parseable signal path.
set labeled_has_tokens [expr {[has_signal_token $active_raw] || [has_signal_token $inactive_raw]}]
if { $status eq "NO_CONTRIBUTOR_API" || !$labeled_has_tokens } {
    foreach cmd_template {
        {npiOneTraceContributors $trace_signal $trace_time $trace_depth}
        {npiTraceContributors $trace_signal $trace_time $trace_depth}
        {npiSrcTraceContributors $trace_signal $trace_time $trace_depth}
	    {oneTraceContributors $trace_signal $trace_time $trace_depth}
	    {srcTraceContributors $trace_signal $trace_time $trace_depth}
	    {schTraceContributors $trace_signal $trace_time $trace_depth}
	    {traceContributors $trace_signal $trace_time $trace_depth}
        {npiSchTraceDriver $trace_signal}
        {npiSchTraceDriver $trace_signal $trace_depth}
        {npiSchTraceLoad $trace_signal}
        {npiSchTraceLoad $trace_signal $trace_depth}
        {npiSchTraceConnectivity $trace_signal}
        {npiSchTraceConnectivity $trace_signal $trace_depth}
        {npiSrcTraceDriver $trace_signal}
        {npiSrcTraceLoad $trace_signal}
        {npiSrcTraceConnectivity $trace_signal}
        {npiNlCondTraceDriver $trace_signal}
        {ecoTraceDriver $trace_signal}
        {ecoTraceLoad $trace_signal}
        {ecoTraceConnectivity $trace_signal}
        {pdmlTraceDriver $trace_signal}
        {pdmlTraceHDLDriver $trace_signal}
        {pdmlTraceLoad $trace_signal}
        {pdmlTraceHDLLoad $trace_signal}
        {pdmlTraceConnectivity $trace_signal}
        {pdmlTraceHDLConnectivity $trace_signal}
    } {
        if { [try_collect $cmd_template tried generic_raw trace_errors] } {
            set status "TRACED_GENERIC_CONTRIBUTORS"
            break
        }
    }
    foreach iterator {
        {npiSchTraceDriverStart npiSchTraceDriverNext npiSchTraceDriverEnd}
        {npiSchTraceLoadStart npiSchTraceLoadNext npiSchTraceLoadEnd}
        {npiSchTraceConnectivityStart npiSchTraceConnectivityNext npiSchTraceConnectivityEnd}
    } {
        if { $status ne "NO_CONTRIBUTOR_API" } { break }
        if { [try_iterator [lindex $iterator 0] [lindex $iterator 1] [lindex $iterator 2] $trace_signal $trace_depth tried generic_raw trace_errors] } {
            set status "TRACED_GENERIC_CONTRIBUTORS"
            break
        }
    }
}

puts $fp "# tried=[join $tried ,]"
puts $fp "# status=$status"
if { [llength $trace_errors] > 0 } {
    puts $fp "# trace_errors=[join [lrange $trace_errors 0 30] ||]"
}

set raw_idx 0
foreach blob $active_raw {
    set raw_one_line [string map [list "\n" " " "\t" " "] $blob]
    puts $fp "# active_raw_sample_$raw_idx=[string range $raw_one_line 0 600]"
    incr raw_idx
}
set raw_idx 0
foreach blob $inactive_raw {
    set raw_one_line [string map [list "\n" " " "\t" " "] $blob]
    puts $fp "# inactive_raw_sample_$raw_idx=[string range $raw_one_line 0 600]"
    incr raw_idx
}
set raw_idx 0
foreach blob $generic_raw {
    set raw_one_line [string map [list "\n" " " "\t" " "] $blob]
    puts $fp "# generic_raw_sample_$raw_idx=[string range $raw_one_line 0 600]"
    incr raw_idx
}

proc emit_records {fp kind blobs} {
    foreach blob $blobs {
        set raw_one_line [string map [list "\n" " " "\t" " "] $blob]
        foreach token [split $blob " \n\t,;|()\[\]\{\}\""] {
            set token [string trim $token]
            if { $token eq "" } { continue }
            if { [string match "*.*" $token] || [string match "*/*" $token] } {
                puts $fp "$kind\t$token\t$raw_one_line"
            }
        }
    }
}

emit_records $fp "ACTIVE" $active_raw
emit_records $fp "INACTIVE" $inactive_raw
emit_records $fp "CONTRIBUTOR" $generic_raw

close $fp
exit 0
