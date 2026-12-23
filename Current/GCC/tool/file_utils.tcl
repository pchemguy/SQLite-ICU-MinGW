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
# dangling links on platforms where file exists cannot see them.
proc open_sibling {filename suffix pathVar} {
  upvar 1 $pathVar path
  set failures 0
  for {set n 0} {1} {incr n} {
    set path "${filename}.$n.$suffix"
    if {[file exists $path]} { continue }
    if {![catch {open $path {WRONLY CREAT EXCL}} channel]} { return $channel }
    if {![catch {file lstat $path stat}]} { continue }
    # Some Jim builds report the same generic error code for an occupied
    # dangling link and a permission failure. Try another name, with a bound.
    if {[incr failures] >= 16} { error $channel }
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
