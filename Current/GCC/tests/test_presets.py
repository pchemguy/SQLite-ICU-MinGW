import hashlib
import os
from pathlib import Path
import shlex
import shutil
import subprocess

import pytest


HARNESS = Path(__file__).resolve().parents[1] / "sqlite_build.sh"
CLIENT = Path(__file__).with_name("client.c")
SWITCHES = ("USE_ICU", "SQLITE_EXTRA", "USE_EXTRAS", "SQLITE_ENABLE_ICUEX",
            "SQLITE_ENABLE_PBLOB", "SQLITE_ENABLE_REGEXPMATCHES", "SQLITE_ENABLE_INFOSCHEMA",
            "SQLITE_ENABLE_VEC1", "VEC1_AVX2", "SQLITE_ENABLE_ENVIRON")

# Each stock source has a distinctive registration on a library connection.
# regexpi distinguishes ext/misc/regexp.c from upstream ICU's regexp().
STOCK = {
    "function": {"compress", "decimal", "noop", "regexpi", "remember", "rot13",
                 "sha1", "sha3", "sqlar_compress", "uuid"},
    "module": {"csv", "fuzzer", "prefixes", "generate_series"},
    "collation": {"uint"},
}
PROJECT_FUNCTIONS = {
    "icuex": {("str_casefold", 1), ("str_normalize", 2)},
    "pblob": {("pblob_pack", 1), ("pblob_pack", 2), ("pblob_unpack", 1)},
    "regexpmatches": {("regexp_matches", 2), ("regexpi_matches", 2)},
}
ALL_PROJECT = frozenset(PROJECT_FUNCTIONS) | {"infoschema", "vec1"}
VEC1_ONLY = {"USE_EXTRAS": "1", "SQLITE_ENABLE_ICUEX": "0", "SQLITE_ENABLE_PBLOB": "0",
             "SQLITE_ENABLE_REGEXPMATCHES": "0", "SQLITE_ENABLE_INFOSCHEMA": "0"}


def output(args, env=None):
    return subprocess.check_output(args, env=env, text=True).strip()


def sql(command, query):
    return output([*command, query])


def check_static_rules(inputs, expected):
    """Verify fragment order, argument boundaries and file digests in the manifest."""
    registrations = [inputs[i + 1:i + 3] for i, arg in enumerate(inputs) if arg == "-f"]
    assert registrations == [[str(path), assignment] for path, assignment in expected]
    for path, _ in expected:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        assert f"{digest}  {path}" in inputs


def check_shared_client(shared, prefix, env=None):
    """Inspect the dependencies and run the SQL probe in the same loader environment."""
    dependencies = output(["ldd", shared], env)
    assert "=> not found" not in dependencies, f"Unresolved dependencies for {shared}\n{dependencies}"
    soname = "libsqlite3.so.0"
    entries = [line for line in dependencies.splitlines() if line.lstrip().startswith(f"{soname} =>")]
    assert len(entries) == 1, f"Expected one {soname} entry for {shared}\n{dependencies}"
    loaded = Path(entries[0].split("=>", 1)[1].rsplit(" (", 1)[0].strip()).resolve()
    expected = (prefix / "lib" / soname).resolve()
    assert loaded == expected and prefix.resolve() in loaded.parents, (
        f"{soname} resolved to {loaded}, expected {expected} inside {prefix}"
    )
    return output([shared, "SELECT sqlite_source_id(),sqlite_compileoption_used('EXTRA_AUTOEXT');"], env)


def clients(prefix, tmp_path, *, check_deployment=False):
    """Build both clients and preserve private dependency paths for all normal SQL checks."""
    env = dict(os.environ, PKG_CONFIG_PATH=str(prefix / "lib/pkgconfig"))
    flags = shlex.split(output(["pkg-config", "--cflags", "sqlite3"], env))
    cc = os.environ.get("CC", "gcc")
    shared = tmp_path / "shared-client"
    static = tmp_path / "static-client"
    local_lib = prefix / "lib"
    for target, mode in ((shared, []), (static, ["--static"])):
        libs = shlex.split(output(["pkg-config", *mode, "--libs", "sqlite3"], env))
        if target == static:
            libs[libs.index("-lsqlite3")] = str(local_lib / "libsqlite3.a")
        else:
            # Request RUNPATH so LD_LIBRARY_PATH can override the packaged SQLite.
            libs.append(f"-Wl,--enable-new-dtags,-rpath,{local_lib}")
        subprocess.run([cc, *flags, CLIENT, "-o", target, *libs], check=True)
    identity = check_shared_client(shared, prefix)
    if check_deployment:
        deployment_env = os.environ.copy()
        deployment_env.pop("LD_LIBRARY_PATH", None)
        assert check_shared_client(shared, prefix, env=deployment_env) == identity
    assert "libsqlite3.so" not in output(["readelf", "-d", static])
    return [[shared], [static]]


def check_connection(command, icu, stock, project, shell=False, environ=False):
    functions = set(sql(command, "SELECT DISTINCT name FROM pragma_function_list").splitlines())
    modules = set(sql(command, "SELECT name FROM pragma_module_list").splitlines())
    collations = set(sql(command, "SELECT name FROM pragma_collation_list").splitlines())
    if not shell or stock:
        for kind, actual in (("function", functions), ("module", modules), ("collation", collations)):
            assert STOCK[kind] & actual == (STOCK[kind] if stock else set())
    assert ("icu_load_collation" in functions) == icu
    assert ("vec1" in modules) == ("vec1" in project)
    assert ("vec1_info" in functions) == ("vec1" in project)
    if "vec1" in project:
        assert sql(command, """
            CREATE VIRTUAL TABLE v USING vec1(x);
            INSERT INTO v VALUES(vec1_from_json('[1,0]'));
            SELECT vec1_cos_distance(x,vec1_from_json('[0,1]'))=1 FROM v;
        """) == "1"
    if icu:
        assert sql(command, "SELECT hex(lower('I','tr_TR'))") == "C4B1"
    assert {"UTF_CI", "UTF_CI_AI"} & collations == ({"UTF_CI", "UTF_CI_AI"} if "icuex" in project else set())

    infoschema_modules = {"infoschema_functions", "infoschema_tables", "infoschema_stats"}
    assert infoschema_modules & modules == (infoschema_modules if "infoschema" in project else set())
    assert ("infoschema_environ" in modules) == environ
    assert ("infoschema_sqlite_path" in functions) == environ
    if environ:
        assert sql(command, "SELECT length(infoschema_sqlite_path())>0") == "1"
    if "infoschema" in project:
        probe = ("SELECT EXISTS(SELECT 1 FROM information_schema.functions "
                 "WHERE builtin=1 AND name='abs' AND narg=1)")
        assert sql(command, probe) == "1"
        expected = {"fts3", "fts5", "rtree", "dbpage_vtab", "dbstat_vtab",
                    "stmtvtab", "bytecode_vtab", *project}
        if icu:
            expected.add("icu")
        if stock:
            expected.update({"compress", "csv", "decimal", "fuzzer", "noop", "prefixes",
                             "regexp", "remember", "rot", "series", "sha", "shathree",
                             "sqlar", "uint", "uuid"})
        assert sql(command, "SELECT name FROM information_schema.autoexts").splitlines() == sorted(expected)

    wanted = set().union(*(pairs for key, pairs in PROJECT_FUNCTIONS.items() if key in project))
    names = {name for pairs in PROJECT_FUNCTIONS.values() for name, _ in pairs}
    names_sql = ",".join(f"'{name}'" for name in sorted(names))
    rows = sql(command, f"SELECT name,narg,builtin,type,enc,flags FROM pragma_function_list WHERE name IN ({names_sql})")
    assert set(rows.splitlines()) == {f"{name}|{arity}|0|s|utf8|2099200" for name, arity in wanted}
    if "icuex" in project:
        assert sql(command, "SELECT str_casefold('Stra\u00dfe'), str_normalize('\u00c4','NFKD_CF_STRIP'), '\u00e9'='e' COLLATE UTF_CI_AI") == "strasse|a|1"
    if "pblob" in project:
        assert sql(command, """SELECT typeof(pblob_pack('[1,2]')),
            json_extract(pblob_unpack(pblob_pack('[1,2]','<f4')),'$[1]')=2""") == "blob|1"
    if "regexpmatches" in project:
        assert sql(command, "SELECT regexp_matches('[0-9]+','a12b3'),regexpi_matches('a+','aA b a')") == '["12","3"]|["aA","a"]'
    if stock:
        assert sql(command, "SELECT hex(uncompress(compress(x'cafe'))), rot13('alpha'), sum(value) FROM generate_series(1,3)") == "CAFE|nycun|6"
    if not shell:
        options = set(sql(command, "PRAGMA compile_options").splitlines())
        assert {"ENABLE_SESSION", "ENABLE_PREUPDATE_HOOK", "ENABLE_RBU", "ENABLE_API_ARMOR",
                "ENABLE_FTS5", "ENABLE_STAT4", "DQS=0", "MAX_ATTACHED=100", "MAX_EXPR_DEPTH=100"} <= options
        assert sql(command, "PRAGMA foreign_keys") == "1"
        assert sql(command, "PRAGMA trusted_schema") == "1"


def test_shared_client_rejects_competing_sqlite(build_root, tmp_path, monkeypatch):
    """Reject a different file even when it has the same SONAME and version."""
    env = {key: value for key, value in os.environ.items() if key not in SWITCHES}
    env["OUT_DIR"] = str(build_root)
    subprocess.run([HARNESS, "--preset", "bare"], env=env, cwd=tmp_path, check=True)
    prefix = build_root / "package"
    packaged = prefix / "lib/libsqlite3.so.0"
    other = tmp_path / "competing sqlite"
    other.mkdir()
    competing = other / packaged.name
    shutil.copyfile(packaged, competing)
    monkeypatch.setenv("LD_LIBRARY_PATH", str(other), prepend=os.pathsep)
    with pytest.raises(AssertionError, match=r"libsqlite3\.so\.0 resolved to") as error:
        clients(prefix, tmp_path)
    assert str(competing.resolve()) in str(error.value)
    assert str(packaged.resolve()) in str(error.value)


@pytest.mark.parametrize(("preset", "overrides", "icu", "stock", "project"), [
    pytest.param("bare", {}, False, False, set(), id="bare"),
    pytest.param("bare-icu", {}, True, False, set(), id="bare-icu"),
    pytest.param("bare-icu-ext", {}, True, True, set(), id="bare-icu-ext"),
    pytest.param("full", {}, True, True, ALL_PROJECT, id="full"),
    pytest.param("full", {"SQLITE_ENABLE_VEC1": "0"}, True, True, ALL_PROJECT - {"vec1"}, id="no-vec1"),
    pytest.param("full", {"SQLITE_ENABLE_ICUEX": "0"}, True, True, ALL_PROJECT - {"icuex"}, id="no-icuex"),
    pytest.param("full", {"SQLITE_ENABLE_PBLOB": "0"}, True, True, ALL_PROJECT - {"pblob"}, id="no-pblob"),
    pytest.param("full", {"SQLITE_ENABLE_REGEXPMATCHES": "0"}, True, True, ALL_PROJECT - {"regexpmatches"}, id="no-regexpmatches"),
    pytest.param("full", {"SQLITE_ENABLE_INFOSCHEMA": "0", "SQLITE_ENABLE_ENVIRON": "1"}, True, True, ALL_PROJECT - {"infoschema"}, id="no-infoschema"),
    pytest.param("full", {"SQLITE_EXTRA": "0", "SQLITE_ENABLE_REGEXPMATCHES": "0"},
                 True, False, {"icuex", "pblob", "infoschema", "vec1"}, id="project-only"),
    pytest.param("bare", VEC1_ONLY, False, False, {"vec1"}, id="vec1-only"),
    pytest.param("bare", dict(VEC1_ONLY, VEC1_AVX2="0"), False, False, {"vec1"}, id="vec1-scalar"),
    pytest.param("bare", {"USE_EXTRAS": "1", "SQLITE_ENABLE_ICUEX": "0", "SQLITE_ENABLE_PBLOB": "0",
                          "SQLITE_ENABLE_REGEXPMATCHES": "0", "SQLITE_ENABLE_VEC1": "0"},
                 False, False, {"infoschema"}, id="infoschema-only"),
    pytest.param("bare", dict(VEC1_ONLY, SQLITE_ENABLE_INFOSCHEMA="1", SQLITE_ENABLE_VEC1="0",
                              SQLITE_ENABLE_ENVIRON="1"), False, False, {"infoschema"}, id="environ"),
])
def test_distribution(build_root, tmp_path, preset, overrides, icu, stock, project, pytestconfig):
    env = {key: value for key, value in os.environ.items() if key not in SWITCHES}
    env.update(overrides, OUT_DIR=str(build_root))
    infoschema_source = build_root / "cache/SQLiteInfoSchema/src/infoschema.c"
    was_cached = infoschema_source.is_file()
    subprocess.run([HARNESS, "--preset", preset], cwd=tmp_path, env=env, check=True)
    inputs = (build_root / "build/build-inputs.txt").read_text().splitlines()
    assert "-DSQLITE_TRUSTED_SCHEMA=1" in inputs
    assert infoschema_source.is_file() == (was_cached or "infoschema" in project)

    # Copy only the redistributable prefix and validate its symlinks and .pc.
    prefix = tmp_path / "relocated"
    shutil.copytree(build_root / "package", prefix, symlinks=True)
    assert {f.name for f in (prefix / "bin").iterdir()} == {"sqlite3"}
    assert {f.name for f in (prefix / "include").iterdir()} >= {"sqlite3.h", "sqlite3ext.h", "sqlite3session.h"}
    library = prefix / "lib/libsqlite3.so"
    assert library.resolve() == (prefix / "lib/libsqlite3.so.0").resolve()
    assert "Library soname: [libsqlite3.so.0]" in output(["readelf", "-d", library])
    assert not list((prefix / "lib").glob("libicu*")) and not list((prefix / "lib").glob("libz.*"))

    shell = [prefix / "bin/sqlite3", "-batch", "-init", "/dev/null", ":memory:"]
    members = output(["ar", "t", prefix / "lib/libsqlite3.a"]).splitlines()
    objects = [name for name in members if name.startswith("vec1-")]
    rules = HARNESS.parent / "tool/vec1.mk"
    if "vec1" in project:
        target = output([env.get("CC", "gcc"), "-dumpmachine"]).split("-")[0]
        dual = target in {"x86_64", "i386", "i486", "i586", "i686"} and overrides.get("VEC1_AVX2") != "0"
        assert objects == (["vec1-dispatch.o", "vec1-avx2.o"] if dual else ["vec1-only.o"])
        check_static_rules(inputs, [(rules, "VEC1_OBJS=" + " ".join(objects))])
        if not dual:
            assert "(Scalar," in sql(shell, "SELECT vec1_info()")
        assert "vec1HasAvx2" not in (build_root / "build/sqlite3.c").read_text()
    else:
        assert not objects
        check_static_rules(inputs, [])
        assert not any(line.startswith("VEC1_OBJS=") or line.endswith(str(rules)) for line in inputs)
    environ = "infoschema" in project and overrides.get("SQLITE_ENABLE_ENVIRON") == "1"
    assert ("-DSQLITE_ENABLE_ENVIRON" in inputs) == environ
    check_connection(shell, icu, stock, project, shell=True, environ=environ)
    for command in clients(prefix, tmp_path, check_deployment=pytestconfig.getoption("--check-deployment")):
        check_connection(command, icu, stock, project, environ=environ)
    if preset == "full" and not overrides:
        verify_cached_rebuild(build_root, tmp_path, env)


def check_loader_error(prefix, tmp_path, cli):
    """The loadable path forwards the diagnostic. The core path releases it."""
    source = tmp_path / "diagnostic.c"
    source.write_text(r'''
#include <sqlite3ext.h> /* Use the public extension API. */
SQLITE_EXTENSION_INIT1
int sqlite3_diagnostic_init( /* entry point */
    sqlite3 *conn, char **errOut, const sqlite3_api_routines *api
){
    SQLITE_EXTENSION_INIT2(api);
    *errOut = sqlite3_mprintf("custom diagnostic");
    return SQLITE_ERROR;
}
''')
    tcl = shutil.which("tclsh") or prefix / "build/jimsh"
    patcher = HARNESS.parent / "tool/patch_sqlite_misc_autoext.tcl"
    subprocess.run([tcl, patcher, source.name], cwd=tmp_path, check=True)
    compiler = [os.environ.get("CC", "gcc"), "-I", prefix / "include"]
    module = tmp_path / "diagnostic.so"
    subprocess.run([*compiler, "-shared", "-fPIC", source, "-o", module], check=True)
    result = subprocess.run([*cli, f'.load "{module}" sqlite3_diagnostic_init'],
                            text=True, capture_output=True)
    assert result.returncode != 0 and "custom diagnostic" in result.stderr, result

    main = tmp_path / "error_check.c"
    main.write_text(r'''
#include "sqlite3.h"
int sqlite3DiagnosticInit(sqlite3 *);
int main(void){
    sqlite3 *db = 0;
    if (sqlite3_open(":memory:", &db) != SQLITE_OK) return 1;
    sqlite3_int64 before = sqlite3_memory_used();
    int rc = sqlite3DiagnosticInit(db);
    int leaked = sqlite3_memory_used() != before;
    sqlite3_close(db);
    return rc != SQLITE_ERROR || leaked;
}
''')
    client = tmp_path / "error-check"
    subprocess.run([*compiler, "-DSQLITE_CORE", source, main, prefix / "lib/libsqlite3.so",
                    f"-Wl,-rpath,{prefix / 'lib'}", "-o", client], check=True)
    subprocess.run([client], check=True)


def test_drop_in_hook(build_root, tmp_path, pytestconfig):
    """Check both statement layouts through the CLI and both library clients."""
    harness = tmp_path / "harness with spaces"
    harness.mkdir()
    driver = harness / HARNESS.name
    shutil.copy2(HARNESS, driver)
    shutil.copytree(HARNESS.parent / "tool", harness / "tool")
    (harness / "dropin probe.c").write_text("""
#include "sqlite3ext.h"
SQLITE_EXTENSION_INIT1
#define EXAMPLE /* A comment may span
                   physical lines. */ int sqlite3GhostInit(sqlite3 *db){return 0;}
static void dropinProbe(sqlite3_context *ctx, int argc, sqlite3_value **argv){
    sqlite3_result_int(ctx, 42);
}
int sqlite3_dropin_init(sqlite3 *db, char **pzErrMsg, const sqlite3_api_routines *pApi){
    int rc = SQLITE_OK;
    if (db) SQLITE_EXTENSION_INIT2(pApi);
    if (!db) (void)pzErrMsg;
    rc = sqlite3_create_function(db, "conditional_probe", 0, SQLITE_UTF8, 0, dropinProbe, 0, 0);
    if (rc != SQLITE_OK) return rc;
    (void)pzErrMsg; rc = sqlite3_create_function(db, "dropin_probe", 0, SQLITE_UTF8, 0, dropinProbe, 0, 0);
    return rc;
}
""")
    hook = harness / "sqlite_ext_dropin.sh"
    hook.write_text('add_source "$base/dropin probe.c" DROPIN\n')
    env = {key: value for key, value in os.environ.items() if key not in SWITCHES}
    # A switch owned by an absent hook must have no effect on the driver.
    env.update(OUT_DIR=str(build_root), SQLITE_ENABLE_ICUEX="unused")
    cli = [build_root / "bin/sqlite3", "-batch", "-init", "/dev/null", ":memory:"]
    present = "SELECT EXISTS(SELECT 1 FROM pragma_function_list WHERE name='dropin_probe')"

    subprocess.run([driver, "--preset", "full"], env=env, check=True)
    commands = clients(build_root, tmp_path, check_deployment=pytestconfig.getoption("--check-deployment"))
    for command in [cli, *commands]:
        assert sql(command, "SELECT dropin_probe(),conditional_probe()") == "42|42"
    check_loader_error(build_root, tmp_path, cli)
    subprocess.run([driver, "--preset", "full"], env=dict(env, USE_EXTRAS="0"), check=True)
    assert sql(cli, present) == "0"
    hook.unlink()
    subprocess.run([driver, "--preset", "full"], env=env, check=True)
    assert sql(cli, present) == "0"


def test_static_hooks(build_root, tmp_path, pytestconfig):
    """Two hooks own their prerequisites and link inputs without any Vec1 files."""
    harness = tmp_path / "static hooks"
    harness.mkdir()
    driver = harness / HARNESS.name
    shutil.copy2(HARNESS, driver)
    shutil.copytree(HARNESS.parent / "tool", harness / "tool",
                    ignore=shutil.ignore_patterns("*vec1*"))
    for name, value in (("alpha", 17), ("beta", 25)):
        (harness / f"{name}.c").write_text(f"""
#include "sqlite3.h"
static void probe(sqlite3_context *ctx, int argc, sqlite3_value **argv){{
    sqlite3_result_int(ctx, {value});
}}
int sqlite3{name.title()}Init(sqlite3 *db){{
    return sqlite3_create_function(db, "{name}_probe", 0, SQLITE_UTF8, 0, probe, 0, 0);
}}
""")
        (harness / f"sqlite_ext_{name}.sh").write_text(f"""
stage_{name}() {{ cp -- "$base/{name}.c" "$tsrc/"; }}
prepare_steps+=(stage_{name})
hook_inputs+=("$base/{name}.c")
macros+=({name.upper()})
separate_names+=({name}.c)
add_static_rules "$base/tool/{name}.mk" "{name.upper()}_OBJS={name}.o"
""")
        objects = f"$({name.upper()}_OBJS)"
        (harness / f"tool/{name}.mk").write_text(
            f"$(libsqlite3.LIB) $(libsqlite3.DLL) sqlite3$(T.exe): {objects}\n"
            f"$(libsqlite3.LIB) $(libsqlite3.DLL): private LIBOBJ += {objects}\n"
            f"sqlite3$(T.exe): private T.link += {objects}\n\n"
            f"{name}.o: tsrc/{name}.c sqlite3.h\n"
            "\t$(T.compile) -I. -fPIC -DSQLITE_CORE -c $< -o $@\n"
        )

    env = dict(os.environ, USE_EXTRAS="1", USE_ICU="0", SQLITE_EXTRA="0", OUT_DIR=str(build_root))
    subprocess.run([driver, "--preset", "bare"], env=env, check=True)
    prefix = build_root / "package"
    manifest = (build_root / "build/build-inputs.txt").read_text().splitlines()
    check_static_rules(manifest, [
        (harness / "tool/alpha.mk", "ALPHA_OBJS=alpha.o"),
        (harness / "tool/beta.mk", "BETA_OBJS=beta.o"),
    ])
    assert output(["ar", "t", prefix / "lib/libsqlite3.a"]).splitlines() == [
        "sqlite3.o", "alpha.o", "beta.o"
    ]
    shell = [prefix / "bin/sqlite3", "-batch", "-init", "/dev/null", ":memory:"]
    commands = clients(prefix, tmp_path, check_deployment=pytestconfig.getoption("--check-deployment"))
    for command in [shell, *commands]:
        assert sql(command, "SELECT alpha_probe(),beta_probe()") == "17|25"


def verify_cached_rebuild(root, tmp_path, env):
    """Exercise a warm offline build and a failure before publication."""
    commands = tmp_path / "commands"
    commands.mkdir()
    curl = commands / "curl"
    curl.write_text('#!/bin/sh\necho "unexpected network request" >&2\nexit 89\n')
    curl.chmod(0o755)
    env = dict(env, PATH=f"{commands}{os.pathsep}{env['PATH']}")
    manifest = root / "build/build-inputs.txt"
    ready = root / "build/tsrc/.extensions-ready"
    prepared = (manifest.stat().st_mtime_ns, ready.stat().st_mtime_ns)
    subprocess.run([HARNESS], env=env, cwd=tmp_path, check=True)
    assert (manifest.stat().st_mtime_ns, ready.stat().st_mtime_ns) == prepared
    published = (root / "package").resolve()
    install = commands / "install"
    env["REAL_INSTALL"] = shutil.which("install", path=env["PATH"])
    install.write_text('#!/bin/sh\nfor arg do case "$arg" in */libsqlite3.a) exit 73;; esac; done\nexec "$REAL_INSTALL" "$@"\n')
    install.chmod(0o755)
    failure = subprocess.run([HARNESS], env=env, cwd=tmp_path)
    assert failure.returncode == 73
    assert (root / "package").resolve() == published
    assert not list(root.glob(".work.*"))
    assert sql([root / "bin/sqlite3", "-batch", "-init", "/dev/null", ":memory:"], "SELECT str_casefold('ABC')") == "abc"


def test_plain_hook(build_root, tmp_path, pytestconfig):
    """Call a plain C function in both products, including after changing only a header."""
    harness = tmp_path / "local hooks"
    harness.mkdir()
    driver = harness / HARNESS.name
    shutil.copy2(HARNESS, driver)
    shutil.copytree(HARNESS.parent / "tool", harness / "tool")
    (harness / "helper.c").write_text(
        '#include "helper.h"\nint plain_value(void){return OFFSET + BONUS;}\n')
    (harness / "helper.h").write_text('#include <constants.inc>\nint plain_value(void);\n')
    header = harness / "constants.inc"
    header.write_text("#define OFFSET 40\n")
    (harness / "sqlite_ext_helper.sh").write_text(
        'add_plain_source "$base/helper.c"\nadd_header "$base/helper.h"\n'
        'add_header "$base/constants.inc"\nhook_defines+=("-DBONUS=$BONUS")\n')
    env = {key: value for key, value in os.environ.items() if key not in SWITCHES}
    env.update(OUT_DIR=str(build_root), USE_EXTRAS="1", BONUS="2")
    command = [driver, "--preset", "bare"]
    build = build_root / "build"
    ready = build / "tsrc/.extensions-ready"
    manifest = build / "build-inputs.txt"
    caller = tmp_path / "plain.c"
    caller.write_text('#include <stdio.h>\nint plain_value(void);\n'
                      'int main(void){printf("%d\\n",plain_value());return 0;}\n')

    def verify(value, *, mixed=False):
        subprocess.run(command, env=env, cwd=tmp_path, check=True)
        inputs = manifest.read_text().splitlines()
        files = [line for line in inputs if line.startswith("tsrc/")]
        expected = ["tsrc/misc_ext_init.c", "tsrc/demo.c"] if mixed else []
        assert files == [*expected, "tsrc/helper.c"]
        assert sum(line.startswith("-DSQLITE_EXTRA_AUTOEXT=") for line in inputs) == int(mixed)
        assert "-DSQLITE_ENABLE_HELPER" not in inputs
        assert f"{hashlib.sha256(header.read_bytes()).hexdigest()}  {header}" in inputs
        assert (build / "tsrc/misc_ext_init.c").exists() == mixed
        assert ready.is_file()
        prefix = tmp_path / f"package-{value}-{mixed}"
        shutil.copytree(build_root / "package", prefix, symlinks=True)
        pc_env = dict(env, PKG_CONFIG_PATH=str(prefix / "lib/pkgconfig"))
        private = shlex.split(output(["pkg-config", "--static", "--libs", "sqlite3"], pc_env))
        private.remove("-lsqlite3")
        for kind, library in (("shared", "libsqlite3.so"), ("static", "libsqlite3.a")):
            exe = tmp_path / kind
            subprocess.run([env.get("CC", "gcc"), caller, prefix / "lib" / library,
                            f"-Wl,-rpath,{prefix / 'lib'}", *private,
                            "-o", exe], check=True)
            assert output([exe]) == str(value)
        cli = [prefix / "bin/sqlite3", "-batch", "-init", "/dev/null", ":memory:"]
        for client in [cli, *clients(prefix, tmp_path, check_deployment=pytestconfig.getoption("--check-deployment"))]:
            assert sql(client, "SELECT sqlite_compileoption_used('EXTRA_AUTOEXT')") == str(int(mixed))
            if mixed:
                assert sql(client, "SELECT demo_value()") == str(value)

    verify(42)
    original = (manifest.stat().st_mtime_ns, ready.stat().st_mtime_ns)
    subprocess.run(command, env=env, cwd=tmp_path, check=True)
    assert (manifest.stat().st_mtime_ns, ready.stat().st_mtime_ns) == original
    (build / "tsrc/constants.inc").unlink()
    subprocess.run(command, env=env, cwd=tmp_path, check=True)
    assert (build / "tsrc/constants.inc").read_bytes() == header.read_bytes()
    header.write_text("#define OFFSET 41\n")
    verify(43)
    env["BONUS"] = "3"
    verify(44)
    # Register the guarded source after the plain source. It must appear first.
    (harness / "demo.c").write_text(r'''
#include "helper.h"
static void demoValue(sqlite3_context *ctx, int argc, sqlite3_value **argv){
    sqlite3_result_int(ctx, plain_value());
}
int sqlite3DemoInit(sqlite3 *db){
    return sqlite3_create_function(db, "demo_value", 0, SQLITE_UTF8, 0, demoValue, 0, 0);
}
''')
    hook = harness / "sqlite_ext_zdemo.sh"
    hook.write_text('add_source "$base/demo.c" DEMO\n')
    verify(44, mixed=True)
    hook.unlink()
    env["BONUS"] = "4"
    verify(45)
    published = (build_root / "package").resolve()
    (harness / "helper.h").write_text('#include "inc/constants.inc"\n')
    failed = subprocess.run(command, env=env, cwd=tmp_path, text=True, capture_output=True)
    assert failed.returncode and "constants.inc: declared header" in failed.stderr
    assert not ready.exists() and (build_root / "package").resolve() == published
