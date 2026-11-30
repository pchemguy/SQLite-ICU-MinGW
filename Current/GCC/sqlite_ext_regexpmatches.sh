# This source uses the private definitions in stock regexp.c and SQLite JSON.
: "${SQLITE_ENABLE_REGEXPMATCHES=$SQLITE_EXTRA}"
validate_switches SQLITE_ENABLE_REGEXPMATCHES
if (( SQLITE_ENABLE_REGEXPMATCHES )); then
    (( SQLITE_EXTRA )) || die 'RegexpMatches requires SQLITE_EXTRA=1 (stock regexp.c).'
    project_source SQLiteRegexpMatches regexpmatches REGEXPMATCHES
    smoke_tests+=("SELECT json_array(regexp_matches('[0-9]+','a12b3'))='[[\"12\",\"3\"]]'")
fi
