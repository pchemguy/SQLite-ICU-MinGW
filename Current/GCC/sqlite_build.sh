#!/usr/bin/env bash
# Build and package native Linux SQLite with the selected built-in extensions.
set -euo pipefail
export LC_ALL=C
shopt -s nullglob

# Command-line selection and defaults that environment switches may override.
preset=full
action=build
declare preset_icu preset_stock preset_extras

# Paths shared by build phases, sourced hooks, and the process-level exit trap.
declare base out cache src build tsrc work inputs stage sqlite_zip extension_stamp
declare -a managed_paths=()
declare lockfd archive_hash tcl version

# Configure and Make arguments, ordered extension sources, and hook registrations.
declare -a configure_args=() options=() extra_src=()
declare -a sources=() names=() macros=() hooks=()
declare -a guard_sources=() plain_sources=() plain_names=()
declare -a headers=() header_names=() input_records=() hook_defines=()
declare -a dependency_names=() dependency_files=()
declare -a separate_names=() hook_inputs=() make_extensions=()
declare -i stock_count=0
declare -a download_urls=() download_targets=()
declare -a header_archives=() prepare_steps=() smoke_tests=()

# Run the requested action and publish the SQLite package after verification.
main() {
    if [[ ${1:-} == --check-preset ]]; then
        (( $# == 2 )) || die '--check-preset requires exactly one name'
        select_preset "$2"
        return
    fi
    parse_arguments "$@"
    if [[ $action == help ]]; then
        usage
        return 0
    fi

    select_preset "$preset"
    base=$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
    # shellcheck source=tool/build_root.sh
    source "$base/tool/build_root.sh"
    resolve_paths
    if [[ $action == clean ]]; then
        clean_output_root
        return
    fi

    open_build_root build
    resolve_build_settings
    load_build_helpers
    create_workspace
    collect_extensions
    validate_extension_names
    ensure_dependencies
    prepare_sqlite_source
    fetch_registered_downloads

    set_build_options
    finalize_extension_list
    report_build_settings
    write_build_inputs
    configure_sqlite_if_needed
    prepare_target_sources
    compile_sqlite

    stage_package
    verify_package
    publish_package
    report_success
}

# Record the requested action and preset, stopping at the first help option.
parse_arguments() {
    while (( $# )); do
        case $1 in
            --preset)
                (( $# >= 2 )) || die '--preset requires a name'
                preset=$2
                shift 2
                ;;
            clean)
                action=clean
                shift
                ;;
            -h|--help)
                action=help
                return 0
                ;;
            *) die "Unknown argument: $1" ;;
        esac
    done
}

# Print the supported command-line forms to standard output.
usage() {
    printf '%s\n' 'Usage: sqlite_build.sh [--preset bare|bare-icu|bare-icu-ext|full] [clean]' \
        '       sqlite_build.sh --check-preset NAME' \
        'The default is full. OUT_DIR selects the local build and install root.'
}

# Write a diagnostic to standard error and stop the build.
die() {
    printf 'sqlite_build: %s\n' "$*" >&2
    exit 1
}

# Set the default ICU, stock-module, and project-hook switches for preset $1.
select_preset() {
    case $1 in
        bare)         preset_icu=0; preset_stock=0; preset_extras=0 ;;
        bare-icu)     preset_icu=1; preset_stock=0; preset_extras=0 ;;
        bare-icu-ext) preset_icu=1; preset_stock=1; preset_extras=0 ;;
        full)         preset_icu=1; preset_stock=1; preset_extras=1 ;;
        *) die "Unknown preset: $1" ;;
    esac
}

# Resolve the output root and the paths used by the SQLite build.
resolve_paths() {
    resolve_output_root
    cache=$out/cache
    src=$out/sqlite
    build=$out/build
    tsrc=$build/tsrc
    sqlite_zip=$cache/sqlite.zip
    extension_stamp=$tsrc/.extensions-ready
}

# Lock an existing managed root and remove its build outputs, retaining the cache.
clean_output_root() {
    if [[ ! -d $out ]]; then return 0; fi
    lock_output_root
    check_output_ownership clean
    rm -rf -- "${managed_paths[@]}"
}

# Apply preset defaults to unset feature switches and resolve the toolchain.
resolve_build_settings() {
    : "${USE_ICU=$preset_icu}" "${SQLITE_EXTRA=$preset_stock}" "${USE_EXTRAS=$preset_extras}"
    validate_switches USE_ICU SQLITE_EXTRA USE_EXTRAS
    set_toolchain_defaults
}

# Require each named build or hook switch to be a literal 0 or 1.
validate_switches() {
    local flag
    for flag in "$@"; do
        [[ ${!flag} =~ ^[01]$ ]] || die "$flag must be 0 or 1."
    done
}

# Select the compiler, optimization flags, and positive Make parallelism.
set_toolchain_defaults() {
    : "${CC:=gcc}" "${CFLAGS:=-O2}" "${JOBS:=$(getconf _NPROCESSORS_ONLN)}"
    [[ $JOBS =~ ^[1-9][0-9]*$ ]] || die 'JOBS must be a positive integer.'
    export CC CFLAGS
}

# Load the dependency and source helpers used by this driver and its hooks.
load_build_helpers() {
    # shellcheck source=tool/dependencies.sh
    source "$base/tool/dependencies.sh"
    # shellcheck source=tool/sources.sh
    source "$base/tool/sources.sh"
}

# Create the per-run staging directory and install cleanup traps.
create_workspace() {
    work=$(mktemp -d "$out/.work.XXXXXXXX")
    trap 'cleanup_workspace "$?"' EXIT
    trap 'exit 129' HUP
    trap 'exit 130' INT
    trap 'exit 143' TERM
    inputs=$work/build-inputs.txt
    stage=$work/prefix
}

# Remove temporary files on exit and preserve a failed build or signal status.
cleanup_workspace() {
    local status=$1 cleanup_status=0
    rm -rf -- "${work:?}" || cleanup_status=$?
    if (( status != 0 )); then exit "$status"; fi
    exit "$cleanup_status"
}

# Acquire the canonical archive and make its matching source tree available.
prepare_sqlite_source() {
    fetch_sqlite_archive
    refresh_sqlite_source
}

# Populate the SQLite archive cache and record the digest of the selected ZIP.
fetch_sqlite_archive() {
    download https://sqlite.org/src/zip/sqlite.zip "$sqlite_zip"
    archive_hash=$(sha256sum < "$sqlite_zip")
    archive_hash=${archive_hash%% *}
}

# Replace the extracted SQLite tree when its recorded archive digest differs.
refresh_sqlite_source() {
    local unpacked
    if [[ -f $src/.archive-sha256 && $(<"$src/.archive-sha256") == "$archive_hash" ]]; then
        return 0
    fi
    unpacked=$(unpack_zip "$sqlite_zip" "$work/sqlite" configure main.mk tool/mksqlite3c.tcl)
    printf '%s\n' "$archive_hash" > "$unpacked/.archive-sha256"
    if [[ -e $src ]]; then mv -T -- "$src" "$work/previous-source"; fi
    mv -T -- "$unpacked" "$src"
}

# Assemble the default SQLite options and flags for the selected dependencies.
set_build_options() {
    set_sqlite_defaults
    options+=("${hook_defines[@]}")
    if (( USE_ICU )); then add_icu_flags; fi
    if (( SQLITE_EXTRA )); then add_zlib_flags; fi
}

# Initialize the upstream configure arguments and SQLite compile-time options.
set_sqlite_defaults() {
    configure_args=(
        --prefix="$out"
        --enable-shared
        --enable-static
        --soname=legacy
        --disable-rpath
        --disable-tcl
        --enable-session
        --enable-fts3
        --enable-fts4
        --enable-fts5
        --enable-rtree
        --enable-geopoly
        --enable-column-metadata
        --enable-dbpage
        --enable-dbstat
        --enable-carray
    )
    options=(
        -DSQLITE_ENABLE_RBU
        -DSQLITE_ENABLE_API_ARMOR
        -DSQLITE_ENABLE_NORMALIZE
        -DSQLITE_ENABLE_FTS3_PARENTHESIS
        -DSQLITE_ENABLE_FTS3_TOKENIZER
        -DSQLITE_ENABLE_EXPLAIN_COMMENTS=1
        -DSQLITE_ENABLE_OFFSET_SQL_FUNC=1
        -DSQLITE_ENABLE_QPSG
        -DSQLITE_ENABLE_STAT4
        -DSQLITE_DQS=0
        -DSQLITE_LIKE_DOESNT_MATCH_BLOBS
        -DSQLITE_MAX_EXPR_DEPTH=100
        -DSQLITE_MAX_ATTACHED=100
        -DSQLITE_OMIT_DEPRECATED
        -DSQLITE_DEFAULT_FOREIGN_KEYS=1
        -DSQLITE_DEFAULT_SYNCHRONOUS=1
        -DSQLITE_TRUSTED_SCHEMA=1
        -DSQLITE_USE_URI=1
        -DSQLITE_SOUNDEX
        -DSQLITE_ENABLE_STMTVTAB
        -DSQLITE_ENABLE_BYTECODE_VTAB
    )
}

# Link ICU's common and internationalization C APIs and enable ICU collations.
add_icu_flags() {
    local cflags libs
    cflags=$(pkg-config --cflags icu-i18n icu-uc)
    libs=$(pkg-config --libs icu-i18n icu-uc)
    configure_args+=("--with-icu-ldflags=$libs" "--with-icu-cflags=$cflags" --enable-icu-collations)
    export CPPFLAGS="${CPPFLAGS:-} $cflags"
}

# Give configure the zlib headers and library search paths for the stock modules.
add_zlib_flags() {
    CPPFLAGS="${CPPFLAGS:-} $(pkg-config --cflags zlib)"
    LDFLAGS="${LDFLAGS:-} $(pkg-config --libs-only-L zlib)"
    export CPPFLAGS LDFLAGS
}

# Register stock sources first, then let project hooks validate and register their inputs.
collect_extensions() {
    if (( SQLITE_EXTRA )); then register_stock_extensions; fi
    stock_count=${#names[@]}
    if (( USE_EXTRAS )); then load_project_hooks; fi
}

# All hooks share one tsrc. Reject collisions before copying a source or
# clearing the previous dispatcher, including separately compiled inputs.
validate_extension_names() {
    local name previous index guard separate=0
    local -a seen=()
    local -A guards=()
    for name in "${names[@]}" "${separate_names[@]}" "${plain_names[@]}" \
                "${header_names[@]}" "${dependency_names[@]}"; do
        case ${name##*/} in
            misc_ext_init.c|.extension-sources|.extensions-ready)
                die "$name is reserved for the build driver." ;;
        esac
        [[ -n $name && $name != */* ]] || die "Expected a staged basename: $name"
        for previous in "${seen[@]}"; do
            [[ $previous != "$name" ]] || die "Duplicate staged basename: $name"
        done
        seen+=("$name")
    done
    for name in "${names[@]}" "${plain_names[@]}" "${separate_names[@]}"; do
        [[ $name == *.[cC] ]] || die "Expected a C source: $name"
    done
    for name in "${header_names[@]}"; do
        [[ $name != *.[cC] ]] || die "Expected a header, got a C source: $name"
    done
    (( ${#macros[@]} == ${#names[@]} + ${#separate_names[@]} )) ||
        die 'Extension source and guard counts differ.'
    # add_source recorded its guard positions. The remaining positions belong
    # to separately compiled sources in their own registration order.
    for index in "${!macros[@]}"; do
        guard=${macros[index]}
        [[ $guard =~ ^[A-Z0-9_]+$ ]] || die "Invalid extension guard: $guard"
        [[ ! ${guards[$guard]+set} ]] || die "Duplicate extension guard: $guard"
        guards[$guard]=1
        if [[ ! ${guard_sources[index]+set} ]]; then
            guard_sources[index]=${separate_names[separate]}
            (( separate += 1 ))
        fi
    done
}

# Register the 15 stock sources and their build macros in amalgamation order.
register_stock_extensions() {
    local name macro
    for name in compress csv decimal fuzzer noop prefixes regexp remember rot13 series sha1 shathree sqlar uint uuid; do
        case $name in
            rot13) macro=ROT ;;
            sha1)  macro=SHA ;;
            *)     macro=${name^^} ;;
        esac
        add_source "$src/ext/misc/$name.c" "$macro"
    done
}

# Source each project hook in filename order so it can register sources and callbacks.
load_project_hooks() {
    local hook hook_owner roots includes steps static index
    hooks=("$base"/sqlite_ext_*.sh)
    for hook in "${hooks[@]}"; do
        hook_owner=${hook##*/}
        roots=$(( ${#names[@]} + ${#plain_names[@]} ))
        includes=${#headers[@]}
        steps=${#prepare_steps[@]}
        static=${#separate_names[@]}
        # shellcheck source=/dev/null
        source "$hook"
        if (( roots == ${#names[@]} + ${#plain_names[@]} )); then
            (( includes == ${#headers[@]} )) || die "$hook_owner needs a C source for its headers."
            (( steps == ${#prepare_steps[@]} || static < ${#separate_names[@]} )) ||
                die "$hook_owner needs a C source for its preparation callback."
        fi
        for (( index=static; index<${#separate_names[@]}; index++ )); do
            record_input static "${separate_names[index]}"
        done
    done
}

# Install the initializer guards and place the dispatcher before project sources.
# Separately compiled extensions also register a macro, even with no other sources.
finalize_extension_list() {
    extra_src=()
    if (( ${#macros[@]} )); then
        local -a paths=("${names[@]/#/tsrc/}")
        options+=(-DSQLITE_EXTRA_AUTOEXT=sqlite3ExtraAutoExtInit "${macros[@]/#/-DSQLITE_ENABLE_}")
        extra_src=(
            "${paths[@]:0:stock_count}"
            tsrc/misc_ext_init.c
            "${paths[@]:stock_count}"
        )
    fi
    extra_src+=("${plain_names[@]/#/tsrc/}")
}

# Display the effective preset switches and output root.
report_build_settings() {
    printf 'Preset %s | ICU=%s stock=%s project hooks=%s | %s\n' "$preset" "$USE_ICU" "$SQLITE_EXTRA" "$USE_EXTRAS" "$out"
}

# Write the compiler, dependency, and source records used to detect stale builds.
write_build_inputs() {
    {
        write_toolchain_inputs
        write_dependency_inputs
        write_input_digests
    } > "$inputs"
}

# Record the toolchain, options, ordered Make fragments and hook assignments.
write_toolchain_inputs() {
    local var
    printf 'SQLite archive: %s\nCompiler: %s\n' "$archive_hash" "$(command -v "$CC")"
    "$CC" -dumpmachine
    "$CC" --version
    printf '%s\n' "${configure_args[@]}" "${options[@]}" "${extra_src[@]}" "${make_extensions[@]}"
    if (( ${#input_records[@]} )); then printf '%s\n' "${input_records[@]}"; fi
    for var in CFLAGS CPPFLAGS LDFLAGS CPATH LIBRARY_PATH PKG_CONFIG_PATH PKG_CONFIG_LIBDIR PKG_CONFIG_SYSROOT_DIR; do
        printf '%s=%s\n' "$var" "${!var-}"
    done
}

# Record dependency versions and flags, probing optional zlib when metadata is absent.
write_dependency_inputs() {
    local module
    for module in zlib icu-i18n icu-uc; do
        if [[ $module == icu-* && $USE_ICU == 0 ]]; then continue; fi
        if command -v pkg-config >/dev/null && pkg-config --exists "$module"; then
            printf '%s: ' "$module"
            pkg-config --modversion "$module"
            pkg-config --cflags --libs "$module"
        else
            printf '%s: no pkg-config metadata\n' "$module"
            if [[ $module == zlib ]] && system_zlib_available; then
                printf 'zlib: system headers and library found\n'
            fi
        fi
    done
}

# Return success if the compiler can link a trivial program against system zlib.
system_zlib_available() {
    printf '#include <zlib.h>\nint main(void){return !zlibVersion();}\n' |
        "$CC" -x c - -lz -o "$work/check-zlib" 2>/dev/null
}

# Emit SHA-256 records for the build scripts, registered sources and header archives.
write_input_digests() {
    sha256sum -- "$base/sqlite_build.sh" "$base"/tool/*.sh "$base"/tool/*.tcl \
        "${hooks[@]}" "${sources[@]}" "${plain_sources[@]}" "${headers[@]}" \
        "${header_archives[@]}" "${hook_inputs[@]}"
}

# Reconfigure on a manifest change and record inputs after all configure checks succeed.
configure_sqlite_if_needed() {
    if cmp -s "$inputs" "$build/build-inputs.txt"; then return 0; fi
    configure_sqlite
    if (( SQLITE_EXTRA )); then verify_configured_zlib; fi
    cp -- "$inputs" "$build/build-inputs.txt"
}

# Recreate the out-of-tree build directory and run SQLite configure in it.
configure_sqlite() {
    rm -rf -- "${build:?}"
    mkdir -p -- "$build"
    (cd "$build" && "$src/configure" "${configure_args[@]}")
}

# Require configure to have found zlib before compiling the stock extensions.
verify_configured_zlib() {
    grep -Eq '^LDFLAGS\.zlib *=.*-lz' "$build/Makefile" || die 'SQLite configure did not find the required zlib.'
}

# Guard the root before Make can use it. Validate the selected files even on
# a cache hit, when no preparation callback or Tcl tool will run.
prepare_target_sources() {
    [[ ! -L $tsrc ]] || die "Expected a regular staging directory: $tsrc"
    prepare_target_tree
    if (( ${#macros[@]} + ${#plain_names[@]} == 0 )); then return 0; fi
    check_staged_paths
    claim_extension_names
    if extensions_need_staging; then
        invalidate_extension_stamp
        copy_extension_sources
        select_tcl_interpreter
        run_extension_prepare_hooks
        # A callback can change a file even when no dispatcher is requested.
        verify_staged_inputs
        if (( ${#macros[@]} )); then
            generate_extension_dispatcher
            verify_dispatcher_entries
        fi
        bundle_extension_headers
        mark_extensions_ready
    else
        verify_staged_inputs
    fi
}

# Missing inputs can be repaired before staging. After preparation all files
# must be present and private, including headers used by a plain-only build.
verify_staged_inputs() {
    local name
    check_staged_paths
    for name in "${names[@]}" "${plain_names[@]}" "${header_names[@]}" \
                "${separate_names[@]}" "${dependency_files[@]}"; do
        [[ -s $tsrc/$name ]] || die "Missing or empty staged input: $name"
    done
    check_private_sources "${names[@]}" "${plain_names[@]}" "${header_names[@]}" "${dependency_files[@]}"
}

# Run the upstream target-source rule, forcing regeneration for a missing header.
prepare_target_tree() {
    if [[ ! -s $tsrc/sqlite3.h ]]; then rm -f -- "$build/.target_source"; fi
    make_sqlite .target_source
}

# Include each hook's original inputs so equal basenames cannot transfer ownership.
write_extension_claim() {
    printf '%s\0' guarded "${guard_sources[@]}" guards "${macros[@]}" \
        plain "${plain_names[@]}" headers "${header_names[@]}" dependencies "${dependency_names[@]}" \
        inputs "${input_records[@]}"
}

# A deferred installer must still hold the original reservation at install time.
require_extension_claim() {
    local record=$tsrc/.extension-sources
    [[ -f $record && ! -L $record ]] && write_extension_claim | cmp -s -- "$record" - ||
        die "Staged extension ownership changed: $record"
}

# SQLite recreates tsrc on each .target_source rebuild. Claim the selected
# basenames once per tree, before any callback can replace a core file. Keep
# this record across failed attempts, independently of the readiness stamp.
claim_extension_names() {
    local record=$tsrc/.extension-sources requested=$work/extension-sources name
    if [[ -e $record || -L $record ]]; then
        require_extension_claim
        return
    fi
    for name in "${guard_sources[@]}" "${plain_names[@]}" "${header_names[@]}" \
                "${dependency_names[@]}"; do
        [[ ! -e $tsrc/$name && ! -L $tsrc/$name ]] ||
            die "Extension basename already owned by SQLite: $name"
    done
    write_extension_claim > "$requested"
    mv -T -- "$requested" "$record"
}

# Return success when selected source files or their preparation stamp are stale.
extensions_need_staging() {
    local staged
    if (( ${#macros[@]} + ${#plain_names[@]} == 0 )); then return 1; fi
    if [[ ! -f $extension_stamp || $build/.target_source -nt $extension_stamp ]]; then return 0; fi
    for staged in "${extra_src[@]}" "${separate_names[@]/#/tsrc/}" \
                  "${header_names[@]/#/tsrc/}" "${dependency_files[@]/#/tsrc/}"; do
        if [[ ! -s $build/$staged ]]; then return 0; fi
    done
    return 1
}

# Leave staging retryable if a copy, project callback, or Tcl step fails.
invalidate_extension_stamp() {
    rm -f -- "$extension_stamp"
}

# Reject shared inodes before in-place preparation or reuse. During a fresh
# copy the amalgamated inputs are replaced by rename, so old hard links are safe.
check_private_sources() {
    local name
    for name in "$@"; do
        [[ ! -e $tsrc/$name || $(stat -c %h -- "$tsrc/$name") == 1 ]] ||
            die "Expected a separate regular staged copy: $name"
    done
}

# Reject links to the dispatcher and special files before and after callbacks.
check_staged_paths() {
    local name
    [[ -d $tsrc && ! -L $tsrc ]] || die "Expected a regular staging directory: $tsrc"
    [[ ! -L $tsrc/misc_ext_init.c && ( ! -e $tsrc/misc_ext_init.c || -f $tsrc/misc_ext_init.c ) ]] ||
        die "Expected a regular dispatcher: $tsrc/misc_ext_init.c"
    for name in "${dependency_names[@]}"; do
        [[ ! -L $tsrc/$name ]] || die "Linked dependency path: $name"
    done
    for name in "${names[@]}" "${separate_names[@]}" "${plain_names[@]}" "${header_names[@]}" \
                "${dependency_files[@]}" .extensions-ready .extension-sources; do
        [[ ! -L $tsrc/$name && ( ! -e $tsrc/$name || -f $tsrc/$name ) &&
            ! $tsrc/$name -ef $tsrc/misc_ext_init.c ]] ||
            die "Expected a separate regular staged copy: $name"
    done
    check_private_sources misc_ext_init.c .extensions-ready .extension-sources "${separate_names[@]}"
}

# Finish copying the whole group before replacing any destination. Renames
# within tsrc break existing hard links without writing to the other names.
copy_extension_sources() (
    local pending name
    check_staged_paths
    local -a files=("${sources[@]}" "${plain_sources[@]}" "${headers[@]}")
    if (( ${#files[@]} == 0 )); then return 0; fi
    pending=$(mktemp -d -- "$tsrc/.sources.XXXXXXXX")
    trap 'rm -rf -- "${pending:?}"' EXIT
    cp -- "${files[@]}" "$pending/"
    for name in "${names[@]}" "${plain_names[@]}" "${header_names[@]}"; do
        mv -fT -- "$pending/$name" "$tsrc/$name"
    done
)

# Run the preparation callbacks registered by the selected project hooks.
run_extension_prepare_hooks() {
    local prepare
    for prepare in "${prepare_steps[@]}"; do "$prepare"; done
}

# Select system Tcl when available, otherwise build SQLite's bundled Jim.
select_tcl_interpreter() {
    if command -v tclsh >/dev/null; then
        tcl=$(command -v tclsh)
    else
        make_sqlite jimsh
        tcl=$build/jimsh
    fi
}

# Have Tcl verify each guard against its own definition before installing edits.
generate_extension_dispatcher() {
    local index
    local -a pairs=()
    check_staged_paths
    check_private_sources "${names[@]}"
    for index in "${!macros[@]}"; do
        pairs+=("${macros[index]}" "${guard_sources[index]}")
    done
    rm -f -- "$tsrc/misc_ext_init.c"
    (cd "$tsrc" && "$tcl" "$base/tool/patch_sqlite_misc_autoext.tcl" --expect-guards "${pairs[@]}")
}

# Require one generated dispatcher entry for every registered build macro.
verify_dispatcher_entries() {
    local macro
    for macro in "${macros[@]}"; do
        grep -Fxq "#ifdef SQLITE_ENABLE_$macro" "$tsrc/misc_ext_init.c" || die "Missing dispatcher entry: $macro"
    done
}

# Inline local extension headers in the staged C sources using the selected Tcl.
bundle_extension_headers() {
    local -a roots=("${names[@]}" "${plain_names[@]}")
    if (( ${#roots[@]} == 0 )); then return 0; fi
    if (( ${#header_names[@]} )); then
        roots+=(--headers "${header_names[@]}")
    fi
    (cd "$tsrc" && BUNDLE_EXTRA_SRC_TRACE=${BUNDLE_EXTRA_SRC_TRACE:-0} "$tcl" "$base/tool/bundle_staged.tcl" "${roots[@]}")
}

# Mark the fully prepared target sources as available for the next build.
mark_extensions_ready() {
    touch "$extension_stamp"
}

# Read SQLite's configured Makefile first. Each registered fragment adds its own
# prerequisites and link inputs to the CLI, shared library and static archive.
compile_sqlite() {
    # Make uses EXTRA_SRC both as prerequisites and as arguments to the Tcl generator.
    local -a make_src=("${extra_src[@]// /\\ }")
    make_sqlite -f Makefile "${make_extensions[@]}" "EXTRA_SRC=${make_src[*]}" sqlite3 libsqlite3.so libsqlite3.a
}

# Run GNU Make in the configured tree with the effective options and supplied targets.
make_sqlite() {
    make -C "$build" -j "$JOBS" "OPTIONS=${options[*]}" "$@"
}

# Assemble a complete distribution under the private staging prefix.
stage_package() {
    version=$(<"$src/VERSION")
    mkdir -p -- "$stage"/{bin,include,lib/pkgconfig} "$out/.packages"
    stage_cli
    stage_libraries
    stage_headers
    write_pkgconfig
}

# Install the SQLite command-line executable in the staged bin directory.
stage_cli() {
    install -m755 -- "$build/sqlite3" "$stage/bin/"
}

# Install the versioned SQLite library, its linker and SONAME links, and the archive.
stage_libraries() {
    local library_file="libsqlite3.so.$version"
    install -m755 -- "$build/libsqlite3.so" "$stage/lib/$library_file"
    ln -s "$library_file" "$stage/lib/libsqlite3.so.0"
    ln -s "$library_file" "$stage/lib/libsqlite3.so"
    install -m644 -- "$build/libsqlite3.a" "$stage/lib/"
}

# Install the public SQLite and session headers in the staged include directory.
stage_headers() {
    install -m644 -- "$build"/{sqlite3.h,sqlite3ext.h,sqlite3session.h} "$stage/include/"
}

# Write a sqlite3.pc whose prefix follows the location of the packaged file.
write_pkgconfig() {
    # shellcheck disable=SC2016
    sed 's|^prefix=.*|prefix=${pcfiledir}/../..|' "$build/sqlite3.pc" > "$stage/lib/pkgconfig/sqlite3.pc"
}

# Verify the staged CLI version and run every SQL check registered by the hooks.
verify_package() {
    local query
    local -a cli=("$stage/bin/sqlite3" -batch -init /dev/null :memory:)
    [[ $("${cli[@]}" 'SELECT sqlite_version()') == "$version" ]] || die 'Packaged CLI verification failed.'
    for query in "${smoke_tests[@]}"; do
        [[ $("${cli[@]}" "$query") == 1 ]] || die "Packaged CLI check failed: $query"
    done
}

# Expose the verified generation atomically and then retire previous generations.
publish_package() {
    local generation=".packages/prefix.${work##*.}"
    ensure_package_links
    switch_package_generation "$generation"
    prune_old_generations "$generation"
}

# Establish and validate the public bin, include and lib links through package/.
ensure_package_links() {
    local dir
    for dir in bin include lib; do
        if [[ ! -e $out/$dir && ! -L $out/$dir ]]; then ln -s "package/$dir" "$out/$dir"; fi
        [[ $(readlink -- "$out/$dir") == "package/$dir" ]] || die "Unexpected package path: $out/$dir"
    done
}

# Move the staged prefix to relative path $1 and atomically switch the package link.
switch_package_generation() {
    local generation=$1
    mv -T -- "$stage" "$out/$generation"
    ln -s "$generation" "$work/current"
    mv -Tf -- "$work/current" "$out/package"
}

# Remove obsolete generations, retaining the published relative path supplied as $1.
prune_old_generations() {
    local keep="$out/$1" old
    for old in "$out"/.packages/prefix.*; do
        if [[ $old != "$keep" ]]; then rm -rf -- "$old"; fi
    done
}

# Report the SQLite version and output root of the successful build.
report_success() {
    printf 'Built SQLite %s in %s\n' "$version" "$out"
}

main "$@"
