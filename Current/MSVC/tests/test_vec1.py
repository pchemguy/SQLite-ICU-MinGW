"""Portable staging and driver checks, plus native builds using the SQLite ZIP cache."""

import os
from pathlib import Path
import shutil
import subprocess

import pytest


BASE = Path(__file__).resolve().parents[1]


@pytest.fixture
def tcl():
    jim = BASE / "out/build/jimsh0.exe"
    interpreter = str(jim) if jim.is_file() else shutil.which("tclsh")
    if not interpreter:
        pytest.skip("requires jimsh0.exe or tclsh")
    return interpreter


@pytest.mark.parametrize("existing", [False, True])
def test_reject_unrecognized_initializer(tmp_path, tcl, existing):
    src, dst = tmp_path / "upstream.c", tmp_path / "vec1.c"
    src.write_text("/* unsupported snapshot */\n")
    if existing:
        dst.write_text("previous\n")
    result = subprocess.run([tcl, BASE / "tool/patch_sqlite_vec1.tcl", src, dst],
                            text=True, capture_output=True)
    assert result.returncode != 0 and "Unsupported Vec1 initializer" in result.stderr
    if existing:
        assert dst.read_text() == "previous\n"
    else:
        assert not dst.exists()


def test_stage_without_pid(tmp_path, tcl):
    """MSVC's Jim exposes a pid wrapper without an underlying command."""
    wrapper = tmp_path / "bootstrap.tcl"
    wrapper.write_text("""
proc pid {} {error {no previous command: "pid"}}
set adapter [lindex $argv 0]
set argv [lrange $argv 1 end]
set argc [llength $argv]
source $adapter
""")
    src, dst = tmp_path / "upstream.c", tmp_path / "vec1.c"
    write_vec1_source(src)
    occupied = tmp_path / "vec1.c.0.tmp"
    occupied.write_text("keep")
    for _ in range(2):
        subprocess.run([tcl, wrapper, BASE / "tool/patch_sqlite_vec1.tcl", src, dst],
                       check=True, timeout=15)
        assert dst.read_text().count("int sqlite3Vec1Init(") == 1
        assert occupied.read_text() == "keep"
        assert list(tmp_path.glob("*.tmp")) == [occupied]


def write_vec1_source(src):
    """Write the source fragments the adapter validates, without a download or compiler."""
    src.write_text("""
int ecx = regs[2];
return __builtin_cpu_supports("avx2");
#  define initExtension initMultiExtension
#if !defined(VEC1SIMD) || VEC1SIMD==SCALAR
#ifndef VEC1_STATIC
SQLITE_EXTENSION_INIT1
#endif
#ifdef _WIN32
__declspec(dllexport)
#endif
int sqlite3_extension_init(sqlite3 *db, char **pzErrMsg, const sqlite3_api_routines *pApi){
#ifdef SQLITE_EXTENSION_INIT2
  SQLITE_EXTENSION_INIT2(pApi);
#endif
  return initExtension(db, pzErrMsg, pApi);
}
#ifdef VEC1_STATIC
int sqlite3_vec1_extra_init(const char *z){
  UNUSED_PARAMETER(z);
  sqlite3_auto_extension((void(*)(void))initExtension);
  return SQLITE_OK;
}
#endif
#endif /* !defined(VEC1SIMD) || VEC1SIMD==SCALAR */
""")


def test_static_build_boundaries():
    """The driver checks the dispatcher flag and passes fragments to both NMake calls."""
    driver = (BASE / "sqlite_msbuild.bat").read_text()
    assert "vec1" not in driver.lower()
    assignments = [line for line in driver.splitlines() if 'set "SQLITE_MAKEFILE=' in line]
    assert assignments == [r'set "SQLITE_MAKEFILE=%SQLITEDIR%\Makefile.msc"']
    assert 'set "STATIC_EXTRA="' in driver
    assert 'set "STATIC_RULES="' in driver
    assert 'if defined STATIC_EXTRA (set "NEED_DISPATCHER=1")' in driver

    build = driver.split("\n:SQLITE_BUILD\n", 1)[1].split("\n:SQLITE_EXPORTS\n", 1)[0]
    assert "STATIC_EXTRA" not in build and "TLIBS" not in build
    before, after = build.replace("^\n", "").split("call :SQLITE_EXPORTS")

    def nmake_command(stage):
        command, = (line for line in stage.splitlines() if line.startswith("nmake "))
        return " ".join(command.split())

    inputs = '/f "%SQLITE_MAKEFILE%" %STATIC_RULES%'
    assert nmake_command(before).endswith(f"{inputs} sqlite3.def")
    assert nmake_command(after).endswith(f"{inputs} %*")


def test_vec1_hook_link_inputs():
    """One selection supplies the fragment's prerequisites and the hook's link inputs."""
    hook = (BASE / "sqlite_ext_vec1.bat").read_text()
    assert 'set "VEC1_OBJS=vec1-dispatch.lo vec1-avx2.lo"' in hook
    assert 'set "VEC1_OBJS=vec1-only.lo"' in hook
    assert 'set "STATIC_EXTRA=1"' in hook
    assert hook.count('set "TLIBS=%TLIBS% %VEC1_OBJS%"') == 1
    assert r'set STATIC_RULES=%STATIC_RULES% /f "%TOOLDIR%\vec1.msc"' in hook


def test_vec1_object_rules():
    """Add the selected objects as prerequisites while retaining SQLite's recipes."""
    lines = (BASE / "tool/vec1.msc").read_text().splitlines()
    rules = [line for line in lines if line and not line.startswith("#")]
    targets = {line for line in rules if not line[0].isspace() and ":" in line}
    dependency = "libsqlite3.lib $(SQLITE3DLL) $(SQLITE3EXE): $(VEC1_OBJS)"
    assert targets == {dependency} | {
        rf"vec1-{mode}.lo: tsrc\vec1.c $(SQLITE3H)" for mode in ("only", "dispatch", "avx2")
    }
    assert sum(line.startswith("\t$(LTCOMPILE)") for line in rules) == 3
    forbidden = ("!INCLUDE", "!IF", "TLIBS", "STATIC_EXTRA", "VEC1_AVX2")
    assert all(token not in line for line in rules for token in forbidden)


@pytest.mark.skipif(os.name != "nt", reason="requires Windows CMD")
@pytest.mark.parametrize(("enabled", "dual", "objects"), [
    pytest.param("1", None, "vec1-dispatch.lo vec1-avx2.lo", id="x64-default"),
    pytest.param("1", "0", "vec1-only.lo", id="scalar"),
    pytest.param("0", None, "", id="disabled"),
])
def test_native_vec1_hook(tmp_path, tcl, enabled, dual, objects):
    """Run the real hook in CMD with inherited link inputs and an earlier fragment."""
    src = tmp_path / "ext/vec1/vec1.c"
    src.parent.mkdir(parents=True)
    write_vec1_source(src)
    hook = BASE / "sqlite_ext_vec1.bat"
    fragment = BASE / "tool/vec1.msc"
    env = dict(os.environ, TSRC=str(tmp_path), SQLITEDIR=str(tmp_path), TCLSH_CMD=tcl,
               TOOLDIR=str(BASE / "tool"), VSCMD_ARG_TGT_ARCH="x64", SQLITE_ENABLE_VEC1=enabled,
               TLIBS="inherited.obj math.lib", STATIC_RULES='/f "common.msc"')
    for key in ("VEC1_AVX2", "VEC1_OBJS", "STATIC_EXTRA"):
        env.pop(key, None)
    if dual is not None:
        env["VEC1_AVX2"] = dual
    (tmp_path / "run.bat").write_text(
        f'@echo off\ncall "{hook}" || exit /b 1\n'
        'echo flag=[%STATIC_EXTRA%]\necho objects=[%VEC1_OBJS%]\n'
        'echo inputs=[%TLIBS%]\necho rules=[%STATIC_RULES%]\n'
    )
    result = subprocess.run([env["COMSPEC"], "/d", "/v:on", "/c", "run.bat"], cwd=tmp_path,
                            env=env, check=True, capture_output=True, text=True, timeout=30)
    output = result.stdout.splitlines()
    assert ("flag=[1]" if objects else "flag=[]") in output
    assert f"objects=[{objects}]" in output
    inputs = env["TLIBS"] + (" " + objects if objects else "")
    rules = env["STATIC_RULES"] + (f' /f "{fragment}"' if objects else "")
    assert f"inputs=[{inputs}]" in output
    assert f"rules=[{rules}]" in output
    assert (tmp_path / "misc_ext_init.c").exists() == bool(objects)


def add_probe_hook(root):
    """Register an independent hook with its own link input and target dependencies."""
    (root / "alpha.c").write_text(r"""
#include "sqlite3.h"
static void probe(sqlite3_context *ctx, int argc, sqlite3_value **argv){
    sqlite3_result_int(ctx, 42);
}
int sqlite3AlphaInit(sqlite3 *db){
    return sqlite3_create_function(db, "alpha_probe", 0, SQLITE_UTF8, 0, probe, 0, 0);
}
""")
    (root / "sqlite_ext_alpha.bat").write_text(r"""@echo off
if "%SQLITE_ENABLE_ALPHA%"=="0" exit /b 0
cd /d "%TSRC%" || exit /b 1
copy /y "%~dp0alpha.c" alpha.c >nul || exit /b 1
"%TCLSH_CMD%" "%TOOLDIR%\patch_sqlite_misc_autoext.tcl" alpha.c
if not "%ERRORLEVEL%"=="0" (
    echo %ERROR% Register alpha failed. "%~nx0" ran "%TCLSH_CMD%" "%TOOLDIR%\patch_sqlite_misc_autoext.tcl" with exit code %ERRORLEVEL%. 1>&2
    exit /b %ERRORLEVEL%
)
set "OPT_XTRA=%OPT_XTRA% -DSQLITE_ENABLE_ALPHA"
set "STATIC_EXTRA=1"
set "TLIBS=%TLIBS% alpha.lo"
set STATIC_RULES=%STATIC_RULES% /f "%TOOLDIR%\alpha.msc"
exit /b 0
""")
    (root / "tool/alpha.msc").write_text(
        "libsqlite3.lib $(SQLITE3DLL) $(SQLITE3EXE): alpha.lo\n\n"
        "alpha.lo: tsrc\\alpha.c $(SQLITE3H)\n"
        "\t$(LTCOMPILE) $(CORE_CCONV_OPTS) -DSQLITE_CORE -c tsrc\\alpha.c\n"
    )


@pytest.mark.skipif(os.name != "nt", reason="requires native Windows MSVC")
@pytest.mark.parametrize(("enabled", "dual", "alpha"), [
    pytest.param("1", "1", True, id="two-hooks"),
    pytest.param("1", "0", False, id="scalar"),
    pytest.param("0", "0", False, id="disabled"),
    pytest.param("0", "0", True, id="without-vec1-hook"),
])
def test_native_vec1(tmp_path, enabled, dual, alpha):
    """Build from scratch and verify selected objects, inherited inputs and linked clients."""
    archive = BASE / "out/cache/sqlite.zip"
    if not archive.is_file() or not all(shutil.which(t) for t in ("cl", "nmake", "dumpbin")):
        pytest.skip("requires the SQLite ZIP cache and an initialized MSVC prompt")
    if " " in str(tmp_path):
        pytest.skip("provide a space-free --basetemp for upstream NMake")
    root = tmp_path / "harness"
    cache = root / "out/cache"
    cache.mkdir(parents=True)
    shutil.copy2(archive, cache)
    for name in ("sqlite_msbuild.bat", "msbuild.bat", "download_file.bat",
                 "extract_archive.bat", "sqlite_ext_vec1.bat"):
        shutil.copy2(BASE / name, root)
    shutil.copytree(BASE / "tool", root / "tool")
    if alpha:
        add_probe_hook(root)
        if enabled == "0":
            (root / "sqlite_ext_vec1.bat").unlink()
            (root / "tool/vec1.msc").unlink()
    out = root / "out"
    (root / "probe.c").write_text(r"""
#include "sqlite3.h"
#include <stdio.h>
int main(int argc, char **argv){
  int i;
  if(argc!=2) return 4;
  for(i=0; i<2; ++i){
    sqlite3 *db = 0;
    sqlite3_stmt *s = 0;
    if(sqlite3_open(":memory:", &db)) return 1;
    if(sqlite3_prepare_v2(db, argv[1], -1, &s, 0)) return 2;
    if(sqlite3_step(s)!=SQLITE_ROW) return 3;
    puts((const char*)sqlite3_column_text(s, 0));
    sqlite3_finalize(s);
    sqlite3_close(db);
    sqlite3_reset_auto_extension();
  }
  return 0;
}
""")
    env = dict(os.environ, USE_ICU="0", USE_ZLIB="0", USE_EXTRAS="1", SQLITE_EXTRA="0",
               SQLITE_ENABLE_VEC1=enabled, VEC1_AVX2=dual, SQLITE_ENABLE_ALPHA="1",
               STATIC_EXTRA="1", STATIC_RULES="/f missing.msc", VEC1_OBJS="stale.lo")
    env.pop("TLIBS", None)
    if alpha:
        # A caller-supplied object must survive when hooks append their own.
        (root / "inherited.c").write_text("int tlibsMarker(void) { return 1; }\n")
        subprocess.run(["cl", "/nologo", "/MT", "/c", "inherited.c"], cwd=root,
                       check=True, env=env, timeout=60)
        env["TLIBS"] = str(root / "inherited.obj")
    subprocess.run([env["COMSPEC"], "/d", "/c", "sqlite_msbuild.bat"], cwd=root,
                   check=True, env=env, timeout=300)
    objects = {p.name for p in (out / "build").glob("vec1-*.lo")}
    expected_objects = set()
    if enabled == "1":
        expected_objects = {"vec1-dispatch.lo", "vec1-avx2.lo"} if dual == "1" else {"vec1-only.lo"}
    assert objects == expected_objects
    assert (out / "build/alpha.lo").is_file() == alpha
    cli = [out / "bin/sqlite3.exe", "-batch", "-init", "NUL", ":memory:"]
    exports = (out / "lib/import/sqlite3.def").read_text().split()
    assert ("sqlite3Vec1Init" in exports) == (enabled == "1")
    assert ("sqlite3AlphaInit" in exports) == alpha
    assert "sqlite3Vec1InitAVX2" not in exports
    lib = out / "lib/static/libsqlite3.lib"
    symbols = subprocess.check_output(["dumpbin", "/linkermember:2", lib], text=True)
    assert ("tlibsMarker" in symbols) == alpha
    assert ("sqlite3Vec1InitAVX2" in symbols) == (dual == "1")
    expected = {"SELECT count(*) FROM pragma_module_list WHERE name='vec1'": enabled}
    if enabled == "1":
        info = subprocess.check_output([*cli, "SELECT vec1_info()"], text=True).strip()
        assert "(Scalar," in info or (dual == "1" and "(AVX2," in info)
        expected["SELECT vec1_info()"] = info
    if alpha:
        expected["SELECT alpha_probe()"] = "42"
    for query, value in expected.items():
        assert subprocess.check_output([*cli, query], text=True).strip() == value
    for kind, library in (("static", lib), ("dll", out / "lib/import/sqlite3.lib")):
        exe = out / "bin" / f"{kind}.exe"
        subprocess.run(["cl", "/nologo", "/MT", "/Iout\\include", "probe.c", library,
                        f"/Fe{exe}"], cwd=root, env=env, check=True)
        for query, value in expected.items():
            assert subprocess.check_output([exe, query], text=True).splitlines() == [value, value]
