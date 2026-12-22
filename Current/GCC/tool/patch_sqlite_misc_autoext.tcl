#!/usr/bin/tclsh
#
#===============================================================================
# SCRIPT:      patch_sqlite_misc_autoext.tcl
# PURPOSE:     Prepare staged SQLite extensions for per-connection registration
#              through SQLITE_EXTRA_AUTOEXT=sqlite3ExtraAutoExtInit.
# USAGE:       From tsrc, run jimsh0 or tclsh with this script and one or more
#              C filenames. Keep file_utils.tcl beside the script.
# INPUT:       Staged modules and any existing misc_ext_init.c in this directory.
# OUTPUT:      Adapted C files and misc_ext_init.c, with guarded declarations,
#              a sorted dispatcher and comma-terminated SQLITE_AUTOEXT_LIST items.
#              Consumers supply the surrounding JSON array brackets.
#
# ENTRY POINTS:
#   Prefer sqlite3_<name>_init over an existing sqlite3<Name>Init. Derive the
#   core name and SQLITE_ENABLE_* guard from the entry point. Convert the usual
#   db, pzErrMsg, pApi signature, preserve statements after an unused-parameter
#   cast, and wrap the public headers and loadable entry point for non-core use.
#   The _Standalone alias distinguishes a non-core copy from its core symbol.
#
# REPEATED CALLS:
#   Each guarded declaration records its staged source. Reprocessing that input
#   with the same name and guard is safe. Check the current inputs and earlier
#   registrations for conflicts before writing any file. Missing files and
#   unrecognized entry points produce warnings. Each replacement is staged
#   independently, with rollback on Windows Jim.
#===============================================================================

# HELPER ROUTINES: Naming Conversions
# ==============================================================================

source [file join [file dirname [string map {\\ /} [info script]]] file_utils.tcl]

# Converts snake_case to CamelCase (e.g., stmt_vtab -> StmtVtab)
proc snake_to_camel {snake_str} {
    set camel ""
    foreach part [split $snake_str "_"] {
        append camel [string totitle $part]
    }
    return $camel
}

# Converts CamelCase to UPPER_SNAKE_CASE (e.g., StmtVtab -> STMT_VTAB)
proc camel_to_upper_snake {camel_str} {
    return [string toupper [regsub -all {([a-z])([A-Z])} $camel_str {\1_\2}]]
}


# ==============================================================================
# PROCESSING ROUTINES
# ==============================================================================

# Apply text mutations to convert a dynamic init to static.
proc apply_init_patch {content_var match_snake mod_camel} {
    upvar 1 $content_var content
    
    # 1. Remove the DLLEXPORT block while preserving trailing comments
    set pattern [string cat \
        "#ifdef _WIN32\\s+__declspec\\(dllexport\\)\\s+" \
        "#endif\\s+(/\\*.*?\\*/\\s*)?int\\s+sqlite3_${match_snake}_init" \
    ]
    regsub -all -- $pattern $content "\\1int sqlite3_${match_snake}_init" content
    
    # 2. Change the function signature
    set sig_old [string cat \
        "int\\s+sqlite3_${match_snake}_init\\s*\\(\\s*" \
        "sqlite3\\s*\\*\\s*db\\s*,\\s*" \
        "char\\s*\\*\\*\\s*pzErrMsg\\s*,\\s*" \
        "const\\s+sqlite3_api_routines\\s*\\*\\s*pApi\\s*\\)" \
    ]
    set sig_new "int sqlite3${mod_camel}Init(sqlite3 *db)"
    regsub -all -- $sig_old $content $sig_new content
    
    # 3. Remove only the loader setup and cast. Registration code and
    # comments may follow either statement on the same physical line.
    regsub -all -- {SQLITE_EXTENSION_INIT2\s*\(\s*pApi\s*\)[ \t]*;?} $content "" content
    regsub -all -- {\(\s*void\s*\)\s*pzErrMsg\s*;} $content "" content
    
    # 4. Safety Check: Inject a dummy variable if pzErrMsg is still evaluated
    if {[string match "*pzErrMsg*" $content]} {
        set search_pattern "int sqlite3${mod_camel}Init\\(sqlite3 \\*db\\)\\s*\\\{"
        set replace_pattern [string cat \
            "int sqlite3${mod_camel}Init(sqlite3 *db)\{\n" \
            "  char **pzErrMsg = 0; /* dummy for static build */" \
        ]
        regsub -- $search_pattern $content $replace_pattern content
    }

    # 5. Append dynamic loading wrapper stub to EOF
    set stub [string cat \
        "\n\n#ifndef SQLITE_CORE\n" \
        "#ifdef _WIN32\n__declspec(dllexport)\n#endif\n" \
        "int sqlite3_${match_snake}_init(\n" \
        "  sqlite3 *db,\n" \
        "  char **pzErrMsg,\n" \
        "  const sqlite3_api_routines *pApi\n" \
        ")\{\n" \
        "  (void)pzErrMsg;  /* Unused parameter */\n" \
        "  SQLITE_EXTENSION_INIT2(pApi);\n" \
        "  return sqlite3${mod_camel}Init(db);\n" \
        "\}\n" \
        "#endif\n" \
    ]
    append content $stub
}

# Analyze the initialization function and route to patching if necessary.
# Returns a list: {found_boolean modified_boolean module_camel module_upper}
proc resolve_init_function {content_var} {
    upvar 1 $content_var content
    
    # Pathway A: Module has the standard dynamic init function
    if {[regexp {int\s+sqlite3_([a-zA-Z0-9_]+)_init\s*\(} $content _ match_snake]} {
        set mod_camel [snake_to_camel $match_snake]
        set mod_upper [string toupper $match_snake]
        
        # If the static initializer doesn't exist yet, patch the file
        if {![regexp "int\\s+sqlite3${mod_camel}Init\\s*\\(" $content]} {
            apply_init_patch content $match_snake $mod_camel
            return [list 1 1 $mod_camel $mod_upper]
        }
        
        # Found, but natively compliant (no patch needed)
        return [list 1 0 $mod_camel $mod_upper]
        
    # Pathway B: Module is missing dynamic init, but already has a static init
    } elseif {[regexp [string cat \
        {int\s+sqlite3([A-Z][a-zA-Z0-9_]*?)} \
        {Init\s*\(} \
    ] $content _ match_camel]} {
        set mod_camel $match_camel
        set mod_upper [camel_to_upper_snake $match_camel]
        return [list 1 0 $mod_camel $mod_upper]
    }
    
    # Not found
    return [list 0 0 "" ""]
}

# Inject anti-collision macro
# Returns boolean indicating if content was modified.
proc inject_anti_collision_macro {content_var mod_camel} {
    upvar 1 $content_var content
    set macro_str [string cat \
        "/* Prevent symbol collision when included in both core and shell */\n" \
        "#ifndef SQLITE_CORE\n" \
        "# define sqlite3${mod_camel}Init sqlite3${mod_camel}Init_Standalone\n" \
        "#endif\n" \
    ]
    set sig_pattern "(int\\s+sqlite3${mod_camel}Init\\s*\\()"
    
    set macro_pattern [string cat \
        "#\\s*define\\s+sqlite3${mod_camel}Init\\s+" \
        "sqlite3${mod_camel}Init_Standalone" \
    ]
    
    if {![regexp $macro_pattern $content]} {
        if {[regsub -- $sig_pattern $content "${macro_str}\\1" content]} {
            return 1
        }
    }

    return 0
}

# Patch headers for conditional SQLite core compilation
# Returns boolean indicating if content was modified.
proc patch_headers {content_var} {
    upvar 1 $content_var content
    
    set check_pattern [string cat \
        {#ifndef SQLITE_CORE\s+} \
        {#include\s+["<]sqlite3ext\.h[">]} \
    ]
    
    if {![regexp $check_pattern $content]} {
        
        set hdr_search [string cat \
            {[ \t]*#include[ \t]+["<]sqlite3ext\.h[">]} \
            {[ \t\r\n]+SQLITE_EXTENSION_INIT1[ \t]*} \
        ]
        
        set hdr_replace [string cat \
            "#ifndef SQLITE_CORE\n" \
            "  #include \"sqlite3ext.h\"\n" \
            "  SQLITE_EXTENSION_INIT1\n" \
            "#else\n" \
            "  #include \"sqlite3.h\"\n" \
            "#endif\n" \
        ]
        
        if {[regsub -- $hdr_search $content $hdr_replace content]} {
            return 1
        }
    }
    return 0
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
            if {$owner eq ""} { set owner "misc_ext_init.c (unknown source)" }
            error [string cat \
                "Conflicting registrations: $owner (sqlite3${name}Init, SQLITE_ENABLE_$guard) and " \
                "$source (sqlite3${camel}Init, SQLITE_ENABLE_$upper). " \
                "Use distinct entry points and guards. Rebuild from clean sources if the selection changed."]
        }
    }
    set registry($camel) [list $upper $source]
}

# Prepare changes in memory. A later collision must leave the entire group intact.
proc prepare_module {filepath registry_var changes_var} {
    upvar 1 $registry_var registry $changes_var changes
    if {![file exists $filepath]} {
        puts "Warning: File '$filepath' does not exist. Skipping."
        return
    }

    set content [read_module_text $filepath]
    lassign [resolve_init_function content] found init_mod mod_camel mod_upper
    if {!$found} {
        puts "Warning: Could not find initialization function in '$filepath'."
        return
    }
    set source [source_id $filepath]
    register_module registry $mod_camel $mod_upper $source

    set collision_mod [inject_anti_collision_macro content $mod_camel]
    set header_mod    [patch_headers content]
    if {$init_mod || $collision_mod || $header_mod} {
        dict set changes $source [list $filepath $mod_camel $content]
    } else {
        puts "Skipping '$filepath': already completely patched. (Registered as $mod_camel)"
    }
}

# Read the original guard and owner from each declaration. Json2Text alone
# cannot distinguish SQLITE_ENABLE_JSON2_TEXT from SQLITE_ENABLE_JSON2TEXT.
# Retain untagged declarations, but never assume they belong to a new input.
proc load_existing_registry {outfile registry_var} {
    upvar 1 $registry_var registry
    if {![file exists $outfile]} { return }
    set content [read_module_text $outfile]
    set pattern [string cat \
        {(/\* Source: ([^\r\n]+) \*/\s+)?} \
        {#ifdef\s+SQLITE_ENABLE_([A-Z0-9_]+)\s+} \
        {int\s+sqlite3([A-Za-z0-9_]+)Init\s*\(\s*sqlite3\s*\*\s*\)\s*;}]
    foreach {- - source upper camel} [regexp -all -inline $pattern $content] {
        register_module registry $camel $upper $source
    }
}

# SQLite's json_each accepts a trailing comma in a nonempty JSON5 array.
proc emit_autoext_list {fp registered_modules} {
    puts $fp "\n/* Comma-terminated entries for a JSON5 array. */"
    set items {}
    foreach module $registered_modules {
        lassign $module mod_camel mod_upper
        set item SQLITE_AUTOEXT_ITEM_$mod_upper
        lappend items $item

        puts $fp "#ifdef SQLITE_ENABLE_$mod_upper"
        puts $fp [format {# define %s "\"%s\","} $item [string tolower $mod_upper]]
        puts $fp "#else"
        puts $fp "# define $item \"\""
        puts $fp "#endif"
    }

    set continuation " \\\n    "
    puts $fp "\n#define SQLITE_AUTOEXT_LIST$continuation[join $items $continuation]"
}

# Stream the dispatcher to the reserved staging channel.
proc emit_dispatcher {fp registered_modules} {
    puts $fp "/*"
    puts $fp "** Generated by patch_sqlite_misc_autoext.tcl."
    puts $fp "** sqlite3ExtraAutoExtInit is the per-connection extension dispatcher."
    puts $fp "*/\n"

    # Keep each owner with its guarded declaration across patcher invocations.
    foreach module $registered_modules {
        lassign $module mod_camel mod_upper source
        if {$source ne ""} { puts $fp "/* Source: $source */" }
        puts $fp "#ifdef SQLITE_ENABLE_${mod_upper}"
        puts $fp "int sqlite3${mod_camel}Init(sqlite3*);"
        puts $fp "#endif"
    }

    puts $fp "\nint sqlite3ExtraAutoExtInit(sqlite3 *db){"
    puts $fp "  int rc = SQLITE_OK;"

    # Dispatcher block
    foreach module $registered_modules {
        lassign $module mod_camel mod_upper
        puts $fp "#ifdef SQLITE_ENABLE_${mod_upper}"
        puts $fp "  if( rc==SQLITE_OK ) rc = sqlite3${mod_camel}Init(db);"
        puts $fp "#endif"
    }

    puts $fp "  return rc;"
    puts $fp "}"
    emit_autoext_list $fp $registered_modules
}

proc generate_dispatcher {outfile registered_modules} {
    with_staged_file $outfile fp {
        emit_dispatcher $fp $registered_modules
    }
    puts "\nGenerated '$outfile' with dispatcher sqlite3ExtraAutoExtInit."
}


# ==============================================================================
# MAIN PIPELINE ORCHESTRATOR
# ==============================================================================

# 1. Normalize input arguments to prevent NMake list evaluation bugs
set clean_files {}
foreach arg $argv {
    # Keep an existing path intact; NMake may also supply several names in one argument.
    if {[file isfile $arg]} {
        lappend clean_files $arg
        continue
    }
    set cleaned [string map [list \u00a0 " "] $arg]
    set cleaned [string trim $cleaned]
    foreach item [split $cleaned " "] {
        set item [string trim $item]
        if {$item ne ""} {
            lappend clean_files $item
        }
    }
}

set outfile "misc_ext_init.c"
array set module_registry {}

# Validate the complete group before installing any staged replacements.
load_existing_registry $outfile module_registry
set changes {}
foreach extrasrc $clean_files {
    prepare_module $extrasrc module_registry changes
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
