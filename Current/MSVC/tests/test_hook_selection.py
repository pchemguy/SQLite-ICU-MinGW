import os
from pathlib import Path
import shutil
import subprocess

import pytest


BASE = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(os.name != "nt", reason="executes Windows batch files")


def test_full_launcher_enables_all_project_extensions(tmp_path):
    launcher = "sqlite_msbuild_bare_icu_ext_extra.bat"
    shutil.copyfile(BASE / launcher, tmp_path / launcher)
    (tmp_path / "sqlite_msbuild.bat").write_text("@set SQLITE_ENABLE_\n")
    switches = {"SQLITE_ENABLE_" + p.stem.removeprefix("sqlite_ext_").upper(): "0"
                for p in BASE.glob("sqlite_ext_*.bat")}
    result = subprocess.run([os.environ["COMSPEC"], "/d", "/c", launcher], cwd=tmp_path,
                            env=dict(os.environ, **switches), capture_output=True, text=True, check=True)
    for key in switches:
        assert f"{key}=1" in result.stdout.splitlines()


@pytest.mark.parametrize("selected", ["0", "1"])
def test_project_only_dispatcher_follows_selected_sources(tmp_path, selected):
    if " " in str(tmp_path):
        pytest.skip("Project hook discovery requires a space-free build base")
    driver = tmp_path / "stage.bat"
    driver.write_bytes(b"@echo off\r\nsetlocal EnableDelayedExpansion\r\n"
                       b"set EXTRA_SRC=\r\nset OPT_XTRA=\r\ncall :EXTRA_SRC_THIRD || exit /b 1\r\n"
                       b"echo sources=[%EXTRA_SRC%]\r\necho options=[%OPT_XTRA%]\r\nexit /b 0\r\n"
                       + (BASE / "sqlite_msbuild.bat").read_bytes())
    (tmp_path / "sqlite_ext_demo.bat").write_text('@if "%SELECTED%"=="1" set "EXTRA_SRC=demo.c"\n@exit /b 0\n')
    (tmp_path / "misc_ext_init.c").touch()  # A leftover file is not a selected source.
    result = subprocess.run([os.environ["COMSPEC"], "/d", "/c", driver.name], cwd=tmp_path,
                            env=dict(os.environ, NO_COLOR="1", SQLITE_EXTRA="0", SELECTED=selected,
                                     TSRC=str(tmp_path)), capture_output=True, text=True, check=True)
    if selected == "1":
        assert "demo.c" in result.stdout and "misc_ext_init.c" in result.stdout
        assert "-DSQLITE_EXTRA_AUTOEXT=sqlite3ExtraAutoExtInit" in result.stdout
    else:
        assert "sources=[]" in result.stdout and "options=[]" in result.stdout
