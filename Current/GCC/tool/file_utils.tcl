#===============================================================================
# SCRIPT:      file_utils.tcl
# PURPOSE:     Share path checks and staged writes across SQLite build tools.
# USAGE:       Source beside the calling script with bootstrap Jim or Tcl 8.6.
#              source [file join [file dirname [string map {\\ /} [info script]]] file_utils.tcl]
# INPUT:       Existing paths for normalization. A destination may be new.
# OUTPUT:      with_staged_file writes through a caller-named channel and
#              installs the file only after the writer, flush, close and any
#              requested byte-count check succeed.
#
# Keep the MSVC and GCC copies identical. No command-line entry point or pid
# is required. On Windows Jim, a failed replacement restores the previous file
# or reports the backup path if restoration fails. Each file is independent.
# MSVC's bootstrap Jim uses CMD to check existing path components, including
# the staging root. Cache listings only while inspecting pre-existing inputs.
# Validate registry files before reading them. On MSVC, reserve the selected
# extension basenames in tsrc so a hook cannot replace an upstream source.
# Concurrent writers and recovery from process termination are out of scope.
#===============================================================================

# Return a path in the comparison form appropriate for the host platform.
proc path_compare_form {path} {
  if {$::tcl_platform(platform) eq "windows"} {
    set path [string tolower [string map {\\ /} $path]]
  }
  return [string trimright $path /]
}

# Jim resolves an existing final link on Unix. Full Tcl resolves links in
# parent components, so place the link in that position before normalizing.
proc normalize_existing {path} {
  if {$::tcl_platform(engine) eq "Tcl" && [file type $path] eq "link"} {
    return [file dirname [file normalize "$path/__leaf__"]]
  }
  return [file normalize $path]
}

# Return true if PATH is BASE itself or is below BASE.
proc path_is_within {base path} {
  set base [path_compare_form $base]
  set path [path_compare_form $path]
  if {$path eq $base} {
    return 1
  }
  set prefix "${base}/"
  return [string equal -length [string length $prefix] $prefix $path]
}

# Reserve a new sibling by opening it exclusively. This also protects
# dangling links on platforms where file exists cannot see them. A caller
# reserving a tree can also exclude a retained companion directory.
proc open_sibling {filename suffix pathVar {companion ""}} {
  upvar 1 $pathVar path
  set failures 0
  for {set n 0} {1} {incr n} {
    set path "${filename}.$n.$suffix"
    if {[file exists $path]} { continue }
    if {$companion ne "" && ([file exists "$path$companion"] ||
        ![catch {file lstat "$path$companion" stat}])} { continue }
    if {![catch {open $path {WRONLY CREAT EXCL}} channel]} { return $channel }
    if {![catch {file lstat $path stat}]} { continue }
    # Some Jim builds report the same generic error code for an occupied
    # dangling link and a permission failure. Try another name, with a bound.
    if {[incr failures] >= 16} { error $channel }
  }
}

# SQLite's MSVC bootstrap uses _fullpath and _stat64, which cannot identify
# a final symlink. Its readdir also narrows _findfirst handles to long on x64.
# MinGW Jim and full Tcl have different filesystem and exec implementations.
proc msvc_bootstrap_jim {} {
  return [expr {$::tcl_platform(engine) eq "Jim" && $::tcl_platform(os) eq "windows" &&
                [info exists ::tcl_platform(bootstrap)] && $::tcl_platform(bootstrap)}]
}

# Return direct children, including hidden entries. The plain and lookup
# modes exclude reparse points. Only a membership lookup may ignore unrelated
# rows. A tree walk needs a complete listing or it must stop.
# Change directory in Tcl so input names never enter CMD.
# MSVC Jim passes exec to system() and does not capture stdout. The space in
# the reserved output name forces Jim to quote it. Reject CMD expansions.
proc msvc_directory {directory {mode all}} {
  global msvc_rejected_rows
  set here [pwd]
  set fd [open_sibling [file join $here {.jim dir}] tmp listing]
  try {
    close $fd
    cd $directory
    set output $listing
    set parent [path_compare_form [pwd]]
    set local [expr {$parent eq [path_compare_form $here]}]
    if {$local} { set output [file tail $listing] }
    if {[string first % $output] >= 0 || [string first ! $output] >= 0} {
      error "cannot redirect a CMD directory listing in $here"
    }
    set filter [expr {$mode eq "all" ? "/a" : "/a:-l"}]
    # Clear inherited DIR options in the child CMD only. Jim joins these
    # arguments into "set DIRCMD=& dir /b ..." for system().
    if {[catch {exec set {DIRCMD=&} dir /b $filter > $output} message]} {
      error "cannot enumerate $directory: $message"
    }
    set names {}
    set prefix "$parent/"
    set length [string length $prefix]
    set fd [open $listing r]
    try {
      while {[gets $fd row] >= 0} {
        set name [string map {\\ /} [string trimright $row "\r"]]
        # Strip only this directory's prefix. A matching basename in a
        # different directory cannot establish that a component is safe.
        if {[string equal -nocase -length $length $prefix $name]} {
          set name [string range $name $length end]
        } elseif {[string range $name 0 1] eq "./"} {
          set name [string range $name 2 end]
        }
        if {$name in {{} . ..}} { continue }
        if {[string first / $name] >= 0 || [string first : $name] >= 0} {
          if {$mode eq "lookup"} {
            # Keep only the row for a matching leaf if verification fails.
            set key [path_compare_form [file join $parent [file tail $name]]]
            set msvc_rejected_rows($key) $row
            continue
          }
          error "unexpected directory entry for $directory: [list $row]"
        }
        if {$local && [string equal -nocase $name $output]} { continue }
        lappend names $name
      }
    } finally {
      close $fd
    }
    return $names
  } finally {
    cd $here
    file delete $listing
  }
}

# _fullpath only expands the spelling. Check a path from the common directory
# down, before entering a child that could be a junction. Include the current
# directory itself for staged paths. A drive mapping above it is immaterial.
# Pass existing names only. For a new output, check its existing parent.
proc msvc_require_plain_path {path} {
  if {![msvc_bootstrap_jim]} { return }
  global msvc_plain_names msvc_rejected_rows
  set here [file normalize .]
  set node [file normalize [string map {\\ /} $path]]
  set components {}
  while {1} {
    set parent [file dirname $node]
    if {$node eq $parent || [regexp {^([A-Za-z]:/?|//[^/]+/[^/]+/?)$} $node]} { break }
    lappend components $node
    if {[path_is_within $node $here]} { break }
    set node $parent
  }
  foreach node [lreverse $components] {
    set parent [file dirname $node]
    set key [path_compare_form $parent]
    if {![info exists msvc_plain_names($key)]} {
      set msvc_plain_names($key) [msvc_directory $parent lookup]
    }
    if {[lsearch -exact -nocase $msvc_plain_names($key) [file tail $node]] < 0} {
      set detail ""
      set entry [path_compare_form $node]
      if {[info exists msvc_rejected_rows($entry)]} {
        set detail " (rejected row [list $msvc_rejected_rows($entry)] in $parent)"
      }
      error "$node: cannot verify a regular entry (symbolic link or other reparse point)$detail"
    }
  }
}

# Check a regular file or a directory. Return false only for a missing name.
# Jim's stat can follow the final symlink and cannot distinguish a dangling
# link from absence.
proc plain_entry_exists {path {directory 0}} {
  set parent [file dirname $path]
  set leaf [file tail $path]
  if {![file exists $path]} {
    if {[msvc_bootstrap_jim]} {
      # Reserve the listing in the output directory. Even an empty tsrc
      # then has a match for DIR /B /A. The reader excludes its own file.
      set here [pwd]
      try {
        cd $parent
        set names [msvc_directory .]
      } finally {
        cd $here
      }
      if {[lsearch -exact -nocase $names $leaf] < 0} { return 0 }
    } elseif {$::tcl_platform(engine) eq "Jim"} {
      if {[lsearch -exact [readdir $parent] $leaf] < 0} { return 0 }
    } elseif {[catch {file lstat $path st}]} {
      return 0
    }
    error "$path: dangling symbolic link or inaccessible entry"
  }
  if {[msvc_bootstrap_jim]} {
    msvc_require_plain_path $path
  } else {
    set entry [path_compare_form [file join [file normalize $parent] $leaf]]
    if {[file type $path] eq "link" ||
        $entry ne [path_compare_form [normalize_existing $path]]} {
      if {$directory} { error "$path: symbolic link instead of a directory" }
      error "$path: symbolic link instead of a regular file"
    }
  }
  if {$directory} {
    if {![file isdirectory $path]} { error "$path: expected a directory" }
  } elseif {![file isfile $path]} {
    error "$path: expected a regular file"
  }
  return 1
}

proc plain_file_exists {path} {
  return [plain_entry_exists $path]
}

# A fresh .target_source tree contains SQLite-owned files only. Claim the
# entire group before copying. A retry must name the same hook and source.
# A header and companion tree share a single claim, distinct from a loose
# file even for the same caller. Store a Tcl dictionary, never a script.
proc claim_staged_sources {dir owner inputs {tree ""}} {
  set record [file join $dir .extension-owners]
  set owners {}
  if {[plain_file_exists $record]} {
    set fp [open $record r]
    try { set owners [read $fp] } finally { close $fp }
    dict size $owners
  }
  if {$tree ne ""} {
    set pair [list [path_compare_form $owner] header-tree]
    lappend inputs $tree
    foreach path $inputs { lappend pair [path_compare_form [file normalize $path]] }
  }
  set changed 0
  foreach source $inputs {
    set name [file tail $source]
    set key [path_compare_form $name]
    if {$tree ne ""} {
      set identity $pair
    } else {
      set identity [list [path_compare_form $owner] [path_compare_form [file normalize $source]]]
    }
    set dest [file join $dir $name]
    if {$key in {misc_ext_init.c .extension-owners}} { error "$name: reserved staged name" }
    if {[dict exists $owners $key]} {
      if {[dict get $owners $key] ne $identity} { error "$name: conflicting staged source owner" }
    } else {
      if {[file exists $dest]} { error "$name: staged name already owned by SQLite" }
      dict set owners $key $identity
      set changed 1
    }
    # The tree swap must distinguish a missing name from a dangling link.
    if {$tree ne "" || [file exists $dest]} {
      plain_entry_exists $dest [expr {$source eq $tree}]
    }
  }
  if {$changed} {
    with_staged_file $record fp { puts -nonewline $fp $owners }
  }
}

# Jim's forced rename on Windows removes the destination before renaming.
# Retain the original in the same directory until the new name is installed.
proc install_file {tmpPath filename} {
  if {![file exists $filename]} {
    file rename $tmpPath $filename
    return
  }
  if {[file isdirectory $filename]} {
    error "expected a file destination: $filename"
  }
  if {$::tcl_platform(platform) ne "windows" || $::tcl_platform(engine) ne "Jim"} {
    file rename -force $tmpPath $filename
    return
  }
  set reserved [open_sibling $filename tmp.orig backup]
  try {
    close $reserved
    # This process owns the empty destination. Keep the original there until
    # the staged file is successfully installed.
    file rename -force $filename $backup
  } on error {message options} {
    catch {file delete $backup}
    return {*}$options $message
  }
  finish_install $tmpPath $filename $backup
  file delete $backup
}

# The old destination has already moved to BACKUP. Restore it if the new
# file or directory cannot take its place. The caller cleans up on success.
proc finish_install {tmpPath filename backup} {
  if {[catch {file rename $tmpPath $filename} message]} {
    if {[catch {file rename $backup $filename} restoreError]} {
      error "$message (original retained at $backup; restore failed: $restoreError)"
    }
    error $message
  }
}

# Run the caller's writer with a fresh channel, then flush and close it
# before installation. For binary copies, check the staged file against the
# source size in bytes. The optional trace callback runs after validation.
proc with_staged_file {filename channelVar writer {beforeInstall {}} {expectedSize {}}} {
  upvar 1 $channelVar channel
  set channel [open_sibling $filename tmp tmpPath]
  try {
    try {
      uplevel 1 $writer
      flush $channel
    } finally {
      close $channel
    }
    if {$expectedSize ne ""} {
      set actual [file size $tmpPath]
      if {$actual != $expectedSize} {
        error "$filename: size mismatch (expected $expectedSize bytes, got $actual)"
      }
    }
    if {$beforeInstall ne ""} { uplevel 1 $beforeInstall }
    install_file $tmpPath $filename
  } on error {message options} {
    catch {file delete $tmpPath}
    return {*}$options $message
  }
}
