#!/usr/bin/tclsh
#
# copy_here.tcl -- Stage files for SQLite or copy files and directories here.
#
# The MSVC build uses --files-to with an existing destination directory and
# literal source filenames. Pass --owner with the hook or stock group name
# to reserve all destination basenames before replacing any source. Without
# --owner, this mode also supports replacing unrelated ordinary files.
# Copy in binary mode, flush, close and verify the size of each staged file
# before installation. Stop on the first failure. Earlier successful copies
# remain in place.
#
# --header-tree-to reserves a public header and its companion directory as
# one input. Stage both before installing either. A failed header install
# restores the prior directory, leaving the claim in place for a retry.
#
# Without a destination option, copy into the current directory. Arguments may be:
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
# there. MSVC Jim uses CMD directory listings for globbing, directory copies
# and recursive cleanup. Check existing destination trees for reparse points
# before swapping. Report retained backups and skip them on the next run.
# Full Tcl handles its own recursive copies.
#
# Usage:
#   jimsh0 copy_here.tcl --files-to DIR ?--owner NAME? FILE ?FILE ...?
#   jimsh0 copy_here.tcl --header-tree-to DIR --owner NAME HEADER TREE
#   tclsh copy_here.tcl PATH_OR_GLOB ?PATH_OR_GLOB ...?
#
# Examples:
#   tclsh copy_here.tcl file1.c include
#   tclsh copy_here.tcl "*.c" "*.h"
#   tclsh copy_here.tcl "B:\src\include\*"
#   tclsh copy_here.tcl "B:/src/include/*"

source [file join [file dirname [string map {\\ /} [info script]]] file_utils.tcl]

proc usage {{channel stdout}} {
    puts $channel "Usage: jimsh0 copy_here.tcl --files-to DIR ?--owner NAME? FILE ?FILE ...?"
    puts $channel "Usage: jimsh0 copy_here.tcl --header-tree-to DIR --owner NAME HEADER TREE"
    puts $channel "Usage: tclsh copy_here.tcl PATH_OR_GLOB ?PATH_OR_GLOB ...?"
    puts $channel ""
    puts $channel "Use --files-to for literal files and an existing destination directory."
    puts $channel "Otherwise copy files, directories or glob matches into the current directory."
}

proc expandArgument {argument} {
    set argument [string map {\\ /} $argument]

    if {[file exists $argument]} {
        return [list $argument]
    }

    # Jim calls readdir during globbing, before copyOne can check a match.
    set ::expandingGlob 1
    try {
        return [glob -nocomplain -- $argument]
    } finally {
        unset ::expandingGlob
    }
}

# Jim's file copy can lose a buffered write error on close. Use the shared
# writer and check the byte count after the output channel has closed.
proc copyFile {source target} {
    set size [file size $source]
    with_staged_file $target output {
        fconfigure $output -translation binary
        set input [open $source rb]
        try {
            while {1} {
                set chunk [read $input 65536]
                if {[string length $chunk] == 0} { break }
                puts -nonewline $output $chunk
            }
        } finally {
            close $input
        }
    } {} $size
}

# Full Tcl supports directory copies. Jim needs an explicit walk.
proc copyTree {source target} {
    if {[file type $source] eq "file"} {
        copyFile $source $target
    } elseif {$::tcl_platform(engine) ne "Jim"} {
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

# MSVC Jim refuses to traverse reparse entries during recursive cleanup.
# Check the old tree with the same reader before making a replacement live.
proc checkOldTree {root} {
    if {![msvc_bootstrap_jim]} { return }
    msvc_require_plain_path $root
    set pending [list $root]
    while {[llength $pending]} {
        set dir [lindex $pending end]
        set pending [lrange $pending 0 end-1]
        if {![file isdirectory $dir]} { continue }
        foreach name [readdir $dir] {
            set child [file join $dir $name]
            if {[file isdirectory $child]} { lappend pending $child }
        }
    }
}

# Keep the old entry for rollback until the entire install succeeds.
proc swapEntry {new destination old} {
    if {[file exists $destination] || ![catch {file lstat $destination stat}]} {
        file rename $destination $old
        finish_install $new $destination $old
    } else {
        file rename $new $destination
    }
}

proc copyOne {matchedPath destinationDir {filesOnly 0} {header ""}} {
    global seen
    msvc_require_plain_path $matchedPath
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
    if {$filesOnly} {
        copyFile $source $destination
        return
    }

    if {[file exists $destination]} { checkOldTree $destination }
    set lock [open_sibling $destination tmp marker .dir]
    try {
        close $lock
        set stage "$marker.dir"
        if {[file exists $stage] || ![catch {file lstat $stage stat}]} {
            error "staging directory already exists: $stage"
        }
        file mkdir $stage
        set new [file join $stage new]
        set old [file join $stage old]
        set newHeader [file join $stage new-header]
        set oldHeader [file join $stage old-header]
        try {
            copyTree $source $new
            if {$header ne ""} {
                set public [file join $destinationDir [file tail $header]]
                copyFile $header $newHeader
            }
            swapEntry $new $destination $old
            if {$header ne "" && [catch {swapEntry $newHeader $public $oldHeader} message]} {
                if {[catch {
                    file rename $destination $new
                    if {[file exists $old]} { file rename $old $destination }
                } restoreError]} {
                    error "$message (tree rollback failed: $restoreError, inspect $stage)"
                }
                error $message
            }
            foreach backup [list $oldHeader $old] {
                if {[catch {file delete -force $backup} message]} {
                    error "installed $destination but could not finish backup cleanup at $backup: $message"
                }
            }
        } finally {
            catch {file delete -force $new}
            catch {file delete $newHeader}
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

array set seen {}
if {[lindex $argv 0] eq "--files-to"} {
    if {[llength $argv] < 3} {
        usage stderr
        exit 2
    }
    set dest [string map {\\ /} [lindex $argv 1]]
    if {![file isdirectory $dest]} { error "expected an existing directory: $dest" }
    msvc_require_plain_path $dest
    set destinationDir [file normalize $dest]
    set inputs [lrange $argv 2 end]
    if {[lindex $inputs 0] eq "--owner"} {
        if {[llength $inputs] < 3} { usage stderr; exit 2 }
        set owner [lindex $inputs 1]
        set inputs [lrange $inputs 2 end]
        set paths {}
        foreach arg $inputs {
            set path [string map {\\ /} $arg]
            if {![file isfile $path]} { error "expected a regular file: $path" }
            msvc_require_plain_path $path
            lappend paths $path
        }
        claim_staged_sources $destinationDir $owner $paths
    }
    foreach arg $inputs {
        set path [string map {\\ /} $arg]
        if {![file isfile $path]} { error "expected a regular file: $path" }
        if {[catch {copyOne $path $destinationDir 1} message]} {
            error "Cannot copy \"$path\": $message"
        }
    }
    exit 0
}

# Jim's Tcl implementations of glob and file delete -force both call readdir.
# Replace it only for directory operations, after the literal-file fast path.
# Never follow a reparse point while copying or removing a directory tree.
if {[msvc_bootstrap_jim]} {
    proc readdir {dir} {
        if {[info exists ::expandingGlob]} { msvc_require_plain_path $dir }
        set names [msvc_directory $dir]
        if {[llength $names] && [lsort $names] ne [lsort [msvc_directory $dir plain]]} {
            error "cannot traverse a directory containing a reparse point: $dir"
        }
        return $names
    }
}

if {[lindex $argv 0] eq "--header-tree-to"} {
    if {[llength $argv] != 6 || [lindex $argv 2] ne "--owner"} { usage stderr; exit 2 }
    lassign $argv mode dest option owner header tree
    foreach name {dest header tree} {
        set $name [string map {\\ /} [set $name]]
    }
    if {$dest eq "."} { set dest [pwd] }
    if {![plain_entry_exists $dest 1]} { error "missing destination: $dest" }
    if {![plain_entry_exists $header]} { error "missing public header: $header" }
    if {![plain_entry_exists $tree 1]} { error "missing include directory: $tree" }
    set destinationDir [file normalize $dest]
    set header [file normalize $header]
    set tree [file normalize $tree]
    if {[path_compare_form [file tail $header]] eq [path_compare_form [file tail $tree]]} {
        error "header and tree require distinct basenames"
    }
    if {[path_is_within $tree $destinationDir] || [path_is_within $destinationDir $tree] ||
        [path_is_within $destinationDir $header]} {
        error "source and destination overlap"
    }
    claim_staged_sources $destinationDir $owner [list $header] $tree
    copyOne $tree $destinationDir 0 $header
    exit 0
}

set destinationDir [file normalize .]
msvc_require_plain_path $destinationDir
set failed 0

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
