"""Opt-in native builds for plain C hooks with and without SQLite initializers."""

import os
from pathlib import Path
import re
import shutil
import subprocess

import pytest


BASE = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(
    os.name != "nt" or os.environ.get("SQLITE_TEST_PLAIN_BUILD") != "1",
    reason="set SQLITE_TEST_PLAIN_BUILD=1 in an MSVC developer prompt",
)


@pytest.mark.parametrize("mode", ["plain", "guarded", "stock", "vec1"])
def test_native_plain(tmp_path, mode):
    """Run both NMake passes and exercise the packaged CLI, DLL and static library."""
    assert " " not in str(tmp_path), "select a space-free --basetemp"
    root = tmp_path / "harness"
    out = root / "out"
    cache = out / "cache"
    cache.mkdir(parents=True)
    shutil.copy2(BASE / "out/cache/sqlite.zip", cache)
    if mode == "stock":
        shutil.copy2(BASE / "out/cache/zlib.tar.gz", cache)
    for name in ("sqlite_msbuild.bat", "msbuild.bat", "download_file.bat", "extract_archive.bat"):
        shutil.copy2(BASE / name, root)
    shutil.copytree(BASE / "tool", root / "tool")
    if mode == "vec1":
        shutil.copy2(BASE / "sqlite_ext_vec1.bat", root)
    (root / "value.inc").write_text("#define PLAIN_VALUE 42\n")
    (root / "helper.h").write_text('#include "value.inc"\nint plain_value(void);\n')
    (root / "helper.c").write_text('#include "helper.h"\nint plain_value(void){return PLAIN_VALUE;}\n')
    (root / "demo.c").write_text(r'''
#include "helper.h"
static void demoValue(sqlite3_context *ctx, int n, sqlite3_value **argv){
    sqlite3_result_int(ctx, plain_value());
}
int sqlite3DemoInit(sqlite3 *db){
    return sqlite3_create_function(db, "demo_value", 0, SQLITE_UTF8, 0, demoValue, 0, 0);
}
''')
    (root / "sqlite_ext_helper.bat").write_text(
        '@echo off\ncall "%TOOLDIR%\\stage_sources.bat" "%~nx0" --plain "%~dp0helper.c" '
        '--header "%~dp0helper.h" --header "%~dp0value.inc"'
        + (' DEMO "%~dp0demo.c"' if mode == "guarded" else "")
        + '\nexit /b %ERRORLEVEL%\n'
    )
    env = dict(os.environ, USE_ICU="0", USE_ZLIB="0", USE_EXTRAS="1", SQLITE_EXTRA=str(int(mode == "stock")),
               SQLITE_ENABLE_VEC1="1", VEC1_AVX2="0", STAGED_NAMES='"helper.c"')
    env.pop("TLIBS", None)
    subprocess.run([env["COMSPEC"], "/d", "/c", "sqlite_msbuild.bat"], cwd=root,
                   check=True, env=env, timeout=480)
    build = out / "build"
    generated = (build / "sqlite3.c").read_bytes()
    # Some Windows Jim builds preserve backslashes when extracting a file tail.
    sections = [path.replace(b"\\", b"/").rsplit(b"/", 1)[-1]
                for path in re.findall(rb"Begin EXTRA_SRC file (\S+)", generated)]
    assert sections.count(b"helper.c") == 1 and sections[-1] == b"helper.c"
    assert not {b"helper.h", b"value.inc", b"vec1.c"} & set(sections)
    assert sections.count(b"misc_ext_init.c") == int(mode != "plain")
    if mode == "guarded":
        assert sections == [b"misc_ext_init.c", b"demo.c", b"helper.c"]
    if mode == "stock":
        assert len(sections) == 17 and sections[-2] == b"misc_ext_init.c"
    registry = build / "tsrc/misc_ext_init.c"
    assert registry.exists() == (mode != "plain")
    if registry.exists():
        assert "helper" not in registry.read_text().lower()
    assert "plain_value" in (out / "lib/import/sqlite3.def").read_text().split()
    table = subprocess.check_output(["dumpbin", "/nologo", "/exports", out / "bin/sqlite3.dll"], text=True)
    assert re.search(r"(?m)^\s*\d+\s+\w+\s+\w+\s+plain_value(?:\s|$)", table), table
    query = {
        "plain": "SELECT 1-sqlite_compileoption_used('EXTRA_AUTOEXT')",
        "guarded": "SELECT demo_value()=42",
        "stock": "SELECT rot13('alpha')='nycun'",
        "vec1": "SELECT vec1_cos_distance(vec1_from_json('[1,0]'),vec1_from_json('[0,1]'))=1",
    }[mode]
    cli = [out / "bin/sqlite3.exe", "-batch", "-init", "NUL", ":memory:"]
    assert subprocess.check_output([*cli, query], text=True).strip() == "1"
    (root / "caller.c").write_text(r'''
#include "sqlite3.h"
int plain_value(void);
int main(int argc, char **argv){
    if(argc != 2 || plain_value() != 42) return 1;
    for(int i=0; i<2; i++){
        sqlite3 *db = 0;
        sqlite3_stmt *s = 0;
        if(sqlite3_open(":memory:", &db)) return 2;
        if(sqlite3_prepare_v2(db, argv[1], -1, &s, 0)) return 3;
        if(sqlite3_step(s)!=SQLITE_ROW || sqlite3_column_int(s, 0)!=1) return 4;
        if(sqlite3_finalize(s) || sqlite3_close(db)) return 5;
    }
    return 0;
}
''')
    for kind, library in (("import", "sqlite3.lib"), ("static", "libsqlite3.lib")):
        exe = out / "bin" / f"probe-{kind}.exe"
        inputs = [out / "lib" / kind / library]
        if kind == "static" and mode == "stock":
            inputs.append(out / "sqlite/compat/zlib/zlib.lib")
        subprocess.run(["cl", "/nologo", "/MT", "/Iout\\include", "caller.c", *inputs, f"/Fe{exe}"],
                       check=True, cwd=root, env=env, timeout=60)
        subprocess.run([exe, query], check=True, timeout=30)
