# Register the InfoSchema virtual tables on each new connection.
: "${SQLITE_ENABLE_INFOSCHEMA=1}"
validate_switches SQLITE_ENABLE_INFOSCHEMA
if (( SQLITE_ENABLE_INFOSCHEMA )); then
    : "${SQLITE_ENABLE_ENVIRON=0}"
    validate_switches SQLITE_ENABLE_ENVIRON
    project_source SQLiteInfoSchema infoschema INFOSCHEMA
    if (( SQLITE_ENABLE_ENVIRON )); then
        # This feature belongs to InfoSchema and has no separate initializer.
        hook_defines+=(-DSQLITE_ENABLE_ENVIRON)
        smoke_tests+=("SELECT EXISTS(SELECT 1 FROM pragma_module_list WHERE name='infoschema_environ') AND length(infoschema_sqlite_path())>0")
    fi
    smoke_tests+=("SELECT EXISTS(SELECT 1 FROM information_schema.functions WHERE builtin=1 AND name='abs' AND narg=1)")
fi
