# ICUex uses the upstream ICU integration.
: "${SQLITE_ENABLE_ICUEX=$USE_ICU}"
validate_switches SQLITE_ENABLE_ICUEX
if (( SQLITE_ENABLE_ICUEX )); then
    (( USE_ICU )) || die 'ICUex requires USE_ICU=1.'
    project_source SQLiteICUex icuex ICUEX
    smoke_tests+=("SELECT str_casefold('ABC')='abc' AND 'A'='a' COLLATE UTF_CI")
fi
