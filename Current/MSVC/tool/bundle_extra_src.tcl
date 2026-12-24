# bundle_extra_src.tcl -- Inline local C headers and sources in SQLite's tsrc tree.
#
# Run from tsrc with SQLite's jimsh0 or Tcl 8.6. Pass one or more .c or .h
# filenames directly in that directory. The script itself may live elsewhere.
#
#   jimsh0 path/to/bundle_extra_src.tcl FILE...
#
# Both #include "name" and #include <name> resolve from the current working
# directory, even inside a subdirectory header. An existing local regular file
# is expanded at each include site. Other valid relative includes pass through
# for the compiler. Only the bare names sqlite3.h and sqlite3ext.h become
# no-op comments, even when those files exist locally.
#
# The scan recognizes literal directives across backslash-newline splices and
# respects C comments and quoted literals. It scans all conditional branches
# and leaves macro-based includes for the compiler. Embedded copies of a
# #pragma once header share a guard derived from its normalized path in tsrc.
# The define stays at the pragma site, so an inactive include cannot suppress
# a later active copy. The source header retains its pragma.
#
# Before writing, the script checks the targets, include paths, and reachable
# graph for errors, including cycles. MSVC Jim checks the staging root and
# existing include components for reparse points before expanding them.
# Both walks keep their state in Tcl arrays so include depth does not
# consume bootstrap Jim's call stack.
# The script then patches changed files in place, dependencies first,
# including headers discovered below tsrc. It preserves bytes outside each
# replacement, including mixed line endings.
# The harness calls bundle_staged.tcl to validate declared headers and write
# only the C roots. Keep all other expanded bodies in memory in this mode.
#
# The adjacent file_utils.tcl provides normalized paths, exclusive staging
# and rollback for Windows Jim. A fresh destination needs no backup.
#
# stderr traces each scan, expansion, staging, and installation by default.
# Set BUNDLE_EXTRA_SRC_TRACE=0 to disable tracing. Patched filenames and the
# final counts of scanned and patched files go to stdout.

source [file join [file dirname [string map {\\ /} [info script]]] file_utils.tcl]

set help [string trim {
Usage: jimsh0 path/to/bundle_extra_src.tcl FILE...

Run from tsrc. Each FILE must be a .c or .h filename in the current directory.
Quoted and angle-bracket includes resolve from tsrc at every nesting level.
The script patches changed targets and their local dependencies in place.
Includes of the bare names sqlite3.h and sqlite3ext.h become no-op comments.

Tracing goes to stderr by default. Set BUNDLE_EXTRA_SRC_TRACE=0 to disable it.
Patched filenames and the final counts go to stdout.
}]

set staged [expr {[lindex $argv 0] eq "--staged"}]
set targets $argv
set declaredHeaders {}
if {$staged} {
  set targets [lrange $argv 1 end]
  set separator [lsearch -exact $targets --headers]
  if {$separator >= 0} {
    set declaredHeaders [lrange $targets [expr {$separator + 1}] end]
    set targets [lrange $targets 0 [expr {$separator - 1}]]
    if {![llength $declaredHeaders]} { error "expected staged include names after --headers" }
  }
}

if {[llength $targets] == 0} {
  puts stderr $help
  exit 1
}

set traceBundle [expr {
  ![info exists ::env(BUNDLE_EXTRA_SRC_TRACE)] || $::env(BUNDLE_EXTRA_SRC_TRACE) eq "1"
}]
proc trace_file {operation filename} {
  if {$::traceBundle} {
    puts stderr "$operation [source_name $filename]"
    flush stderr
  }
}

set srcdir [file normalize "."]
msvc_require_plain_path $srcdir

# Padding for SQLite-style section comments.
set s78 \
{*****************************************************************************}

# Return one amalgamator-style section comment.
proc section_comment {text} {
  global s78
  set text [string map [list "/*" "**" "*/" "**"] $text]
  set n [string length $text]
  set nstar [expr {60 - $n}]
  if {$nstar < 0} {
    set nstar 0
  }
  set stars [string range $s78 0 $nstar]
  return "/************** $text $stars/"
}

# Return true if INCLUDE_NAME names a SQLite public header that must become
# a no-op instead of being resolved or expanded.
proc is_sqlite_public_header {includeName} {
  set includeName [string trim $includeName]
  return [expr {
    $includeName eq "sqlite3.h" ||
    $includeName eq "sqlite3ext.h"
  }]
}

# All graph paths have already been normalized beneath the source directory.
proc source_name {path} {
  global srcdir
  return [string range $path [string length "[string trimright $srcdir /]/"] end]
}

# Use the same graph node for Windows spellings that differ only in case.
proc graph_path {path} {
  global spelling
  if {$::tcl_platform(platform) ne "windows"} { return $path }
  set key [path_compare_form $path]
  if {![info exists spelling($key)]} { set spelling($key) $path }
  return $spelling($key)
}

# Validate one top-level target and return its normalized absolute path.
proc resolve_target {name} {
  global srcdir staged

  if {[regexp {[/\\]|^[~]|^[A-Za-z]:} $name]} {
    error "target must be a file name only, without a directory: $name"
  }
  if {[lsearch -exact {.c .h} [string tolower [file extension $name]]] < 0} {
    error "target must have a .c or .h extension: $name"
  }

  set path [file join $srcdir $name]
  if {![file isfile $path]} {
    error "target does not exist or is not a regular file: $path"
  }
  if {$staged} {
    plain_file_exists $path
  } else {
    msvc_require_plain_path $path
  }
  set path [normalize_existing $path]
  if {![path_is_within $srcdir $path]} {
    error "target escapes source directory: $name"
  }
  return [graph_path $path]
}

# Resolve an include name relative to the source base directory.
# Return an empty string when it does not name an existing local regular file.
proc resolve_include {includeName includingFile lineNumber} {
  global srcdir

  set includeName [string map {\\ /} $includeName]
  if {[regexp {^[/~]|^[A-Za-z]:} $includeName]} {
    error "$includingFile:$lineNumber: absolute include path is not allowed: $includeName"
  }

  # Jim on Unix can normalize only existing paths. Track missing components
  # lexically so external headers pass through and ".." is still checked.
  set candidate $srcdir
  foreach part [split $includeName /] {
    if {$part eq "" || $part eq "."} { continue }
    if {$part eq ".."} {
      if {[path_compare_form $candidate] eq [path_compare_form $srcdir]} {
        error "$includingFile:$lineNumber: include escapes source directory: $includeName"
      }
      set candidate [file dirname $candidate]
    } else {
      set candidate "[string trimright $candidate /]/$part"
      if {[file exists $candidate]} {
        msvc_require_plain_path $candidate
        set candidate [normalize_existing $candidate]
        if {![path_is_within $srcdir $candidate]} {
          error "$includingFile:$lineNumber: include escapes source directory: $includeName"
        }
      }
    }
  }

  if {[file isfile $candidate]} {
    return [graph_path $candidate]
  }
  return ""
}

# Read a file as uninterpreted bytes.
proc read_binary_file {filename} {
  set in [open $filename rb]
  try {
    return [read $in]
  } finally {
    close $in
  }
}

# Split file data into physical lines without line terminators.
proc physical_lines {data} {
  set normalized [string map [list "\r\n" "\n" "\r" "\n"] $data]
  set lines [split $normalized "\n"]
  if {[llength $lines] > 0 && [lindex $lines end] eq ""} {
    set lines [lrange $lines 0 end-1]
  }
  return $lines
}

# Return a recognized directive from a spliced line. Mask comments with spaces
# to retain source positions. Quoted literals protect their comment markers.
proc read_directive {line blockVar} {
  upvar 1 $blockVar inBlock
  set clean $line
  set pos 0
  if {$inBlock || [string first "/*" $line] >= 0 || [string first "//" $line] >= 0} {
    set tokenRE {["'<]|/\*|//}
    while {$pos < [string length $line]} {
      if {!$inBlock} {
        if {![regexp -indices -start $pos $tokenRE $line token]} { break }
        lassign $token first last
        set pos [expr {$last + 1}]
        switch -- [string index $line $first] {
          < {
            # An angle-delimited header name is one preprocessing token.
            if {[regexp {^\s*#\s*include\s*$} [string range $clean 0 $first-1]]} {
              set end [string first ">" $line $pos]
              if {$end >= 0} { set pos [expr {$end + 1}] }
            }
            continue
          }
          / {
            if {[string index $line $last] eq "/"} {
              set clean [string range $clean 0 $first-1]
              break
            }
            set inBlock 1
          }
          default {
            # Skip the literal without a recursive regexp on long C strings.
            set quote [string index $line $first]
            while {1} {
              set end [string first $quote $line $pos]
              if {$end < 0} { set pos [string length $line]; break }
              set pos [expr {$end + 1}]
              set i $end
              while {[string index $line $i-1] eq "\\"} { incr i -1 }
              if {($end - $i) % 2 == 0} { break }
            }
            continue
          }
        }
      } else {
        set first $pos
      }
      set end [string first "*/" $line $pos]
      if {$end < 0} {
        set clean [string range $clean 0 $first-1]
        break
      }
      set pos [expr {$end + 2}]
      set clean [string replace $clean $first [expr {$pos - 1}] \
                     [string repeat " " [expr {$pos - $first}]]]
      set inBlock 0
    }
  }

  if {[regexp -indices {^\s*(#)\s*include\s*("[^"]+"|<[^>]+>)\s*$} \
           $clean match hash argument]} {
    lassign $argument first last
    set name [string trim [string range $line $first+1 $last-1]]
    set kind include
  } elseif {[regexp -indices {^\s*(#)\s*pragma\s+(once)\s*$} \
                 $clean match hash argument]} {
    set last [lindex $argument 1]
    set name ""
    set kind once
  } else {
    return {}
  }

  # Keep a preceding comment (especially a closing */ from a previous line)
  # and any trailing comment that continues into the next physical line.
  set first [lindex $hash 0]
  set prefix [string range $line 0 $first-1]
  if {[string trim $prefix] eq ""} { set prefix "" }
  set suffix ""
  if {$inBlock} { set suffix [string range $line $last+1 end] }
  return [list $kind $name $prefix $suffix]
}

# Record one file's direct dependencies and the spans of directives to edit.
proc scan_file {filename} {
  global includes edits once uses

  trace_file scan $filename
  set raw [read_binary_file $filename]
  set lines [physical_lines $raw]
  set lastEol "\n"
  set offset 0
  set inBlock 0
  set includes($filename) {}
  set edits($filename) {}
  set count [llength $lines]

  for {set i 0} {$i < $count} {incr i} {
    set start $offset
    set lineNumber [expr {$i + 1}]
    set line ""
    while {1} {
      set part [lindex $lines $i]
      incr offset [string length $part]
      set eol [string index $raw $offset]
      if {$eol eq "\r" && [string index $raw $offset+1] eq "\n"} { set eol "\r\n" }
      incr offset [string length $eol]
      if {$eol ne ""} { set lastEol $eol }
      if {$eol eq "" || [string index $part end] ne "\\"} {
        append line $part
        break
      }
      append line [string range $part 0 end-1]
      if {$i + 1 == $count} { break }
      incr i
    }

    set directive [read_directive $line inBlock]
    if {![llength $directive]} { continue }
    lassign $directive kind name prefix suffix
    set child ""
    if {$kind eq "once"} {
      # Only the embedded view needs the generated guard.
      set once($filename) 1
    } elseif {[is_sqlite_public_header $name]} {
      set kind public
    } else {
      set child [resolve_include $name [source_name $filename] $lineNumber]
      if {$child eq ""} { continue }
      lappend includes($filename) $child
      incr uses($child)
    }
    # Leave the directive's final physical terminator in the original text.
    set stop [expr {$offset - [string length $eol]}]
    if {$eol eq ""} { set eol $lastEol }
    lappend edits($filename) [list $start $stop $kind $name $child $prefix $suffix $eol]
  }
}

# Push children in reverse order so the first include is scanned first.
proc scan_graph {roots} {
  global includes
  set count 0
  foreach root [lreverse $roots] { set pending([incr count]) $root }
  while {$count > 0} {
    set filename $pending($count)
    incr count -1
    if {[info exists includes($filename)]} { continue }
    scan_file $filename
    foreach child [lreverse $includes($filename)] {
      set pending([incr count]) $child
    }
  }
}

# Each frame holds the active file and its next child. An edge to an active
# file closes a cycle. A finished file can be shared by any number of parents.
proc dependency_order {roots} {
  global includes
  set order {}
  foreach root $roots {
    if {[info exists done($root)]} { continue }
    set depth 0
    set path(0) $root
    set next(0) 0
    set active($root) 0
    while {$depth >= 0} {
      set filename $path($depth)
      if {$next($depth) == [llength $includes($filename)]} {
        unset active($filename)
        set done($filename) 1
        lappend order $filename
        incr depth -1
        continue
      }

      set child [lindex $includes($filename) $next($depth)]
      incr next($depth)
      if {[info exists done($child)]} { continue }
      if {[info exists active($child)]} {
        set names {}
        for {set i $active($child)} {$i <= $depth} {incr i} {
          lappend names [source_name $path($i)]
        }
        lappend names [source_name $child]
        error "local include cycle detected: [join $names { -> }]"
      }
      incr depth
      set path($depth) $child
      set next($depth) 0
      set active($child) $depth
    }
  }
  return $order
}

# Encode punctuation (including underscores) unambiguously. Use the same
# identifier across independent invocations that share a translation unit.
proc once_guard {filename} {
  set guard SQLITE_BUNDLE_ONCE_
  foreach ch [split [path_compare_form [source_name $filename]] ""] {
    if {[regexp {^[a-zA-Z0-9]$} $ch]} {
      append guard $ch
    } else {
      append guard [format "_%06X" [scan $ch %c]]
    }
  }
  return $guard
}

# Copy untouched spans verbatim. New lines inside an insertion use the
# terminator of the directive they replace, including in mixed-ending files.
proc expanded_file_data {filename original forEmbedding} {
  global edits embedded once
  set result ""
  set offset 0
  foreach edit $edits($filename) {
    lassign $edit first stop kind name child prefix suffix eol
    if {$kind eq "once" && !$forEmbedding} { continue }
    append result [string range $original $offset $first-1] $prefix
    switch -- $kind {
      once   { append result "#define [once_guard $filename] 1" }
      public { append result "/* bundle_extra_src: sqlite public header already supplied */" }
      include {
        append result [section_comment "Begin file $name"] $eol
        if {[info exists embedded($child)]} {
          set body $embedded($child)
        } else {
          set body [read_binary_file $child]
        }
        if {[info exists once($child)]} { append result "#ifndef [once_guard $child]" $eol }
        if {$body ne ""} {
          set content [join [physical_lines $body] $eol]
          append result $content $eol
          if {[string index $content end] eq "\\"} { append result $eol }
        }
        if {[info exists once($child)]} { append result "#endif" $eol }
        append result [section_comment "End of $name"]
      }
    }
    append result $suffix
    set offset $stop
  }
  if {$offset == 0} { return $original }
  append result [string range $original $offset end]
  return $result
}

# Embedded headers may need further expansion without permission to
# replace them. Only a real #pragma once introduces an include guard.
proc expand_file {filename writable} {
  global edits embedded once
  if {![llength $edits($filename)]} { return 0 }
  trace_file expand $filename
  set original [read_binary_file $filename]
  if {!$writable || [info exists once($filename)]} {
    set embedded($filename) [expanded_file_data $filename $original 1]
    if {!$writable} { return 0 }
  }
  set expanded [expanded_file_data $filename $original 0]
  if {$expanded eq $original} {
    return 0
  }

  trace_file stage $filename
  with_staged_file $filename tmpChannel {
    fconfigure $tmpChannel -translation binary
    puts -nonewline $tmpChannel $expanded
  } {
    trace_file install $filename
  }

  return 1
}

array set edits {}
array set embedded {}
array set once {}
array set uses {}
array set spelling {}
array set includes {}
set roots {}

# Phase 1: validate targets and scan the complete graph without changing files.
foreach target $targets {
  if {$staged && [string tolower [file extension $target]] ne ".c"} {
    error "expected a staged C root: $target"
  }
  set path [resolve_target $target]
  if {[lsearch -exact $roots $path] < 0} {
    lappend roots $path
  }
}
scan_graph $roots

# Phase 2: produce a dependency-first order and reject cycles before writing.
set order [dependency_order $roots]

# A same-named file in a subdirectory cannot satisfy a declaration in tsrc.
foreach header $declaredHeaders {
  set path [graph_path [file join $srcdir $header]]
  if {![info exists includes($path)]} {
    error "$header: declared header was not bundled. Include it by basename from a C source or a reachable header in this group."
  }
}

# Phase 3: expand leaves before parents. Discovery alone never grants
# write permission in harness mode, even for a declared header.
set changed 0
foreach filename $order {
  set writable [expr {!$staged || [lsearch -exact $roots $filename] >= 0}]
  if {[expand_file $filename $writable]} {
    incr changed
    puts "patched [source_name $filename]"
  }
  # Release a shared body after its last parent, even for deep include chains.
  foreach child $includes($filename) {
    if {[incr uses($child) -1] == 0 && [info exists embedded($child)]} {
      unset embedded($child)
    }
  }
}

puts "bundle complete: [llength $order] file(s) scanned, $changed file(s) patched"
