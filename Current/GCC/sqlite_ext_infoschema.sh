# Register the InfoSchema virtual tables on each new connection.
: "${SQLITE_ENABLE_INFOSCHEMA=1}"
validate_switches SQLITE_ENABLE_INFOSCHEMA
if (( SQLITE_ENABLE_INFOSCHEMA )); then
    project_source SQLiteInfoSchema infoschema INFOSCHEMA
    smoke_tests+=("SELECT EXISTS(SELECT 1 FROM information_schema.functions WHERE builtin=1 AND name='abs' AND narg=1)")
fi
