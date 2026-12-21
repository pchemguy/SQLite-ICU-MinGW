"""Optional native Vec1 integration checks using the existing source cache."""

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
    # The fragments validated by the adapter, without a download or compiler.
    src, dst = tmp_path / "upstream.c", tmp_path / "vec1.c"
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
    occupied = tmp_path / "vec1.c.0.tmp"
    occupied.write_text("keep")
    for _ in range(2):
        subprocess.run([tcl, wrapper, BASE / "tool/patch_sqlite_vec1.tcl", src, dst],
                       check=True, timeout=15)
        assert dst.read_text().count("int sqlite3Vec1Init(") == 1
        assert occupied.read_text() == "keep"
        assert list(tmp_path.glob("*.tmp")) == [occupied]


def test_static_build_boundaries():
    """The driver and wrapper must work even if the Vec1 hook is absent."""
    driver = (BASE / "sqlite_msbuild.bat").read_text()
    wrapper = (BASE / "tool/static_extra.msc").read_text()
    rules = (BASE / "tool/vec1.msc").read_text()
    assert "vec1" not in (driver + wrapper).lower()
    assert driver.count('/f "%SQLITE_MAKEFILE%" %STATIC_RULES%') == 2
    assert '!INCLUDE "$(TOP)\\Makefile.msc"' in wrapper
    assert "libsqlite3.lib $(SQLITE3DLL) $(SQLITE3EXE): $(STATIC_EXTRA)" in wrapper
    assert all(token not in rules for token in ("!INCLUDE", "!IF", "TLIBS", "VEC1_AVX2"))


def add_probe_hook(root):
    """Supply a second static extension through the public hook interface."""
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
cd /d "%TSRC%" || exit /b 1
copy /y "%~dp0alpha.c" alpha.c >nul || exit /b 1
"%TCLSH_CMD%" "%TOOLDIR%\patch_sqlite_misc_autoext.tcl" alpha.c || exit /b 1
set "OPT_XTRA=%OPT_XTRA% -DSQLITE_ENABLE_ALPHA"
set "STATIC_EXTRA=%STATIC_EXTRA% alpha.lo"
set STATIC_RULES=%STATIC_RULES% /f "%TOOLDIR%\alpha.msc"
exit /b 0
""")
    (root / "tool/alpha.msc").write_text(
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
    """Each selection uses an independent harness and build directory."""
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
               SQLITE_ENABLE_VEC1=enabled, VEC1_AVX2=dual,
               STATIC_EXTRA="stale.lo", STATIC_RULES="/f missing.msc")
    subprocess.run([env["COMSPEC"], "/d", "/c", "sqlite_msbuild.bat"], cwd=root,
                   check=True, env=env, timeout=300)
    cli = [out / "bin/sqlite3.exe", "-batch", "-init", "NUL", ":memory:"]
    exports = (out / "lib/import/sqlite3.def").read_text().split()
    assert ("sqlite3Vec1Init" in exports) == (enabled == "1")
    assert ("sqlite3AlphaInit" in exports) == alpha
    assert "sqlite3Vec1InitAVX2" not in exports
    lib = out / "lib/static/libsqlite3.lib"
    symbols = subprocess.check_output(["dumpbin", "/linkermember:2", lib], text=True)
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
