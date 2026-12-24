# Harness entry point. Only the selected C roots may be replaced. Local
# dependencies are expanded in memory, including SQLite's own headers.
#
# Usage from tsrc: jimsh0 bundle_staged.tcl FILE.c ... ?--headers NAME ...?
set argv [linsert $argv 0 --staged]
source [file join [file dirname [string map {\\ /} [info script]]] bundle_extra_src.tcl]
