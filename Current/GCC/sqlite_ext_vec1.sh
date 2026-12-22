# Register Vec1 with the per-connection dispatcher and pass the selected objects
# to tool/vec1.mk as one VEC1_OBJS assignment. The fragment handles all linkage.

# Stage the native Vec1 implementation before the dispatcher scans its initializer.
stage_vec1() {
    "$tcl" "$base/tool/patch_sqlite_vec1.tcl" "$src/ext/vec1/vec1.c" "$tsrc/vec1.c"
}

# Choose the default dispatch mode from the compiler target.
: "${SQLITE_ENABLE_VEC1=1}"
validate_switches SQLITE_ENABLE_VEC1
if (( SQLITE_ENABLE_VEC1 )); then
    case "$("$CC" -dumpmachine)" in
        x86_64-*|i?86-*) : "${VEC1_AVX2=1}" ;;
        *)
            : "${VEC1_AVX2=0}"
            if [[ $VEC1_AVX2 == 1 ]]; then
                die 'VEC1_AVX2=1 requires an x86 or x86-64 compiler target.'
            fi
            ;;
    esac
    validate_switches VEC1_AVX2
    macros+=(VEC1)
    separate_names+=(vec1.c)
    prepare_steps+=(stage_vec1)
    hook_inputs+=("$src/ext/vec1/vec1.c")
    if (( VEC1_AVX2 )); then
        add_static_rules "$base/tool/vec1.mk" \
            "VEC1_OBJS=vec1-dispatch.o vec1-avx2.o"
    else
        add_static_rules "$base/tool/vec1.mk" "VEC1_OBJS=vec1-only.o"
    fi
    smoke_tests+=("SELECT vec1_cos_distance(vec1_from_json('[1,0]'),vec1_from_json('[0,1]'))=1")
fi
