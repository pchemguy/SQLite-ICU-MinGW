import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest


BASE = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(os.name != "nt", reason="executes Windows batch files")


def test_full_launcher_enables_all_project_extensions(tmp_path):
    launcher = "sqlite_msbuild_bare_icu_ext_extra.bat"
    shutil.copyfile(BASE / launcher, tmp_path / launcher)
    (tmp_path / "sqlite_msbuild.bat").write_text("@set SQLITE_ENABLE_\n")
    switches = {"SQLITE_ENABLE_" + p.stem.removeprefix("sqlite_ext_").upper(): "0"
                for p in BASE.glob("sqlite_ext_*.bat")}
    switches["SQLITE_ENABLE_ENVIRON"] = "0"
    result = subprocess.run([os.environ["COMSPEC"], "/d", "/c", launcher], cwd=tmp_path,
                            env=dict(os.environ, **switches), capture_output=True, text=True, check=True)
    for key in switches:
        assert f"{key}=1" in result.stdout.splitlines()


def test_disabled_regexpmatches_reports_its_own_switch(tmp_path):
    """The disabled hook reports its own switch and exits before staging."""
    hook = "sqlite_ext_regexpmatches.bat"
    shutil.copyfile(BASE / hook, tmp_path / hook)
    env = dict(os.environ, NO_COLOR="1", CACHEDIR=str(tmp_path / "cache"),
               SQLITE_ENABLE_REGEXPMATCHES="0", SQLITE_ENABLE_ICUEX="1")
    result = subprocess.run([os.environ["COMSPEC"], "/d", "/v:on", "/c", hook],
                            cwd=tmp_path, env=env, capture_output=True, text=True, check=True)
    assert "RegexpMatches extension is disabled via SQLITE_ENABLE_REGEXPMATCHES=0" in result.stdout
    assert "SQLITE_ENABLE_ICUEX=0" not in result.stdout
    assert not (tmp_path / "cache").exists()


@pytest.mark.parametrize("setting", [None, "0", "1", "2"])
def test_infoschema_environment_flag(tmp_path, setting):
    # Run the actual hook with no-op downloads and staging commands.
    hook = "sqlite_ext_infoschema.bat"
    shutil.copyfile(BASE / hook, tmp_path / hook)
    (tmp_path / "download_file.bat").write_text("@exit /b 0\n")
    (tmp_path / "tool").mkdir()
    shutil.copyfile(BASE / "tool/stage_sources.bat", tmp_path / "tool/stage_sources.bat")
    for tool in ("copy_here", "patch_sqlite_misc_autoext", "bundle_extra_src"):
        (tmp_path / "tool" / f"{tool}.tcl").touch()
    (tmp_path / "run.bat").write_text(
        f"@echo off\ncall {hook} || exit /b 1\necho flags=%OPT_XTRA%\n"
    )
    env = dict(os.environ, NO_COLOR="1", CACHEDIR=str(tmp_path), TSRC=str(tmp_path),
               SQLITEDIR=str(tmp_path), TOOLDIR=str(tmp_path / "tool"), TCLSH_CMD=sys.executable,
               SQLITE_ENABLE_INFOSCHEMA="1", OPT_XTRA="-DKEEP")
    env.pop("SQLITE_ENABLE_ENVIRON", None)
    if setting is not None:
        env["SQLITE_ENABLE_ENVIRON"] = setting
    result = subprocess.run([os.environ["COMSPEC"], "/d", "/v:on", "/c", "run.bat"],
                            cwd=tmp_path, env=env, capture_output=True, text=True, check=True)
    expected = "flags=-DKEEP -DSQLITE_ENABLE_INFOSCHEMA"
    if setting == "1":
        expected += " -DSQLITE_ENABLE_ENVIRON"
    assert expected in result.stdout.splitlines()


@pytest.mark.parametrize("selected", ["0", "1"])
def test_project_only_dispatcher_precedes_selected_sources(tmp_path, selected):
    harness = tmp_path / "harness with spaces"
    harness.mkdir()
    driver = harness / "stage.bat"
    driver.write_bytes(b"@echo off\r\nsetlocal EnableDelayedExpansion\r\n"
                       b"set EXTRA_SRC=\r\nset OPT_XTRA=\r\ncall :EXTRA_SRC_THIRD || exit /b 1\r\n"
                       b"echo sources=[%EXTRA_SRC%]\r\necho options=[%OPT_XTRA%]\r\nexit /b 0\r\n"
                       + (BASE / "sqlite_msbuild.bat").read_bytes())
    (harness / "sqlite_ext_demo.bat").write_text('@if "%SELECTED%"=="1" set "EXTRA_SRC=demo.c"\n@exit /b 0\n')
    (tmp_path / "misc_ext_init.c").touch()  # A leftover file is not a selected source.
    result = subprocess.run([os.environ["COMSPEC"], "/d", "/c", driver.name], cwd=harness,
                            env=dict(os.environ, NO_COLOR="1", SQLITE_EXTRA="0", SELECTED=selected,
                                     TSRC=str(tmp_path)), capture_output=True, text=True, check=True)
    if selected == "1":
        sources = next(line for line in result.stdout.splitlines() if line.startswith("sources="))
        assert sources.index("misc_ext_init.c") < sources.index("demo.c")
        assert "-DSQLITE_EXTRA_AUTOEXT=sqlite3ExtraAutoExtInit" in result.stdout
    else:
        assert "sources=[]" in result.stdout and "options=[]" in result.stdout


@pytest.mark.parametrize("mode", ["plain", "mixed", "static"])
def test_plain_sources_do_not_request_a_dispatcher(tmp_path, mode):
    """Run the helper and driver together, including a nested local header."""
    jim = BASE / "out/build/jimsh0.exe"
    tcl = str(jim) if jim.is_file() else shutil.which("tclsh")
    if not tcl:
        pytest.skip("requires Jim or Tcl")
    target = tmp_path / "tsrc"
    target.mkdir()
    (tmp_path / "helper.c").write_text('#include "helper.h"\n')
    (tmp_path / "helper.h").write_text('#include "api.h"\n')
    (tmp_path / "api.h").write_text("int helper(void);\n")
    (tmp_path / "demo.c").write_text("int sqlite3DemoInit(sqlite3 *db){return 0;}\n")
    if mode == "plain":
        (target / "misc_ext_init.c").write_text("stale dispatcher\n")
    (tmp_path / "stage.bat").write_bytes(
        b"@echo off\r\nsetlocal EnableDelayedExpansion\r\n"
        b"call :BUILD_OPTIONS || exit /b 1\r\n"
        b"call :EXTRA_SRC_THIRD || exit /b 1\r\n"
        b"echo sources=[%EXTRA_SRC%]\r\necho options=[%OPT_XTRA%]\r\nexit /b 0\r\n"
        + (BASE / "sqlite_msbuild.bat").read_bytes()
    )
    (tmp_path / "sqlite_ext_demo.bat").write_text(
        ('@set "STATIC_EXTRA=1"\n' if mode == "static" else "")
        + 'call "%TOOLDIR%\\stage_sources.bat" "%~nx0" --plain "helper.c" '
        + '--header "helper.h" --header "api.h"'
        + (' DEMO "demo.c"' if mode == "mixed" else "")
        + '\nexit /b %ERRORLEVEL%\n'
    )
    result = subprocess.run(
        [os.environ["COMSPEC"], "/d", "/c", "stage.bat"], cwd=tmp_path,
        env=dict(os.environ, SQLITE_EXTRA="0", PLAIN_SRC="stale.c", TSRC=str(target),
                 TOOLDIR=str(BASE / "tool"), TCLSH_CMD=tcl, NO_COLOR="1"),
        capture_output=True, text=True, timeout=20, check=True,
    )
    sources = next(s for s in result.stdout.splitlines() if s.startswith("sources="))
    flags = next(s for s in result.stdout.splitlines() if s.startswith("options="))
    expected = {"plain": ["helper.c"], "mixed": ["misc_ext_init.c", "demo.c", "helper.c"],
                "static": ["misc_ext_init.c", "helper.c"]}[mode]
    assert sources.split('""')[1::2] == [str(target / name) for name in expected]
    assert flags.count("-DSQLITE_EXTRA_AUTOEXT=") == (mode != "plain")
    assert flags.count("-DSQLITE_ENABLE_DEMO") == (mode == "mixed")
    assert "--plain" not in flags and "--header" not in flags
    assert "int helper(void);" in (target / "helper.c").read_text()
    owners = (target / ".extension-owners").read_text()
    assert all(name in owners for name in ("helper.c", "helper.h", "api.h"))
    if mode == "plain":
        assert (target / "misc_ext_init.c").read_text() == "stale dispatcher\n"
    if mode == "mixed":
        registry = (target / "misc_ext_init.c").read_text()
        assert registry.count("rc = sqlite3") == 1 and "sqlite3DemoInit(db)" in registry


def test_duplicate_across_calls_and_fresh_driver_retry(tmp_path):
    """Reject the second submission before copying. Another driver run may restage the file."""
    jim = BASE / "out/build/jimsh0.exe"
    tcl = str(jim) if jim.is_file() else shutil.which("tclsh")
    if not tcl:
        pytest.skip("requires Jim or Tcl")
    target = tmp_path / "tsrc"
    target.mkdir()
    source = tmp_path / "demo.c"
    (tmp_path / "stage.bat").write_bytes(
        b"@echo off\r\nsetlocal EnableDelayedExpansion\r\n"
        b"call :BUILD_OPTIONS || exit /b 1\r\n"
        b'call "%TOOLDIR%\\stage_sources.bat" group --plain "%~dp0demo.c" || exit /b 2\r\n'
        b'echo changed>"%~dp0demo.c"\r\n'
        b'call "%TOOLDIR%\\stage_sources.bat" group DEMO "%~dp0.\\DEMO.C"\r\n'
        b'set "RC=%ERRORLEVEL%"\r\necho plain=[%PLAIN_SRC%]\r\necho guarded=[%EXTRA_SRC%]\r\n'
        b'exit /b %RC%\r\n' + (BASE / "sqlite_msbuild.bat").read_bytes()
    )
    for number in range(2):
        original = f"int demo_value(void){{return {number};}}\n"
        source.write_text(original)
        result = subprocess.run(
            [os.environ["COMSPEC"], "/d", "/c", "stage.bat"], cwd=tmp_path, timeout=30,
            env=dict(os.environ, TSRC=str(target), TOOLDIR=str(BASE / "tool"), TCLSH_CMD=tcl,
                     STAGED_NAMES='"demo.c"', NO_COLOR="1"), capture_output=True, text=True)
        assert result.returncode == 1 and "duplicate staged basename" in result.stderr, result
        assert "guarded=[]" in result.stdout
        plain = next(line for line in result.stdout.splitlines() if line.startswith("plain="))
        assert plain.count("demo.c") == 1
        assert (target / "demo.c").read_text() == original
        assert not (target / "misc_ext_init.c").exists()
