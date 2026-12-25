# Publish the MSVC package only after every requested artifact has been staged.
# Usage: jimsh0 collect_artifacts.tcl OUT ICU_BIN|- ZLIB_DIR|- ?NMAKE_ARGS...?
source [file join [file dirname [string map {\\ /} [info script]]] file_utils.tcl]

proc icu_files {dir} {
    if {[msvc_bootstrap_jim]} {
        # The listing itself provides a match even in an empty output directory.
        set here [pwd]
        try {
            cd $dir
            set names [msvc_directory .]
        } finally {
            cd $here
        }
    } elseif {$::tcl_platform(engine) eq "Jim"} {
        set names [readdir $dir]
    } else {
        set names [glob -nocomplain -directory $dir -tails *]
    }
    set result {}
    foreach name $names {
        if {[string match -nocase icu*.dll $name]} { lappend result $name }
    }
    return $result
}

proc artifacts {out icu zlib args} {
    # sqlite3.def always builds the archive and headers first. The driver
    # regenerates the import library even for an explicit partial target.
    set build [file join $out build]
    set files {}
    foreach name {lib/static/libsqlite3.lib lib/import/sqlite3.def lib/import/sqlite3.lib
                  include/sqlite3.h include/sqlite3ext.h include/sqlite3session.h} {
        dict set files $name [file join $build [file tail $name]]
    }
    set targets {}
    foreach arg $args {
        if {![regexp {^[-/]|=} $arg]} { lappend targets [string tolower $arg] }
    }
    set full [expr {![llength $targets] || "core" in $targets || "all" in $targets}]
    if {$full || "dll" in $targets || "sqlite3.dll" in $targets} {
        dict set files bin/sqlite3.dll [file join $build sqlite3.dll]
    }
    if {$full || "shell" in $targets || "sqlite3.exe" in $targets} {
        dict set files bin/sqlite3.exe [file join $build sqlite3.exe]
    }
    if {$icu ne "-"} {
        set dlls [icu_files $icu]
        set version ""
        foreach name $dlls {
            if {[regexp -nocase {^icuuc([0-9]+)\.dll$} $name match number]} {
                if {$version ne ""} { error "multiple ICU runtime versions in $icu" }
                set version $number
            }
            dict set files bin/$name [file join $icu $name]
        }
        if {$version eq ""} { error "missing ICU common DLL in $icu" }
        foreach prefix {icudt icuin} {
            set required "$prefix$version.dll"
            if {[lsearch -exact -nocase $dlls $required] < 0} {
                error "missing ICU runtime: [file join $icu $required]"
            }
        }
    }
    # NMAKE's static zlib rebuild for the shell can remove zlib1.dll.
    if {$zlib ne "-" && [plain_file_exists [file join $zlib zlib1.dll]]} {
        dict set files bin/zlib1.dll [file join $zlib zlib1.dll]
    }
    return $files
}

proc stage_binary {src dest} {
    if {![plain_file_exists $src] || [file size $src] == 0} {
        error "missing or empty artifact: $src"
    }
    set output [open_sibling $dest new temp]
    try {
        try {
            fconfigure $output -translation binary
            set input [open $src rb]
            try {
                while {1} {
                    set data [read $input 65536]
                    if {![string length $data]} { break }
                    puts -nonewline $output $data
                }
            } finally {
                close $input
            }
            flush $output
        } finally {
            close $output
        }
        if {[file size $temp] != [file size $src]} { error "short copy" }
    } on error {message options} {
        catch {file delete $temp}
        error "cannot stage $src at $dest: $message"
    }
    return $temp
}

proc collect {out icu zlib args} {
    foreach dir {bin include lib/import lib/static} {
        set path [file join $out $dir]
        if {![plain_entry_exists $path 1]} { error "missing output directory: $path" }
    }
    set files [artifacts $out $icu $zlib {*}$args]
    # Retire only managed outputs omitted by this build. Never publish a
    # leftover CLI or DLL from an earlier invocation of NMAKE.
    set managed {bin/sqlite3.dll bin/sqlite3.exe bin/zlib1.dll}
    foreach name [icu_files [file join $out bin]] { lappend managed bin/$name }
    foreach name $managed {
        if {![dict exists $files $name]} { dict set files $name "" }
    }

    set staged {}
    set saved {}
    set installed {}
    try {
        dict for {name src} $files {
            set dest [file join $out $name]
            plain_file_exists $dest
            if {$src ne ""} { dict set staged $dest [stage_binary $src $dest] }
        }
        dict for {name src} $files {
            set dest [file join $out $name]
            if {[file exists $dest]} {
                close [open_sibling $dest old backup]
                if {[catch {file rename -force $dest $backup} reason]} {
                    catch {file delete $backup}
                    error "cannot replace $dest: $reason"
                }
                dict set saved $dest $backup
            }
            if {$src ne ""} {
                file rename [dict get $staged $dest] $dest
                lappend installed $dest
            }
        }
    } on error {message options} {
        foreach path $installed {
            if {[catch {file delete $path} reason]} { append message "\n$path: $reason" }
        }
        dict for {dest backup} $saved {
            if {[catch {file rename $backup $dest} reason]} {
                append message "\noriginal retained at $backup: $reason"
            }
        }
        error $message
    } finally {
        dict for {dest temp} $staged { catch {file delete $temp} }
    }
    dict for {dest backup} $saved { file delete $backup }
}

if {[catch {
    set paths {}
    foreach path [lrange $argv 0 2] { lappend paths [string map {\\ /} $path] }
    collect {*}$paths {*}[lrange $argv 3 end]
} message]} {
    puts stderr "Artifact collection failed: $message"
    exit 1
}
