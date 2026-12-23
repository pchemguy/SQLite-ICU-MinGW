# Read dumpbin /linkermember:2 output on stdin and write a DEF on stdout.
# Keep the harness's alphanumeric-prefix-and-underscore selection policy.
# Also accept sqlite3...Init names. Allow optional x86 C decoration.
# Reject non-C names and import thunks. A successful exit tells the driver
# that it can install the redirected output as sqlite3.def.
set exports {}
while {[gets stdin line] >= 0} {
    if {[regexp {^[0-9]+[ \t]+_?([A-Za-z0-9]+_[A-Za-z0-9_]*|sqlite3[0-9A-Za-z]+Init)(@[0-9]+)?$} [string trim $line] match name]} {
        lappend exports $name
    }
}
set exports [lsort -ascii -unique $exports]
if {[lsearch -exact $exports sqlite3_open] < 0} {
    puts stderr "Export generation failed: sqlite3_open not found."
    exit 1
}
puts EXPORTS
foreach name $exports {
    puts $name
}
# Bootstrap Jim can discard an error when it flushes stdout at shutdown.
flush stdout
