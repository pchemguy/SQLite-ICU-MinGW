# Shared by the driver and the sqlite_ext_*.sh hooks.

# Cache URL $1 at path $2 after HTTP 200 with a non-HTML Content-Type and a nonempty payload.
download() {
    local url=$1 target=$2 response code media
    if [[ -s $target && -f $target ]]; then return; fi
    mkdir -p -- "$(dirname -- "$target")"
    printf 'Fetching %s\n' "$url" >&2
    response=$(curl --fail --location --retry 3 --silent --show-error \
        --output "${work:?}/download.part" --write-out '%{http_code} %{content_type}' -- "$url") ||
        die "Download failed: $url"
    code=${response%% *}
    media=${response#* }
    media=${media,,}
    if [[ $code != 200 || -z ${media//[[:space:]]/} || $media =~ ^[[:space:]]*text/html([[:space:]]*\;|[[:space:]]*$) || ! -s $work/download.part ]]; then
        die "Invalid download ($response): $url"
    fi
    mv -fT -- "$work/download.part" "$target"
}

# Extract ZIP $1 under $2, verify the requested files, and print the source root.
unpack_zip() {
    local archive=$1 destination=$2
    shift 2
    local -a roots
    local expected
    mkdir -p -- "$destination" || die "Cannot create $destination"
    unzip -qo "$archive" -d "$destination" || die "Cannot extract $archive"
    roots=("$destination"/*)
    [[ ${#roots[@]} == 1 && -d ${roots[0]} ]] || die "Expected a single source directory in $archive"
    for expected in "$@"; do
        [[ -s ${roots[0]}/$expected ]] || die "Missing $expected in $archive"
    done
    printf '%s\n' "${roots[0]}"
}

# Record the hook, role and original path even if two declarations have the same basename.
record_input() {
    local entry
    printf -v entry 'Input %q %q %q' "${hook_owner:-ext/misc}" "$1" "$2"
    input_records+=("$entry")
}

# Keep the guard's registration position even when static hooks interleave.
add_source() {
    record_input guarded "$1"
    sources+=("$1")
    names+=("${1##*/}")
    macros+=("$2")
    guard_sources[${#macros[@]}-1]=${1##*/}
}

# Plain sources follow registered sources in the amalgamation, with no initializer.
add_plain_source() {
    record_input plain "$1"
    plain_sources+=("$1")
    plain_names+=("${1##*/}")
}

# A local include is copied and tracked, but never passed to mksqlite3c.tcl.
add_header() {
    record_input header "$1"
    headers+=("$1")
    header_names+=("${1##*/}")
}

# Register a Make fragment ($1) and its optional NAME=value arguments in hook order.
# The manifest records the fragment digest and each argument, including spaces.
add_static_rules() {
    (( $# >= 1 )) || die 'add_static_rules requires a makefile'
    local rules=$1
    shift
    hook_inputs+=("$rules")
    make_extensions+=(
        -f "$rules"
        "$@"
    )
}

# Queue URL $1 for download to cache path $2 after all hooks have registered.
register_download() {
    download_urls+=("$1")
    download_targets+=("$2")
}

# Fetch registered inputs in hook order once validation is complete.
fetch_registered_downloads() {
    local index
    for index in "${!download_urls[@]}"; do
        download "${download_urls[index]}" "${download_targets[index]}"
    done
}

# Register a project extension and its download by repository, basename, and macro.
project_source() {
    local repo=$1 name=$2 macro=$3
    local file="${cache:?}/$repo/src/$name.c"
    register_download "https://raw.githubusercontent.com/pchemguy/$repo/refs/heads/main/src/$name.c" "$file"
    add_source "$file" "$macro"
}
