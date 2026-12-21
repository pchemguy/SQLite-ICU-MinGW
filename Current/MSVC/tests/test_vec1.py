"""Optional native Vec1 integration checks using the existing source cache."""

import os
from pathlib import Path
import shutil
import subprocess

import pytest


BASE = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("existing", [False, True])
def test_reject_unrecognized_initializer(tmp_path, existing):
    jim = BASE / "out/build/jimsh0.exe"
    tcl = str(jim) if jim.is_file() else shutil.which("tclsh")
    if not tcl:
        pytest.skip("requires jimsh0.exe or tclsh")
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


@pytest.mark.skipif(os.name != "nt", reason="requires native Windows MSVC")
def test_native_vec1(tmp_path):
    """Reuse one working tree across dual, scalar and disabled builds."""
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
    out = root / "out"
    (root / "probe.c").write_text(r"""
#include "sqlite3.h"
#include <stdio.h>
int main(void){
  int i;
  for(i=0; i<2; ++i){
    sqlite3 *db = 0;
    sqlite3_stmt *s = 0;
    if(sqlite3_open(":memory:", &db)) return 1;
    if(sqlite3_prepare_v2(db, "SELECT vec1_info()", -1, &s, 0)) return 2;
    if(sqlite3_step(s)!=SQLITE_ROW) return 3;
    puts((const char*)sqlite3_column_text(s, 0));
    sqlite3_finalize(s);
    sqlite3_close(db);
    sqlite3_reset_auto_extension();
  }
  return 0;
}
""")
    for enabled, dual in (("1", "1"), ("1", "0"), ("0", "0")):
        env = dict(os.environ, USE_ICU="0", USE_ZLIB="0", USE_EXTRAS="1", SQLITE_EXTRA="0",
                   SQLITE_ENABLE_VEC1=enabled, VEC1_AVX2=dual)
        subprocess.run([env["COMSPEC"], "/d", "/c", "sqlite_msbuild.bat"], cwd=root,
                       check=True, env=env, timeout=300)
        cli = [out / "bin/sqlite3.exe", "-batch", "-init", "NUL", ":memory:"]
        exports = (out / "lib/import/sqlite3.def").read_text().split()
        assert ("sqlite3Vec1Init" in exports) == (enabled == "1")
        assert "sqlite3Vec1InitAVX2" not in exports
        lib = out / "lib/static/libsqlite3.lib"
        symbols = subprocess.check_output(["dumpbin", "/linkermember:2", lib], text=True)
        assert ("sqlite3Vec1InitAVX2" in symbols) == (dual == "1")
        query = "SELECT count(*) FROM pragma_module_list WHERE name='vec1'"
        assert subprocess.check_output([*cli, query], text=True).strip() == enabled
        if enabled == "0":
            continue
        info = subprocess.check_output([*cli, "SELECT vec1_info()"], text=True).strip()
        assert "(Scalar," in info or (dual == "1" and "(AVX2," in info)
        for kind, library in (("static", lib), ("dll", out / "lib/import/sqlite3.lib")):
            exe = out / "bin" / f"{kind}.exe"
            subprocess.run(["cl", "/nologo", "/MT", "/Iout\\include", "probe.c", library,
                            f"/Fe{exe}"], cwd=root, env=env, check=True)
            assert subprocess.check_output([exe], text=True).splitlines() == [info, info]
