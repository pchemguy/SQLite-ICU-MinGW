#!/usr/bin/tclsh
#
#===============================================================================
# SCRIPT:      patch_sqlite_vec1.tcl
# PURPOSE:     Stage SQLite's ext/vec1/vec1.c for separate static compilation.
# USAGE:       tclsh patch_sqlite_vec1.tcl <upstream-vec1.c> <tsrc/vec1.c>
# INPUT:       The original Vec1 source, before the generic autoextension patch.
# OUTPUT:      A fresh C file for patch_sqlite_misc_autoext.tcl and the compiler.
#
# OVERVIEW:
#   1. Check the upstream entry points before replacing the final block. Refuse
#      source drift instead of silently dropping new code or adapting twice.
#   2. Retain the scalar dispatcher and AVX2 bridge. Require FMA on the AVX2
#      path since both toolchains generate fused operations.
#   3. Add sqlite3Vec1Init after the initExtension macro redirection. Only
#      the baseline object defines this entry point. Compile with VEC1_STATIC
#      and SQLITE_CORE. Never append this file to the SQLite amalgamation.
#
# Used with SQLite's Jim or Tcl. Keep both harness copies identical.
#===============================================================================

# Replace one known fragment or fail before publishing a partial source.
proc replace_once {source before after} {
    set pos [string first $before $source]
    if {$pos < 0 || $pos != [string last $before $source]} {
        error "Review upstream Vec1 dispatch code: expected one '$before'"
    }
    return [string map [list $before $after] $source]
}

# Compare the entire suffix, tolerating indentation and line-ending changes.
proc adapt_vec1 {source} {
    set guard {#if !defined(VEC1SIMD) || VEC1SIMD==SCALAR}
    set pos [string first $guard $source]
    set expected {
#if !defined(VEC1SIMD) || VEC1SIMD==SCALAR
#ifndef VEC1_STATIC
SQLITE_EXTENSION_INIT1
#endif
#ifdef _WIN32
__declspec(dllexport)
#endif
int sqlite3_extension_init(
  sqlite3 *db,
  char **pzErrMsg,
  const sqlite3_api_routines *pApi
){
#ifdef SQLITE_EXTENSION_INIT2
  SQLITE_EXTENSION_INIT2(pApi);
#endif
  return initExtension(db, pzErrMsg, pApi);
}
#ifdef VEC1_STATIC
int sqlite3_vec1_extra_init(const char *z){
  UNUSED_PARAMETER(z);
  sqlite3_auto_extension((void(*)(void))initExtension);
  return SQLITE_OK;
}
#endif
#endif /* !defined(VEC1SIMD) || VEC1SIMD==SCALAR */
}
    set tail [string range $source $pos end]
    if {$pos < 0 || [regsub -all {\s+} $tail {}] ne [regsub -all {\s+} $expected {}]
        || [string first {#  define initExtension initMultiExtension} $source] < 0} {
        error "Unsupported Vec1 initializer layout. Review ext/vec1/vec1.c before staging."
    }
    set prefix [string range $source 0 [expr {$pos - 1}]]
    set prefix [replace_once $prefix {int ecx = regs[2];} {int ecx = regs[2];
  if (!(ecx & (1 << 12))) return 0;  /* FMA */}]
    set prefix [replace_once $prefix {return __builtin_cpu_supports("avx2");} \
        {return __builtin_cpu_supports("avx2") && __builtin_cpu_supports("fma");}]
    append prefix {
#if !defined(VEC1SIMD) || VEC1SIMD==SCALAR
#ifdef __AVX2__
# error "Compile the SQLite and Vec1 baseline without AVX2"
#endif
int sqlite3Vec1Init(sqlite3 *db){
  return initExtension(db, 0, 0);
}
#elif !defined(__AVX2__)
# error "Vec1 AVX2 object requires AVX2 code generation"
#endif
}
    return $prefix
}

if {$argc != 2} {
    error "Usage: patch_sqlite_vec1.tcl <upstream-vec1.c> <tsrc/vec1.c>"
}
lassign $argv src dst
# Jim requires an existing path for file normalize. The destination is new
# on a clean build, so resolve its directory and append the filename.
set target [file join [file normalize [file dirname $dst]] [file tail $dst]]
if {[string equal -nocase [file normalize $src] $target]} {
    error "The staged Vec1 destination must differ from the upstream source"
}
set in [open $src r]
set source [read $in]
close $in
set staged [adapt_vec1 $source]
# MSVC's bootstrap Jim has no native pid command. Reserve a sibling with
# exclusive creation so a stale or concurrent staging file is never truncated.
for {set n 0} {1} {incr n} {
    set tmp "$dst.$n.tmp"
    if {![catch {open $tmp {WRONLY CREAT EXCL}} out]} { break }
    if {![file exists $tmp]} { error $out }
}
if {[catch {
    puts -nonewline $out $staged
    close $out
    file rename -force $tmp $dst
} message]} {
    catch {close $out}
    catch {file delete $tmp}
    error $message
}
puts "Staged Vec1 for static registration: $dst"
