#!/usr/bin/tclsh
#
# copy_here.tcl -- Copy files and directories into the current directory.
#
# Each argument may be:
#   * a literal file path
#   * a literal directory path
#   * a glob pattern matching files and/or directories
#
# Windows paths may use either forward slashes or backslashes. Input
# backslashes are converted to forward slashes before any path processing.
#
# Copy each tree to a staging directory before replacing its destination.
# The adjacent file_utils.tcl supplies path checks and rollback. SQLite's
# bootstrap Jim only copies individual files, so walk directories explicitly
# there. Full Tcl handles its own recursive copies.
#
# Usage:
#   tclsh copy_here.tcl PATH_OR_GLOB ?PATH_OR_GLOB ...?
#
# Examples:
#   tclsh copy_here.tcl file1.c include
#   tclsh copy_here.tcl "*.c" "*.h"
#   tclsh copy_here.tcl "B:\src\include\*"
#   tclsh copy_here.tcl "B:/src/include/*"
#
# https://chatgpt.com/c/6a6304a0-4120-83eb-a07a-3138ad187229

source [file join [file dirname [string map {\\ /} [info script]]] file_utils.tcl]

proc usage {{channel stdout}} {
    puts $channel "Usage: tclsh copy_here.tcl PATH_OR_GLOB ?PATH_OR_GLOB ...?"
    puts $channel ""
    puts $channel "Copy files, directories, or glob matches into the current directory."
}

proc expandArgument {argument} {
    set argument [string map {\\ /} $argument]

    if {[file exists $argument]} {
        return [list $argument]
    }

    return [glob -nocomplain -- $argument]
}

# Both paths are absolute. Bootstrap Jim does not accept "file copy --".
proc copyTree {source target} {
    if {$::tcl_platform(engine) ne "Jim" || [file type $source] eq "file"} {
        file copy $source $target
    } elseif {[file type $source] eq "directory"} {
        file mkdir $target
        foreach name [readdir $source] {
            if {$name in {. ..}} { continue }
            copyTree [file join $source $name] [file join $target $name]
        }
    } else {
        error "unsupported source type: $source"
    }
}

# Keep old and new trees separate. Never remove the backup after a failed
# restore. Only remove the staging directory when it is empty.
proc copyOne {matchedPath destinationDir} {
    global seen
    set source [file normalize $matchedPath]
    set key [path_compare_form $source]
    if {[info exists seen($key)]} { return }
    set seen($key) 1
    set name [file tail $source]
    if {$name eq ""} { error "cannot determine the source name" }
    set destination [file join $destinationDir $name]
    if {[path_is_within $source $destination] || [path_is_within $destination $source]} {
        error "source and destination overlap"
    }

    set lock [open_sibling $destination tmp marker]
    try {
        close $lock
        set stage "$marker.dir"
        if {[file exists $stage] || ![catch {file lstat $stage stat}]} {
            error "staging directory already exists: $stage"
        }
        file mkdir $stage
        set new [file join $stage new]
        set old [file join $stage old]
        try {
            copyTree $source $new
            if {[file exists $destination] || ![catch {file lstat $destination stat}]} {
                file rename $destination $old
                finish_install $new $destination $old
                file delete -force $old
            } else {
                file rename $new $destination
            }
        } finally {
            catch {file delete -force $new}
            catch {file delete $stage}
        }
    } finally {
        file delete $marker
    }
    puts "Copied: $source -> $destination"
}

if {[llength $argv] == 0} {
    usage stderr
    exit 2
}

if {[llength $argv] == 1 && [lindex $argv 0] in {-h --help}} {
    usage
    exit 0
}

set destinationDir [file normalize .]
set failed 0

array set seen {}

foreach rawArgument $argv {
    set matches [expandArgument $rawArgument]

    if {[llength $matches] == 0} {
        puts stderr "ERROR: No matches: $rawArgument"
        set failed 1
        continue
    }

    foreach matchedPath $matches {
        if {[catch {copyOne $matchedPath $destinationDir} message]} {
            puts stderr "ERROR: Cannot copy \"$matchedPath\": $message"
            set failed 1
        }
    }
}

exit $failed
