# Run the ordinary bundler, then check that every declared local include
# was reached from a C root. Use its graph for nested includes, splicing,
# comments and #pragma once. Undeclared external headers remain untouched.
#
# Usage from tsrc: jimsh0 bundle_staged.tcl FILE.c ... --headers NAME ...
set separator [lsearch -exact $argv --headers]
if {$separator < 1 || $separator + 1 >= [llength $argv]} {
    error "expected C roots followed by --headers and staged include names"
}
set declaredHeaders [lrange $argv [expr {$separator + 1}] end]
set argv [lrange $argv 0 [expr {$separator - 1}]]
source [file join [file dirname [string map {\\ /} [info script]]] bundle_extra_src.tcl]

# The include graph keys are normalized paths. A file of the same name
# inside a subdirectory does not satisfy a declaration in the tsrc root.
foreach header $declaredHeaders {
    set path [graph_path [file join $srcdir $header]]
    if {![info exists includes($path)]} {
        error "$header: declared header was not bundled. Include it by basename from a C source or a reachable header in this group."
    }
}
