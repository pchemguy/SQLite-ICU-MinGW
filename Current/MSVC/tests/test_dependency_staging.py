"""Offline Windows integration tests for the stock dependency stages."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import zipfile

import pytest


STOCK = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(os.name != "nt", reason="executes Windows CMD and tar")


@pytest.fixture
def stage(tmp_path):
    shutil.copyfile(STOCK / "extract_archive.bat", tmp_path / "extract_archive.bat")
    driver = tmp_path / "stage.bat"
    driver.write_bytes(b"@echo off\r\n@setlocal EnableDelayedExpansion\r\n"
                       b"call :%1\r\nexit /b %errorlevel%\r\n"
                       + (STOCK / "sqlite_msbuild.bat").read_bytes())

    def run(label, **extra):
        env = os.environ.copy()
        env.update(NO_COLOR="1", OUT=str(tmp_path), CACHEDIR=str(tmp_path),
                   THIRDDIR=str(tmp_path), ZLIBDIR=str(tmp_path / "zlib"),
                   ICUDIR=str(tmp_path / "icu"), ARCH="64",
                   ICUINCDIR=str(tmp_path / "icu/include"), ICULIBDIR=str(tmp_path / "icu/lib64"),
                   ICUBINDIR=str(tmp_path / "icu/bin64"), SQLITEDIR=str(tmp_path / "sqlite"),
                   SQLITE_MAKEFILE=str(tmp_path / "sqlite/Makefile.msc"), **extra)
        return subprocess.run([os.environ["COMSPEC"], "/d", "/c", driver.name, label],
                              cwd=tmp_path, env=env, capture_output=True, text=True, timeout=20)
    return run


@pytest.mark.parametrize("status", [37, -1073741571], ids=["ordinary", "stack-overflow"])
def test_stock_patch_reports_silent_exit(stage, tmp_path, status):
    """Use a silent process stub for Jim and preserve the signed Windows exit code."""
    sqlite = tmp_path / "sqlite"
    (sqlite / "ext/misc").mkdir(parents=True)
    tools = sqlite / "tool"
    tools.mkdir()
    (tools / "cp.tcl").touch()
    (tools / "patch_sqlite_misc_autoext.tcl").write_text(f"raise SystemExit({status})\n")
    result = stage("EXTRA_SRC_STOCK", TCLSH_CMD=sys.executable, TOOLDIR=str(tools),
                   TSRC=str(tmp_path), ERROR="[ERROR]")
    assert result.returncode & 0xffffffff == status & 0xffffffff
    assert "Patch MISC_EXT failed" in result.stderr and str(status) in result.stderr
    assert "Bundle MISC_EXT" not in result.stdout


def test_extract_relative_paths_without_changing_cwd(tmp_path):
    with zipfile.ZipFile(tmp_path / "input.zip", "w") as z:
        z.writestr("parts & tools-1.0/inside", "ok")
    (tmp_path / "some dir").mkdir()
    driver = tmp_path / "check.bat"
    driver.write_text(f'@echo off\nset "BEFORE=%CD%"\nset "TAR="\ncall "{STOCK / "extract_archive.bat"}" '
                      '"test" "some dir\\parts & tools\\inside" "input.zip" "some dir" || exit /b 1\n'
                      'if not "%CD%"=="%BEFORE%" exit /b 2\n')
    result = subprocess.run([os.environ["COMSPEC"], "/d", "/c", driver.name], cwd=tmp_path)
    assert result.returncode == 0
    assert (tmp_path / "some dir/parts & tools/inside").read_text() == "ok"
    assert not (tmp_path / "parts & tools-1.0").exists()


def test_tar_rejects_a_file_as_destination(tmp_path):
    with zipfile.ZipFile(tmp_path / "input.zip", "w") as z:
        z.writestr("must-not-land-here", "data")
    (tmp_path / "not a dir").touch()
    command = f'""{STOCK / "extract_archive.bat"}" test "not a dir\\must-not-land-here" input.zip "not a dir""'
    result = subprocess.run(f'"{os.environ["COMSPEC"]}" /d /s /c {command}', cwd=tmp_path)
    assert result.returncode != 0
    assert not (tmp_path / "must-not-land-here").exists()


def test_sqlite_reuses_extracted_makefile(stage, tmp_path):
    sqlite = tmp_path / "sqlite"
    with zipfile.ZipFile(tmp_path / "sqlite.zip", "w") as z:
        z.writestr("sqlite/Makefile.msc", "original")
    result = stage("SQLITE_EXTRACT")
    assert result.returncode == 0, result.stdout
    assert list(sqlite.iterdir()) == [sqlite / "Makefile.msc"]
    (sqlite / "Makefile.msc").write_text("keep")
    assert stage("SQLITE_EXTRACT").returncode == 0
    assert (sqlite / "Makefile.msc").read_text() == "keep"


def test_missing_sqlite_probe_fails_before_extraction(stage, tmp_path):
    with zipfile.ZipFile(tmp_path / "sqlite.zip", "w") as archive:
        archive.writestr("sqlite/other", "data")
    assert stage("SQLITE_EXTRACT").returncode != 0
    assert not (tmp_path / "sqlite/other").exists()
    assert (tmp_path / "sqlite.zip.part").is_file()


def test_zlib_tar_failure_is_not_masked_by_rename(stage, tmp_path):
    (tmp_path / "blocked").write_text("not a directory")
    with tarfile.open(tmp_path / "zlib.tar.gz", "w:gz") as archive:
        archive.addfile(tarfile.TarInfo("zlib-1.4/win32/Makefile.msc"))
        archive.addfile(tarfile.TarInfo("blocked/child"))
    assert stage("ZLIB_EXTRACT").returncode != 0
    assert (tmp_path / "zlib.tar.gz.part").is_file()
    assert not (tmp_path / "zlib").exists()


@pytest.mark.parametrize("name, valid", [("zlib-1.3.1", True), ("zlib-latest", True), ("other", False)])
def test_zlib_normalizes_matching_archive_root(stage, tmp_path, name, valid):
    with tarfile.open(tmp_path / "zlib.tar.gz", "w:gz") as tar:
        tar.addfile(tarfile.TarInfo(f"{name}/win32/Makefile.msc"))
    final = tmp_path / "zlib"
    result = stage("ZLIB_EXTRACT")
    assert (result.returncode == 0) == valid, result.stdout
    assert final.exists() == valid
    if valid:
        assert list(final.iterdir()) == [final / "win32"]
        makefile = final / "win32/Makefile.msc"
        makefile.write_text("keep")
        assert stage("ZLIB_EXTRACT").returncode == 0
        assert makefile.read_text() == "keep"


def test_zlib_requires_archive_even_when_flag_exists(stage, tmp_path):
    makefile = tmp_path / "zlib/win32/Makefile.msc"
    makefile.parent.mkdir(parents=True)
    makefile.write_text("keep")
    assert stage("ZLIB_EXTRACT").returncode != 0
    assert makefile.read_text() == "keep"


def test_icu_publishes_and_reuses_one_set(stage, tmp_path):
    prefix = tmp_path / "Conda env"
    libs = prefix / "Library"
    headers = ["utypes.h", "ucol.h", "ustring.h", "uregex.h"]
    paths = ([f"include/unicode/{h}" for h in headers]
             + [f"lib/{n}.lib" for n in ("icudt", "icuuc", "icuin", "icuio")]
             + [f"bin/{n}" for n in ("icuinfo.exe", "icudt78.dll", "icuuc78.dll", "icuin78.dll",
                                        "icuuc.dll", "icutest78.dll")])
    for path in paths:
        item = libs / path
        item.parent.mkdir(parents=True, exist_ok=True)
        item.write_bytes(b"original")
    (prefix / "python.exe").touch()
    final = tmp_path / "icu"
    def run():
        return stage("ICU_CONDA", CONDA_PREFIX=str(prefix))

    result = run()
    assert result.returncode == 0, result.stdout
    assert not (final / "bin64/icuuc.dll").exists()
    assert not (final / "bin64/icutest78.dll").exists()
    (libs / "bin/icuuc78.dll").write_bytes(b"new")
    assert run().returncode == 0
    assert (final / "bin64/icuuc78.dll").read_bytes() == b"original"
    (final / "lib64/icuuc.lib").unlink()
    assert run().returncode != 0
    assert not (final / "lib64/icuuc.lib").exists()


def test_icu_missing_partner_never_publishes(stage, tmp_path):
    prefix = tmp_path / "prefix"
    for name in ("python.exe", "Library/bin/icuinfo.exe", "Library/bin/icuuc77.dll",
                 "Library/bin/icudt78.dll", "Library/bin/icuin77.dll", "Library/lib/icudt.lib",
                 "Library/lib/icuuc.lib", "Library/lib/icuin.lib", "Library/include/unicode/utypes.h",
                 "Library/include/unicode/ucol.h", "Library/include/unicode/uregex.h", "Library/include/unicode/ustring.h"):
        item = prefix / name
        item.parent.mkdir(parents=True, exist_ok=True)
        item.write_bytes(b"fixture")
    result = stage("ICU_CONDA", CONDA_PREFIX=str(prefix))
    assert result.returncode != 0
    assert "icudt77.dll" in result.stdout
    assert not (tmp_path / "icu").exists()


def test_zlib_download_requests_current_archive(stage, tmp_path):
    (tmp_path / "download_file.bat").write_text('@echo %~2>"target.txt"\n@echo %~3>"url.txt"\n@exit /b 0\n')
    assert stage("ZLIB_DOWNLOAD").returncode == 0
    assert Path((tmp_path / "target.txt").read_text().strip()) == tmp_path / "zlib.tar.gz"
    assert (tmp_path / "url.txt").read_text().strip() == "https://zlib.net/current/zlib.tar.gz"
