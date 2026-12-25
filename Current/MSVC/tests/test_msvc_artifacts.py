"""Exercise MSVC package publication with Tcl or SQLite's bootstrap Jim."""

from pathlib import Path
import shutil
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[1]
COLLECTOR = ROOT / "tool/collect_artifacts.tcl"
COMMON = ("lib/static/libsqlite3.lib", "lib/import/sqlite3.def", "lib/import/sqlite3.lib",
          "include/sqlite3.h", "include/sqlite3ext.h", "include/sqlite3session.h")
OUTPUTS = (*COMMON, "bin/sqlite3.dll", "bin/sqlite3.exe")


@pytest.fixture
def collect(tmp_path):
    jim = ROOT / "out/build/jimsh0.exe"
    tcl = str(jim) if jim.is_file() else shutil.which("tclsh")
    if not tcl:
        pytest.skip("requires SQLite's bootstrap Jim or tclsh")
    (tmp_path / "build").mkdir()
    for name in OUTPUTS:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"old")
        (tmp_path / "build" / path.name).write_bytes(path.name.encode() + b"\0\r\n\x1a\xff" * 20000)

    def execute(*args, failure=None, script=COLLECTOR, icu="-", zlib="-"):
        result = subprocess.run([tcl, script, tmp_path, icu, zlib, *args],
                                cwd=tmp_path / "build", capture_output=True, text=True, timeout=45)
        if failure is None:
            assert result.returncode == 0, result.stderr
        else:
            assert result.returncode != 0 and failure in result.stderr, result.stderr
        assert not [p for p in tmp_path.rglob("*") if p.suffix in (".old", ".new")]
    return execute


@pytest.mark.parametrize("target,binaries", [
    ([], ["sqlite3.exe", "sqlite3.dll"]),
    (["/nologo", "DEBUG=1"], ["sqlite3.exe", "sqlite3.dll"]),
    (["core"], ["sqlite3.exe", "sqlite3.dll"]),
    (["sqlite3.dll"], ["sqlite3.dll"]),
    (["shell"], ["sqlite3.exe"]),
    (["libsqlite3.lib"], []),
])
def test_target_contract(collect, tmp_path, target, binaries):
    (tmp_path / "bin/unrelated.txt").write_text("keep")
    (tmp_path / "bin/icuuc72.dll").write_text("stale")
    for name in ("sqlite3.exe", "sqlite3.dll"):
        if name not in binaries:
            (tmp_path / "build" / name).unlink()
    collect(*target)
    for name in OUTPUTS:
        path = tmp_path / name
        if name in COMMON or path.name in binaries:
            assert path.read_bytes() == (tmp_path / "build" / path.name).read_bytes()
        else:
            assert not path.exists()
    assert not (tmp_path / "bin/icuuc72.dll").exists()
    assert (tmp_path / "bin/unrelated.txt").read_text() == "keep"


@pytest.mark.parametrize("artifact", OUTPUTS)
def test_missing_or_empty_retains_previous_package(collect, tmp_path, artifact):
    src = tmp_path / "build" / Path(artifact).name
    src.unlink()
    collect(failure=src.name)
    src.touch()
    collect(failure=src.name)
    assert all((tmp_path / name).read_bytes() == b"old" for name in OUTPUTS)


def test_reject_bad_destination(collect, tmp_path):
    dest = tmp_path / "lib/import/sqlite3.lib"
    dest.unlink()
    dest.mkdir()
    collect(failure="sqlite3.lib")
    assert dest.is_dir() and (tmp_path / "bin/sqlite3.dll").read_bytes() == b"old"


def test_failed_install_restores_every_file(collect, tmp_path):
    # Inject an error only when the last new file is installed, after backup.
    script = tmp_path / "injected.tcl"
    shutil.copy2(ROOT / "tool/file_utils.tcl", tmp_path)
    script.write_text("""
rename file real_file
proc file {op args} {
    if {$op eq "rename" && [string match "*sqlite3.exe.*.new" [lindex $args 0]]} {
        error "simulated locked executable"
    }
    real_file $op {*}$args
}
""" + COLLECTOR.read_text())
    collect(script=script, failure="simulated locked executable")
    assert all((tmp_path / name).read_bytes() == b"old" for name in OUTPUTS)


def test_dependency_copies(collect, tmp_path):
    deps = tmp_path / "runtime"
    deps.mkdir()
    collect(icu=deps, failure="ICU")
    (deps / "icuuc78.dll").write_bytes(b"icu")
    collect(icu=deps, failure="icudt78.dll")
    for name in ("icuin78.dll", "icudt78.dll"):
        (deps / name).write_bytes(b"icu")
    (tmp_path / "bin/zlib1.dll").write_bytes(b"stale")
    collect(icu=deps, zlib=deps)
    assert not (tmp_path / "bin/zlib1.dll").exists()
    (deps / "zlib1.dll").touch()
    collect(icu=deps, zlib=deps, failure="zlib1.dll")
    (deps / "zlib1.dll").write_bytes(b"zlib")
    collect(icu=deps, zlib=deps)
    for dll in deps.iterdir():
        assert (tmp_path / "bin" / dll.name).read_bytes() == dll.read_bytes()


def test_driver_propagates_failure():
    driver = (ROOT / "sqlite_msbuild.bat").read_text()
    check = 'if not "%ERRORLEVEL%"=="0" exit /b %ERRORLEVEL%'
    assert "call :COLLECT_BINARIES %*\n" + check in driver
    assert '"%ZLIB_RUNTIME%" %*\n' + check in driver
