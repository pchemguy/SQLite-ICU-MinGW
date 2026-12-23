#!/usr/bin/tclsh
#
#===============================================================================
# SCRIPT:      patch_sqlite_misc_autoext.tcl
# PURPOSE:     Prepare staged SQLite extensions for per-connection registration
#              through SQLITE_EXTRA_AUTOEXT=sqlite3ExtraAutoExtInit.
# USAGE:       From tsrc, run jimsh0 or tclsh with this script and one or more
#              C filenames. Keep file_utils.tcl beside the script. An existing
#              path is one argument even if it contains spaces. A non-path
#              argument can hold a space-separated list of simple filenames.
#              With --expect-guards GUARD FILE ?GUARD FILE ...?, each literal
#              file must derive its paired guard suffix before any edits.
# INPUT:       Regular staged copies with unique names. Reject final symbolic
#              links. MSVC bootstrap Jim also rejects reparse points along
#              the staged path, including directory junctions.
#              Reserve misc_ext_init.c for the generated dispatcher.
#              Never pass maintained sources.
# OUTPUT:      Adapted modules and a sorted dispatcher. SQLITE_AUTOEXT_LIST
#              supplies quoted, comma-terminated items for a JSON5 array.
#
# ENTRY POINTS:
#   Supply one int sqlite3_<name>_init(sqlite3 *, char **,
#   const sqlite3_api_routines *) definition with named parameters, or one
#   int sqlite3<Name>Init(sqlite3 *) definition. A matching pair is supported.
#   The loader name determines the guard when both definitions exist. For a
#   core-only symbol, insert underscores at lowercase-to-uppercase boundaries.
#   The _Standalone alias distinguishes an unguarded core entry in a shell copy.
#
#   A loader-only source must include sqlite3ext.h, use SQLITE_EXTENSION_INIT1
#   at file scope and call SQLITE_EXTENSION_INIT2 once in the initializer.
#   Reserve the API parameter for that call and optional (void) casts.
#   Use a plain int definition or the usual _WIN32 dllexport block before it.
#   The core build uses SQLite's static macros.
#   A private function keeps the original body intact,
#   including conditional statements, comments and same-line registration calls.
#   The loadable wrapper forwards all three arguments. The core wrapper releases
#   any SQLite-allocated diagnostic and returns the status to the dispatcher.
#   Splice continued lines before scanning comments and macros. Map edits
#   back to the original byte sequence. Macro names must not claim the
#   generated core entry or private helper.
#   Use a dedicated adapter for custom calling conventions, direct API-table
#   access or alternative definitions. This scanner does not evaluate #if.
#
# REPEATED CALLS:
#   Each guarded declaration records the staged path. A retry must match the
#   owner, symbol and guard. Untagged declarations are retained. An "unknown
#   source" conflict requires regenerating the dispatcher from known inputs.
#   Accept a missing dispatcher, an intact generated one or a complete list
#   of legacy untagged declarations. Refuse links and inconsistent dispatchers.
#   Missing, unrecognized, ambiguous or conflicting inputs fail before this
#   invocation writes anything. Each installation is independent, with rollback
#   on Windows Jim. Earlier replacements, hook calls and copies remain in effect.
#===============================================================================

source [file join [file dirname [string map {\\ /} [info script]]] file_utils.tcl]

proc snake_to_camel {snake} {
    set camel ""
    foreach part [split $snake "_"] {
        append camel [string totitle $part]
    }
    return $camel
}

proc camel_to_upper_snake {camel} {
    return [string toupper [regsub -all {([a-z])([A-Z])} $camel {\1_\2}]]
}

# Return the first offset after a comment or quoted literal. Bootstrap Jim
# recurses for each repetition of a compound regexp. Search for delimiters
# iteratively so long comments in stock sources fit the Windows process stack.
proc c_token_end {text opener pos} {
    if {$opener eq "/*"} {
        set close [string first "*/" $text $pos]
        if {$close < 0} { error "unterminated block comment" }
        return [expr {$close + 2}]
    }
    if {$opener eq "//"} {
        while {[set nl [string first "\n" $text $pos]] >= 0} {
            set prev [expr {$nl - 1}]
            if {[string index $text $prev] eq "\r"} { incr prev -1 }
            if {[string index $text $prev] ne "\\"} { return $nl }
            set pos [expr {$nl + 1}]
        }
        return [string length $text]
    }

    # Consume an escape pair together so an escaped quote cannot end a literal.
    while {[regexp -indices -start $pos {\\.|["']} $text span]} {
        lassign $span first last
        set pos [expr {$last + 1}]
        if {[string index $text $first] eq $opener} { return $pos }
    }
    error "unterminated quoted literal"
}

# Preserve offsets. A newline inside a block comment or a spliced token
# does not terminate a preprocessing directive. Only keep real line breaks
# outside those tokens, including the newline that terminates a // comment.
# Keep the one quoted header name used by the include check. The masked copy
# is for matching only. No replacement is applied to the original C body.
proc mask_c {text} {
    set from 0
    set masked ""
    while {[regexp -indices -start $from {/\*|//|["']} $text span]} {
        lassign $span first last
        append masked [string range $text $from $first-1]
        set opener [string range $text $first $last]
        set from [c_token_end $text $opener [expr {$last + 1}]]
        set token [string range $text $first $from-1]
        if {$token eq {"sqlite3ext.h"}} {
            append masked $token
        } else {
            append masked [string repeat " " [string length $token]]
        }
    }
    append masked [string range $text $from end]
    return $masked
}

# Drop preprocessing directives from the search view, including continuations.
# Neither a prototype nor an example in a macro supplies a function body.
proc definition_view {masked} {
    set result ""
    set continued 0
    foreach line [split $masked "\n"] {
        if {$continued || [regexp {^[ \t]*#} $line]} {
            set continued [expr {[string index [string trimright $line "\r"] end] eq "\\"}]
            append result [string repeat " " [string length $line]]
        } else {
            append result $line
        }
        append result "\n"
    }
    return $result
}

# Find the end of a definition using the comment-, literal- and directive-free
# view. A missing closing brace must not count as a usable definition.
proc initializer_body {code opening} {
    set tail [string range $code $opening end]
    set depth 0
    foreach span [regexp -all -inline -indices {[{}]} $tail] {
        set pos [lindex $span 0]
        if {[string index $tail $pos] eq "\{"} { incr depth } else { incr depth -1 }
        if {!$depth} { return [string range $tail 1 $pos-1] }
    }
    error "unterminated initializer body"
}

# Map a logical token boundary to the original file. Only the few boundaries
# used to insert wrappers need this translation. Keep scanning iterative.
proc original_offset {text offset} {
    foreach span [regexp -all -inline -indices {\\\r?\n} $text] {
        lassign $span start end
        if {$start > $offset} { break }
        incr offset [expr {$end - $start + 1}]
    }
    return $offset
}

# Return the initializer stem, guard and any edits required by this source.
# A declaration without a body is never sufficient, even on a retry.
proc inspect_module {text} {
    # C line splicing precedes tokenization, including comment delimiters.
    set masked [mask_c [regsub -all {\\\r?\n} $text ""]]
    set code [definition_view $masked]
    set pattern {(^|[^a-zA-Z0-9_])(int\s+(sqlite3_[a-zA-Z0-9_]+_init|sqlite3[A-Z][a-zA-Z0-9_]*Init)\s*\(([^();{}]*)\)\s*\{)}
    set loader ""
    set core ""
    foreach {match boundary definition symbol params} [regexp -all -inline -indices -- $pattern $code] {
        lassign $definition first brace
        set name [string range $code {*}$symbol]
        set args [string range $code {*}$params]
        set before [string trimright [string range $code 0 $first-1]]
        if {[regexp {(^|[^a-zA-Z0-9_])(static|inline|extern|unsigned|signed|long|short)$} $before]} {
            error "unsupported declaration for $name"
        }
        set body [initializer_body $code $brace]
        if {[regexp {^sqlite3_(.+)_init$} $name _ stem]} {
            if {$loader ne ""} { error "ambiguous loadable initializers" }
            set loader $stem
            set start $first
            set opening $brace
            set signature $args
            set loader_body $body
        } else {
            if {$core ne ""} { error "ambiguous core initializers" }
            if {![regexp {^\s*sqlite3\s*\*\s*[a-zA-Z_][a-zA-Z0-9_]*\s*$} $args]} {
                error "unsupported core signature for $name"
            }
            set core [string range $name 7 end-4]
            set core_start $first
        }
    }
    if {$loader eq "" && $core eq ""} { error "no supported initializer definition" }
    if {$loader ne ""} {
        set camel [snake_to_camel $loader]
        set guard [string toupper $loader]
        if {$camel eq "" || ![regexp {^[A-Z]} $camel]} { error "unsupported initializer stem '$loader'" }
        if {$core ne "" && $core ne $camel} { error "mismatched loader and core initializers" }
        set types [string cat \
            {^\s*sqlite3\s*\*\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*,} \
            {\s*char\s*\*\s*\*\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*,} \
            {\s*const\s+sqlite3_api_routines\s*\*\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*$}]
        if {![regexp $types $signature _ db err api] || [llength [lsort -unique [list $db $err $api]]] != 3} {
            error "unsupported loader signature for sqlite3_${loader}_init"
        }
        if {$core eq ""} {
            check_loader $masked $code $start $loader_body $api
            set text [adapt_loader $text $masked $code $start $opening $camel $db $err $api]
            return [list $camel $guard $text]
        }
    } else {
        set camel $core
        set guard [camel_to_upper_snake $camel]
    }

    # A core-only definition outside a SQLITE_CORE guard can also be compiled
    # by the shell. Keep that copy from exporting the same symbol twice.
    set symbol sqlite3${camel}Init
    set prefix [string range $masked 0 $core_start-1]
    if {![regexp {#\s*ifdef\s+SQLITE_CORE\s*$} $prefix] &&
        ![regexp "#\\s*define\\s+$symbol\\s+${symbol}_Standalone" $prefix]} {
        set alias "\n#ifndef SQLITE_CORE\n# define $symbol ${symbol}_Standalone\n#endif\n"
        set core_start [original_offset $text $core_start]
        set text "[string range $text 0 $core_start-1]$alias[string range $text $core_start end]"
    }
    return [list $camel $guard $text]
}

# Check the actual loader body. A core build has no API table to pass to
# application code. Only SQLite's setup macro and an unused cast are safe.
proc check_loader {masked code first body api} {
    set prefix [string range $masked 0 $first-1]
    if {![regexp {(^|\n)[ \t]*#[ \t]*include[ \t]*("sqlite3ext\.h"|<sqlite3ext\.h>)[ \t]*(\r?\n|$)} $prefix]
        || ![regexp {(^|[^a-zA-Z0-9_])SQLITE_EXTENSION_INIT1([^a-zA-Z0-9_]|$)} [string range $code 0 $first-1]]} {
        error "expected sqlite3ext.h and SQLITE_EXTENSION_INIT1 before the loader"
    }
    set setup [format {(^|[^a-zA-Z0-9_])SQLITE_EXTENSION_INIT2\s*\(\s*%s\s*\)} $api]
    if {[regsub -all -- $setup $body {\1} body] != 1} {
        error "expected one SQLITE_EXTENSION_INIT2($api) in the loader"
    }
    regsub -all -- [format {\(\s*void\s*\)\s*%s\s*;} $api] $body "" body
    if {[regexp [format {(^|[^a-zA-Z0-9_])%s([^a-zA-Z0-9_]|$)} $api] $body]} {
        error "direct use of $api requires a dedicated adapter"
    }
}

# Keep the original signature, export decoration and comments in the loadable
# branch. The two wrappers call the same private implementation. sqlite3ext.h
# supplies the static INIT macros in a core build, including in sqlite3.c.
proc adapt_loader {text masked code first opening camel db err api} {
    set before [string range $masked 0 $first-1]
    set windows {(^|\n)[ \t]*#\s*ifdef\s+_WIN32\s+__declspec\s*\(\s*dllexport\s*\)\s*#\s*endif\s*$}
    if {[regexp -indices -- $windows $before span]} {
        set first [lindex $span 0]
    } elseif {[regexp {__declspec\s*\(\s*dllexport\s*\)\s*(#\s*endif\s*)?$} $before]} {
        error "unsupported loader export decoration"
    }
    set symbol sqlite3${camel}Init
    set impl ${symbol}Body
    if {[regexp [format {(^|[^a-zA-Z0-9_])%s([^a-zA-Z0-9_]|$)} $impl] $code]} {
        error "reserved helper $impl is already in use"
    }
    set macro [format {(^|\n)[ \t]*#[ \t]*define[ \t]+(%s|%s)([^a-zA-Z0-9_]|$)} $symbol $impl]
    if {[regexp $macro $masked - - taken]} {
        error "reserved identifier $taken is already a macro"
    }
    set first [original_offset $text $first]
    set opening [original_offset $text $opening]
    set result [string range $text 0 $first-1]
    append result [format {
static int %s(sqlite3*, char**, const sqlite3_api_routines*);
#ifdef SQLITE_CORE
int %s(sqlite3 *db){
  char *zError = 0;
  int rc = %s(db, &zError, 0);
  sqlite3_free(zError);
  return rc;
}
#else
} $impl $symbol $impl]
    append result [string range $text $first $opening-1]
    append result [format {{
  return %s(%s, %s, %s);
}
#endif
static int %s(sqlite3 *%s, char **%s, const sqlite3_api_routines *%s)
} $impl $db $err $api $impl $db $err $api]
    append result [string range $text $opening end]
    return $result
}

# Read a complete module or dispatcher before staging its replacement.
proc read_module_text {path} {
    set fp [open $path r]
    try {
        return [read $fp]
    } finally {
        close $fp
    }
}

# Identify the staged input independently of its spelling in the command line.
# Keep local names relative to tsrc so a build root does not enter sqlite3.c.
proc source_id {path} {
    set name [path_compare_form [normalize_existing $path]]
    set base "[path_compare_form [file normalize .]]/"
    if {[string first $base $name] == 0} {
        set name [string range $name [string length $base] end]
    }
    # A filename in a C comment must not create a delimiter or a new line.
    return [string map [list % %25 * %2A ? %3F \n %0A \r %0D] $name]
}

# Require a one-to-one mapping between staged sources, symbols and guards.
# Check the small registry in both directions, including earlier hook calls.
proc register_module {registry_var camel upper source} {
    upvar 1 $registry_var registry
    if {$camel eq "ExtraAutoExt"} {
        error "$source: sqlite3ExtraAutoExtInit is reserved for the dispatcher"
    }
    foreach name [array names registry] {
        lassign $registry($name) guard owner
        set same_file [expr {$source ne "" && $source eq $owner}]
        if {$same_file && $name eq $camel && $guard eq $upper} {
            return
        }
        if {$same_file || $name eq $camel || $guard eq $upper} {
            if {$owner eq ""} {
                error "misc_ext_init.c (unknown source): cannot verify ownership of sqlite3${name}Init (SQLITE_ENABLE_$guard) for $source. Regenerate the dispatcher from known sources."
            }
            error [string cat \
                "Conflicting registrations: $owner (sqlite3${name}Init, SQLITE_ENABLE_$guard) and " \
                "$source (sqlite3${camel}Init, SQLITE_ENABLE_$upper). " \
                "Use distinct entry points and guards, or regenerate the dispatcher for the selected sources."]
        }
    }
    set registry($camel) [list $upper $source]
}

# MSVC Jim follows links in stat and normalizes only the path spelling.
# Check each parent once per invocation against DIR's non-reparse entries.
# Unix Jim resolves the final link and full Tcl reports its type directly.
proc check_staged_path {path outfile} {
    if {$::tcl_platform(platform) eq "windows"} {
        set path [string map {\\ /} $path]
    }
    set leaf [file tail $path]
    if {[path_compare_form $leaf] eq $outfile} {
        error "$path: $outfile is reserved for the dispatcher"
    }
    if {![file isfile $path]} { error "$path: expected an existing regular staged file" }
    if {[msvc_bootstrap_jim]} {
        msvc_require_plain_path $path
    } else {
        set parent [file normalize [file dirname $path]]
        set entry [path_compare_form [file join $parent $leaf]]
        if {[file type $path] eq "link" ||
            $entry ne [path_compare_form [normalize_existing $path]]} {
            error "$path: use a regular staged copy instead of a symbolic link"
        }
    }
    if {[file exists $outfile]} {
        file stat $path input
        file stat $outfile output
        if {$input(ino) != 0 && $input(ino) == $output(ino) && $input(dev) == $output(dev)} {
            error "$path: aliases the reserved dispatcher $outfile"
        }
    }
}

# Validate each requested source, including retries. Queue changes only after a
# successful inspection. An old registration cannot satisfy a missing input.
proc prepare_module {filepath registry_var changes_var {expected ""}} {
    upvar 1 $registry_var registry $changes_var changes
    set content [read_module_text $filepath]
    if {[catch {
        lassign [inspect_module $content] camel upper patched
        if {$expected ne "" && $expected ne $upper} {
            error "expected SQLITE_ENABLE_$expected, initializer requires SQLITE_ENABLE_$upper"
        }
        # Accept an edit only if the result has a complete definition and a
        # second inspection finds the same registration with no further edits.
        if {$patched ne $content && [inspect_module $patched] ne [list $camel $upper $patched]} {
            error "generated initializer failed verification"
        }
    } message]} { error "$filepath: $message" }
    set source [source_id $filepath]
    register_module registry $camel $upper $source
    if {$patched ne $content} {
        dict set changes $source [list $filepath $camel $patched]
    } else {
        puts "Registered '$filepath' as $camel (no changes needed)"
    }
}

# Compare the complete generated record, including the calls and list, with
# the declarations we recovered. Never silently discard an unmatched block.
# Also accept legacy input consisting solely of untagged guarded prototypes.
proc load_existing_registry {outfile registry_var} {
    upvar 1 $registry_var registry
    if {![plain_file_exists $outfile]} { return }
    set content [string map [list "\r\n" "\n"] [read_module_text $outfile]]
    set declaration [string cat \
        {#ifdef\s+SQLITE_ENABLE_([A-Z0-9_]+)\s+} \
        {int\s+sqlite3([A-Za-z0-9_]+)Init\s*\(\s*sqlite3\s*\*\s*\)\s*;\s*#endif}]
    set pattern [string cat {(/\* Source: ([^\r\n]+) \*/\s+)?} $declaration]
    set modules {}
    foreach {- - source upper camel} [regexp -all -inline $pattern $content] {
        register_module registry $camel $upper $source
        lappend modules [list $camel $upper $source]
    }
    if {![llength $modules]} {
        error "$outfile: malformed dispatcher (no complete declarations)"
    }
    if {[string trim [regsub -all $declaration $content ""]] eq ""} { return }
    set expected [dispatcher_text $modules]
    set actual [string trimright $content "\n"]
    if {$actual ne $expected} {
        foreach line [split $actual "\n"] wanted [split $expected "\n"] {
            if {$line ne $wanted} {
                error "$outfile: malformed dispatcher near '$line' (expected '$wanted')"
            }
        }
        error "$outfile: malformed dispatcher"
    }
}

# SQLite's json_each accepts a trailing comma in a nonempty JSON5 array.
proc autoext_list_text {registered_modules} {
    set lines {}
    lappend lines "\n/* Comma-terminated entries for a JSON5 array. */"
    set items {}
    foreach module $registered_modules {
        lassign $module mod_camel mod_upper
        set item SQLITE_AUTOEXT_ITEM_$mod_upper
        lappend items $item

        lappend lines "#ifdef SQLITE_ENABLE_$mod_upper"
        lappend lines [format {# define %s "\"%s\","} $item [string tolower $mod_upper]]
        lappend lines "#else"
        lappend lines "# define $item \"\""
        lappend lines "#endif"
    }

    set continuation " \\\n    "
    lappend lines "\n#define SQLITE_AUTOEXT_LIST$continuation[join $items $continuation]"
    return [join $lines "\n"]
}

# Use the same canonical layout for both validation and installation.
proc dispatcher_text {registered_modules} {
    set lines {}
    lappend lines "/*"
    lappend lines "** Generated by patch_sqlite_misc_autoext.tcl."
    lappend lines "** sqlite3ExtraAutoExtInit is the per-connection extension dispatcher."
    lappend lines "*/\n"

    # Keep each owner with its guarded declaration across patcher invocations.
    foreach module $registered_modules {
        lassign $module mod_camel mod_upper source
        if {$source ne ""} { lappend lines "/* Source: $source */" }
        lappend lines "#ifdef SQLITE_ENABLE_${mod_upper}"
        lappend lines "int sqlite3${mod_camel}Init(sqlite3*);"
        lappend lines "#endif"
    }

    lappend lines "\nint sqlite3ExtraAutoExtInit(sqlite3 *db){"
    lappend lines "  int rc = SQLITE_OK;"

    # Dispatcher block
    foreach module $registered_modules {
        lassign $module mod_camel mod_upper
        lappend lines "#ifdef SQLITE_ENABLE_${mod_upper}"
        lappend lines "  if( rc==SQLITE_OK ) rc = sqlite3${mod_camel}Init(db);"
        lappend lines "#endif"
    }

    lappend lines "  return rc;"
    lappend lines "}"
    lappend lines [autoext_list_text $registered_modules]
    return [join $lines "\n"]
}

proc generate_dispatcher {outfile registered_modules} {
    with_staged_file $outfile fp {
        puts $fp [dispatcher_text $registered_modules]
    }
    puts "\nGenerated '$outfile' with dispatcher sqlite3ExtraAutoExtInit."
}


# ==============================================================================
# MAIN PIPELINE ORCHESTRATOR
# ==============================================================================

# Only filename-only mode accepts packed lists. Drivers use literal pairs.
proc unpack_files {arguments} {
    set files {}
    foreach arg $arguments {
        # Preserve existing filenames containing spaces.
        if {[file isfile $arg]} {
            lappend files $arg
            continue
        }
        set cleaned [string map [list \u00a0 " "] $arg]
        set cleaned [string trim $cleaned]
        foreach item [split $cleaned " "] {
            set item [string trim $item]
            if {$item ne ""} {
                lappend files $item
            }
        }
    }
    return $files
}

set expected_guards {}
if {[lindex $argv 0] eq "--expect-guards"} {
    if {[llength $argv] < 3 || [llength $argv] % 2 == 0} {
        error "expected --expect-guards GUARD FILE ?GUARD FILE ...?"
    }
    set clean_files {}
    foreach {guard path} [lrange $argv 1 end] {
        if {![regexp {^[A-Z0-9_]+$} $guard]} { error "invalid guard: $guard" }
        lappend clean_files $path
        lappend expected_guards $guard
    }
} else {
    set clean_files [unpack_files $argv]
}
set outfile "misc_ext_init.c"
if {![llength $clean_files]} { error "Usage: patch_sqlite_misc_autoext.tcl FILE.c ?FILE.c ...?" }
foreach path $clean_files { check_staged_path $path $outfile }
array set module_registry {}

# Validate the complete group before installing any staged replacements.
load_existing_registry $outfile module_registry
set changes {}
foreach extrasrc $clean_files expected $expected_guards {
    prepare_module $extrasrc module_registry changes $expected
}

dict for {source change} $changes {
    lassign $change filepath mod_camel content
    with_staged_file $filepath fp {
        puts -nonewline $fp $content
    }
    puts "Patched '$filepath' (Registered as $mod_camel)"
}

# Sort by initializer name, independently of source and hook order.
set final_modules {}
foreach mod_camel [lsort [array names module_registry]] {
    lappend final_modules [list $mod_camel {*}$module_registry($mod_camel)]
}
if {[llength $final_modules] > 0} {
    generate_dispatcher $outfile $final_modules
}
