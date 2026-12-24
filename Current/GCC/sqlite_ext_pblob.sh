# Install the directory first. Keep its old contents until the public header
# has also been replaced by rename. Never write through a previous hard link.
install_fp16_headers() {
    local incoming=$1 dest=$tsrc/fp16 backup
    require_extension_claim
    backup=$(mktemp -d -- "$tsrc/.fp16.XXXXXXXX")
    if [[ -d $dest ]]; then
        mv -T -- "$dest" "$backup/previous"
    fi
    if mv -T -- "$incoming/fp16" "$dest"; then
        if mv -fT -- "$incoming/fp16.h" "$tsrc/fp16.h"; then
            rm -rf -- "${backup:?}"
            return
        fi
        mv -T -- "$dest" "$incoming/fp16" ||
            die "Cannot roll back FP16 headers. Inspect $dest and $backup"
    fi
    if [[ -d $backup/previous ]]; then
        mv -T -- "$backup/previous" "$dest" ||
            die "Cannot restore FP16 headers. Previous tree retained at $backup/previous"
    fi
    rmdir -- "$backup"
    die "Cannot install FP16 headers under $tsrc"
}

# The archive is unpacked in the run's private workspace. Move only the
# public header and its matching subtree, leaving other tsrc entries alone.
stage_fp16_headers() {
    local headers
    headers=$(unpack_zip "$fp16" "${work:?}/fp16" include/fp16.h include/fp16/fp16.h include/fp16/bitcasts.h include/fp16/macros.h)
    [[ -d $tsrc && ! -L $tsrc && ! -L $tsrc/fp16 &&
       ( ! -e $tsrc/fp16 || -d $tsrc/fp16 ) && ! -L $tsrc/fp16.h &&
       ( ! -e $tsrc/fp16.h || -f $tsrc/fp16.h ) ]] ||
        die "Invalid FP16 staging destination under $tsrc"
    [[ ! -L $headers && ! -L $headers/include && ! -L $headers/include/fp16 &&
       -f $headers/include/fp16.h && ! -L $headers/include/fp16.h ]] ||
        die "Invalid FP16 include tree"
    local invalid
    invalid=$(find "$headers/include/fp16" ! -type f ! -type d -print -quit)
    [[ -z $invalid ]] || die "Unexpected FP16 entry: $invalid"
    install_fp16_headers "$headers/include"
}

: "${SQLITE_ENABLE_PBLOB=1}"
validate_switches SQLITE_ENABLE_PBLOB
if (( SQLITE_ENABLE_PBLOB )); then
    project_source SQLitePackedBlob pblob PBLOB
    # The deferred preparation callback also uses this archive path.
    fp16="${cache:?}/fp16_master.zip"
    register_download https://github.com/Maratyszcza/FP16/archive/refs/heads/master.zip "$fp16"
    header_archives+=("$fp16")
    # Reserve both destinations before any hook can copy into tsrc.
    record_input fp16 "$fp16"
    dependency_names+=(fp16.h fp16)
    dependency_files+=(fp16.h fp16/fp16.h fp16/bitcasts.h fp16/macros.h)
    prepare_steps+=(stage_fp16_headers)
    smoke_tests+=("SELECT json_array(pblob_unpack(pblob_pack('[1,2]'))) = '[[1.0,2.0]]'")
fi
