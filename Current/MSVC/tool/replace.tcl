#!/usr/bin/tclsh
#
# replace.tcl -- Apply case-insensitive literal replacements to one file.
# Usage: tclsh replace.tcl FILE OLD NEW ?OLD NEW ...?
#
# Preserve binary data and the original tool's final newline behavior.
# The adjacent file_utils.tcl reserves a sibling and installs the completed
# output with rollback on Windows Jim. No fixed .tmp name or pid is used.

source [file join [file dirname [string map {\\ /} [info script]]] file_utils.tcl]

if {$argc < 3 || $argc % 2 == 0} {
    error "Usage: replace.tcl FILE OLD NEW ?OLD NEW ...?"
}
set filename [lindex $argv 0]
set fd [open $filename rb]
try {
    set source [read -nonewline $fd]
} finally {
    close $fd
}
set patched [string map -nocase [lrange $argv 1 end] $source]
with_staged_file $filename fd {
    fconfigure $fd -translation binary
    puts $fd $patched
}
