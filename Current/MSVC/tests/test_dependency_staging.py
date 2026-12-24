"""Offline Windows integration tests for dependency and extension staging."""

import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import zipfile

import pytest


STOCK = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(os.name != "nt", reason="executes Windows CMD and tar")
COPY = "copy_here.tcl"
PATCH = "patch_sqlite_misc_autoext.tcl"
BUNDLE = "bundle_staged.tcl"
ADAPT = "patch_sqlite_vec1.tcl"
STOCK_NAMES = ("compress csv decimal fuzzer noop prefixes regexp remember rot13 "
               "series sha1 shathree sqlar uint uuid").split()


@pytest.fixture
def stage(tmp_path):
    shutil.copyfile(STOCK / "extract_archive.bat", tmp_path / "extract_archive.bat")
    driver = tmp_path / "stage.bat"
    driver.write_bytes(b"@echo off\r\n@setlocal EnableDelayedExpansion\r\n"
                       b"call :%1\r\nexit /b %errorlevel%\r\n"
                       + (STOCK / "sqlite_msbuild.bat").read_bytes())

    def run(label, *, timeout=20, **extra):
        env = os.environ.copy()
        env.update(NO_COLOR="1", OUT=str(tmp_path), CACHEDIR=str(tmp_path),
                   THIRDDIR=str(tmp_path), ZLIBDIR=str(tmp_path / "zlib"),
                   ICUDIR=str(tmp_path / "icu"), ARCH="64",
                   ICUINCDIR=str(tmp_path / "icu/include"), ICULIBDIR=str(tmp_path / "icu/lib64"),
                   ICUBINDIR=str(tmp_path / "icu/bin64"), SQLITEDIR=str(tmp_path / "sqlite"),
                   SQLITE_MAKEFILE=str(tmp_path / "sqlite/Makefile.msc"), **extra)
        return subprocess.run([os.environ["COMSPEC"], "/d", "/c", driver.name, label],
                              cwd=tmp_path, env=env, capture_output=True, text=True, timeout=timeout)
    return run


@pytest.fixture
def staging_tools(tmp_path):
    """Run the actual staging batch file with silent, traceable stand-ins for Jim."""
    tools = tmp_path / "staging tools"
    tools.mkdir()
    shutil.copyfile(STOCK / "tool/stage_sources.bat", tools / "stage_sources.bat")
    for script in (COPY, PATCH, BUNDLE, ADAPT):
        (tools / script).write_text("""
import os
from pathlib import Path
name = Path(__file__).name
with (Path(os.environ["OUT"]) / "trace").open("a") as trace:
    print(name, file=trace)
if name == os.environ.get("FAIL_SCRIPT"):
    raise SystemExit(int(os.environ["FAIL_CODE"]))
""")
    (tmp_path / "sqlite/ext/misc").mkdir(parents=True)
    target = tmp_path / "tsrc"
    target.mkdir()
    return dict(TCLSH_CMD=sys.executable, TOOLDIR=str(tools), TSRC=str(target), ERROR="[ERROR]")


@pytest.mark.parametrize("owner,script,step", [
    ("ext/misc", COPY, "Copy MISC_EXT"),
    ("ext/misc", PATCH, "Patch MISC_EXT"),
    ("ext/misc", BUNDLE, "Bundle MISC_EXT"),
    ("sqlite_ext_infoschema.bat", COPY, "Copy MISC_EXT"),
    ("sqlite_ext_icuex.bat", PATCH, "Patch MISC_EXT"),
    ("sqlite_ext_pblob.bat", COPY, "Copy FP16"),
    ("sqlite_ext_pblob.bat", PATCH, "Patch MISC_EXT"),
    ("sqlite_ext_regexpmatches.bat", BUNDLE, "Bundle MISC_EXT"),
    ("sqlite_ext_vec1.bat", ADAPT, "Stage Vec1"),
    ("sqlite_ext_vec1.bat", PATCH, "Register Vec1"),
])
@pytest.mark.parametrize("status", [37, -1073741571, -1073741819],
                         ids=["ordinary", "stack-overflow", "access-violation"])
def test_stage_reports_silent_exit(stage, staging_tools, tmp_path, owner, script, step, status):
    """Preserve the original status through the hook and driver. Stop on failure."""
    sequence = [COPY, PATCH, BUNDLE]
    label = "EXTRA_SRC_STOCK"
    if owner != "ext/misc":
        label = "EXTRA_SRC_THIRD"
        shutil.copyfile(STOCK / owner, tmp_path / owner)
        (tmp_path / "download_file.bat").write_text("@exit /b 0\n")
        switch = Path(owner).stem.removeprefix("sqlite_ext_").upper()
        staging_tools["SQLITE_ENABLE_" + switch] = "1"
        if switch == "VEC1":
            sequence = [ADAPT, PATCH]
            staging_tools["VEC1_AVX2"] = "0"
        if switch == "PBLOB":
            sequence = [COPY, COPY, PATCH, BUNDLE]
            headers = tmp_path / "FP16-master/include"
            headers.mkdir(parents=True)
            (headers / "fp16.h").touch()
            (tmp_path / "extract_archive.bat").write_text("@exit /b 0\n")
    result = stage(label, **staging_tools, FAIL_SCRIPT=script, FAIL_CODE=str(status))
    assert result.returncode & 0xffffffff == status & 0xffffffff
    assert f"{step} failed" in result.stderr and str(status) in result.stderr
    assert owner in result.stderr and script in result.stderr
    assert (tmp_path / "trace").read_text().splitlines() == sequence[:sequence.index(script) + 1]


@pytest.mark.parametrize("missing", ["source", "staging"])
def test_bad_working_directory_stops_before_relative_input(stage, staging_tools, tmp_path, missing):
    if missing == "source":
        (tmp_path / "sqlite/ext/misc").rmdir()
    else:
        staging_tools["TSRC"] = str(tmp_path / "missing")
    result = stage("EXTRA_SRC_STOCK", **staging_tools)
    assert result.returncode != 0 and "cannot enter" in result.stderr.lower()
    trace = tmp_path / "trace"
    if missing == "source":
        assert not trace.exists()
    else:
        assert trace.read_text().splitlines() == [COPY]


def test_stock_stage_real_tools(stage, tmp_path):
    """Exercise the CMD argument lists and Tcl tools with local sources only."""
    jim = STOCK / "out/build/jimsh0.exe"
    exe = str(jim) if jim.is_file() else shutil.which("tclsh")
    if not exe:
        pytest.skip("requires built jimsh0.exe or tclsh")
    source = tmp_path / "sqlite/ext/misc"
    source.mkdir(parents=True)
    target = tmp_path / "target sources"
    target.mkdir()
    core = target / "os.h"
    original = b'#include "os_setup.h"\r\n'
    core.write_bytes(original)
    (target / "os_setup.h").write_bytes(b"#define HAVE_OS 1\n")
    names = STOCK_NAMES
    for name in names:
        stem = {"rot13": "Rot", "sha1": "Sha"}.get(name, name.title())
        (source / f"{name}.c").write_text(
            '#include "sqlite3.h"\n#include "os.h"\n'
            f'int sqlite3{stem}Init(sqlite3 *db){{return 0;}}\n'
        )
    for _ in range(2):
        result = stage("EXTRA_SRC_STOCK", TCLSH_CMD=exe, TOOLDIR=str(STOCK / "tool"),
                       TSRC=str(target), ERROR="[ERROR]")
        assert result.returncode == 0, (result.stdout, result.stderr)
        assert (target / "misc_ext_init.c").read_text().count("rc = sqlite3") == len(names)
        assert core.read_bytes() == original
        for name in names:
            assert "#define HAVE_OS 1" in (target / f"{name}.c").read_text()
            assert '#include "sqlite3.h"' in (source / f"{name}.c").read_text()
            assert "sqlite public header already supplied" in (target / f"{name}.c").read_text()


def cached_stock_sources():
    """Read only the 15 selected stock files. A malformed cache is a failure."""
    names = [name + ".c" for name in STOCK_NAMES]
    archive = STOCK / "out/cache/sqlite.zip"
    if archive.is_file():
        with zipfile.ZipFile(archive) as z:
            roots = [path[:-len("csv.c")] for path in z.namelist()
                     if path.endswith("/ext/misc/csv.c") or path == "ext/misc/csv.c"]
            assert len(roots) == 1, (archive, roots)
            return {name: z.read(roots[0] + name) for name in names}
    folder = STOCK / "out/sqlite/ext/misc"
    if not folder.is_dir():
        pytest.skip("requires out/cache/sqlite.zip or out/sqlite/ext/misc")
    return {name: (folder / name).read_bytes() for name in names}


def test_stock_stage_cached_bootstrap(stage, tmp_path):
    """Run the actual stock batch stage twice with SQLite's MSVC bootstrap Jim."""
    jim = STOCK / "out/build/jimsh0.exe"
    if not jim.is_file():
        pytest.skip("requires out/build/jimsh0.exe from an MSVC build")
    original = cached_stock_sources()
    source = tmp_path / "sqlite/ext/misc"
    source.mkdir(parents=True)
    for name, data in original.items():
        (source / name).write_bytes(data)
    target = tmp_path / "tsrc"
    target.mkdir()
    exceptions = {"rot13": "Rot", "sha1": "Sha"}
    expected = {exceptions.get(name, name.title()) for name in STOCK_NAMES}
    for attempt in range(2):
        # Inherited recursive DIR output must not change the copy or staging checks.
        result = stage("EXTRA_SRC_STOCK", timeout=60, TCLSH_CMD=str(jim),
                       TOOLDIR=str(STOCK / "tool"), TSRC=str(target), ERROR="[ERROR]",
                       DIRCMD="/s /l" if attempt else "")
        assert result.returncode == 0, (attempt, result.stdout, result.stderr)
        assert {p.name: p.read_bytes() for p in source.iterdir()} == original
        staged = {p.name: p.read_bytes() for p in target.iterdir()}
        assert set(staged) == set(original) | {"misc_ext_init.c", ".extension-owners"}
        dispatcher = staged["misc_ext_init.c"].decode("ascii")
        calls = re.findall(r"rc = sqlite3(\w+)Init\(db\)", dispatcher)
        assert len(calls) == 15 and set(calls) == expected
        assert all(b"sqlite public header already supplied" in staged[name] for name in original)
        if attempt == 0:
            first = staged
        else:
            assert staged == first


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
    # Windows tar can replace a blocking file with a directory. A hard link
    # to a missing member lists successfully but fails during extraction.
    probe = "zlib-1.4/win32/Makefile.msc"
    with tarfile.open(tmp_path / "zlib.tar.gz", "w:gz") as archive:
        archive.addfile(tarfile.TarInfo(probe))
        link = tarfile.TarInfo("zlib-1.4/broken")
        link.type = tarfile.LNKTYPE
        link.linkname = "zlib-1.4/missing"
        archive.addfile(link)
    result = stage("ZLIB_EXTRACT")
    assert result.returncode != 0, (result.stdout, result.stderr)
    assert (tmp_path / probe).is_file(), (result.stdout, result.stderr)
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


@pytest.mark.parametrize("dircmd", ["", "/s /l"])
def test_icu_publishes_and_reuses_one_set(stage, tmp_path, dircmd):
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
        return stage("ICU_CONDA", CONDA_PREFIX=str(prefix), DIRCMD=dircmd)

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


@pytest.mark.parametrize("guards", [("ALPHA", "BETA"), ("BETA", "ALPHA"), ("OTHER", "BETA")])
def test_stage_pairs_define_the_same_compiler_switches(tmp_path, guards):
    jim = STOCK / "out/build/jimsh0.exe"
    tcl = str(jim) if jim.is_file() else shutil.which("tclsh")
    if not tcl:
        pytest.skip("requires Jim or Tcl")
    (tmp_path / "tsrc").mkdir()
    for stem in ("Alpha", "Beta"):
        (tmp_path / f"{stem}.c").write_text(f"int sqlite3{stem}Init(sqlite3 *db){{return 0;}}\n")
    (tmp_path / "stage.bat").write_text(
        '@echo off\nset "OPT_XTRA=-DKEEP"\nset "EXTRA_SRC=initial.c"\n'
        f'call "%TOOLDIR%\\stage_sources.bat" group {guards[0]} "Alpha.c" {guards[1]} "Beta.c"\n'
        'set "RC=%ERRORLEVEL%"\necho flags=[%OPT_XTRA%]\necho extra=[%EXTRA_SRC%]\nexit /b %RC%\n')
    result = subprocess.run([os.environ["COMSPEC"], "/d", "/c", "stage.bat"], cwd=tmp_path,
                            env=dict(os.environ, TOOLDIR=str(STOCK / "tool"), TCLSH_CMD=tcl,
                                     TSRC=str(tmp_path / "tsrc")),
                            capture_output=True, text=True, timeout=20)
    if guards == ("ALPHA", "BETA"):
        assert result.returncode == 0, result
        assert "flags=[-DKEEP -DSQLITE_ENABLE_ALPHA -DSQLITE_ENABLE_BETA]" in result.stdout
        assert all(f"{name}.c" in result.stdout.split("extra=[")[-1] for name in ("Alpha", "Beta"))
    else:
        assert result.returncode != 0 and "SQLITE_ENABLE_ALPHA" in result.stderr, result
        assert "flags=[-DKEEP]" in result.stdout and "extra=[initial.c]" in result.stdout
        assert not (tmp_path / "tsrc/misc_ext_init.c").exists()


@pytest.mark.parametrize("args,trace", [
    ('--header "helper.h"', []),
    ('--plain "helper.h"', []),
    ('DEMO "demo.h"', []),
    ('--header "a.c" --plain "b.c"', []),
    ('--plain "a.c" --plain "A.C"', []),
    ('DEMO "a.c" --plain "dir/a.c"', []),
    ('DEMO "a.c" DEMO "a.c"', []),
    ('--plain "a.c" --header "a.c"', []),
    ('--plain "helper.c" --header', []),
    ('--plain "helper.c" --header "helper.h"', [COPY, BUNDLE]),
    ('DEMO "demo.c" --plain "helper.c"', [COPY, PATCH, BUNDLE]),
])
def test_failed_stage_preserves_all_source_lists(tmp_path, staging_tools, args, trace):
    (tmp_path / "stage.bat").write_text(
        '@echo off\nset "OPT_XTRA=-DKEEP"\nset "EXTRA_SRC=first.c"\nset "PLAIN_SRC=second.c"\n'
        f'call "%TOOLDIR%\\stage_sources.bat" group {args}\n'
        'set "RC=%ERRORLEVEL%"\necho after=[%OPT_XTRA%][%EXTRA_SRC%][%PLAIN_SRC%][%STAGED_NAMES%]\n'
        'exit /b %RC%\n'
    )
    result = subprocess.run(
        [os.environ["COMSPEC"], "/d", "/c", "stage.bat"], cwd=tmp_path,
        env=dict(os.environ, **staging_tools, OUT=str(tmp_path), STAGED_NAMES='"saved.c"',
                 FAIL_SCRIPT=trace[-1] if trace else BUNDLE, FAIL_CODE="37"),
        capture_output=True, text=True, timeout=20,
    )
    assert result.returncode == (37 if trace else 1)
    assert 'after=[-DKEEP][first.c][second.c]["saved.c"]' in result.stdout
    log = tmp_path / "trace"
    assert (log.read_text().splitlines() if log.exists() else []) == trace


@pytest.fixture(scope="module")
def failing_command(tmp_path_factory):
    """Trace calls and return a distinct nonzero status without installing 7-Zip."""
    if not shutil.which("cl.exe"):
        pytest.skip("requires MSVC to build the command fixture")
    work = tmp_path_factory.mktemp("failure")
    (work / "fail.c").write_text(r"""
#include <stdio.h>
int main(int argc, char **argv){
    FILE *out = fopen("invocations.txt", "a");
    if(!out) return 99;
    fprintf(out, "%s\n", argc > 1 ? argv[1] : "-");
    fclose(out);
    return 37;
}
""")
    subprocess.run(["cl", "/nologo", "/MT", "fail.c"], cwd=work, check=True, timeout=60)
    return work / "fail.exe"


def test_7z_outer_failure_stops_before_probe(tmp_path, failing_command):
    shutil.copyfile(failing_command, tmp_path / "7z.exe")
    archive = tmp_path / "zlib.tar.gz"
    archive.write_bytes(b"archive")
    dst = tmp_path / "dest"
    dst.mkdir()
    flag = dst / "zlib/win32/Makefile.msc"
    shutil.copyfile(STOCK / "extract_archive_7z.bat", tmp_path / "extract.bat")
    result = subprocess.run([os.environ["COMSPEC"], "/d", "/c", "extract.bat", "ZLIB",
                             flag, archive, dst], cwd=tmp_path, text=True, capture_output=True,
                            env=dict(os.environ, PATH=str(tmp_path) + os.pathsep + os.environ["PATH"]),
                            timeout=15)
    assert result.returncode == 37, result
    assert (tmp_path / "invocations.txt").read_text().splitlines() == ["x"]
    assert (dst / "zlib.tar.gz.part").exists()
    assert not flag.exists()


def test_import_library_diagnostic(tmp_path, failing_command):
    """Isolate the last LIB step without invoking NMake or a full SQLite build."""
    shutil.copyfile(failing_command, tmp_path / "lib.exe")
    command = (STOCK / "sqlite_msbuild.bat").read_text().split(":: ----- Replace sqlite3.lib -----", 1)[1]
    (tmp_path / "import.bat").write_text("@echo off\n" + command)
    result = subprocess.run([os.environ["COMSPEC"], "/d", "/c", "import.bat"], cwd=tmp_path,
                            env=dict(os.environ, BUILDDIR=str(tmp_path), VSCMD_ARG_TGT_ARCH="x64"),
                            text=True, capture_output=True, timeout=15)
    assert result.returncode == 37, result
    assert "import library sqlite3.lib" in result.stdout


def test_fp16_refresh_preserves_other_header_names(tmp_path):
    """Run the PBLOB copy step with a cached header and a nested hard link."""
    jim = STOCK / "out/build/jimsh0.exe"
    tcl = str(jim) if jim.is_file() else shutil.which("tclsh")
    if not tcl:
        pytest.skip("requires Jim or Tcl")
    src = tmp_path / "FP16-master/include"
    dst = tmp_path / "tsrc"
    (src / "fp16").mkdir(parents=True)
    dst.mkdir()
    other = tmp_path / "original.h"
    other.write_bytes(b"old")
    for name in ("fp16.h", "fp16/macros.h"):
        (src / name).write_bytes(name.encode("ascii"))
    (tmp_path / "extract_archive.bat").write_text("@exit /b 0\n")
    (tmp_path / "headers.bat").write_bytes(
        b"@echo off\r\nsetlocal EnableDelayedExpansion\r\ncall :FP16_EXTRACT\r\n"
        b"exit /b %errorlevel%\r\n" + (STOCK / "sqlite_ext_pblob.bat").read_bytes())

    def install():
        result = subprocess.run([os.environ["COMSPEC"], "/d", "/c", "headers.bat"], cwd=tmp_path,
                                env=dict(os.environ, THIRDDIR=str(tmp_path), TSRC=str(dst),
                                         TOOLDIR=str(STOCK / "tool"), CACHEDIR=str(tmp_path),
                                         TCLSH_CMD=tcl, DIRCMD="/s /l"),
                                text=True, capture_output=True, timeout=20)
        assert result.returncode == 0, result

    install()
    assert "headers.bat" in (dst / ".extension-owners").read_text()
    for name in ("fp16.h", "fp16/macros.h"):
        (dst / name).unlink()
        os.link(other, dst / name)
    install()
    assert other.read_bytes() == b"old"
    for name in ("fp16.h", "fp16/macros.h"):
        assert (dst / name).read_bytes() == (src / name).read_bytes()


def test_static_registration_rejects_renamed_initializer(tmp_path):
    """Exercise the real Vec1 hook and patcher with a changed adapter output."""
    jim = STOCK / "out/build/jimsh0.exe"
    tcl = str(jim) if jim.is_file() else shutil.which("tclsh")
    if not tcl:
        pytest.skip("requires Jim or Tcl")
    for name in (PATCH, "file_utils.tcl"):
        shutil.copyfile(STOCK / "tool" / name, tmp_path / name)
    (tmp_path / ADAPT).write_text(
        'set fp [open vec1.c w]\nputs $fp {int sqlite3RenamedInit(sqlite3 *db){return 0;}}\nclose $fp\n')
    shutil.copyfile(STOCK / "sqlite_ext_vec1.bat", tmp_path / "hook.bat")
    (tmp_path / "check.bat").write_text(
        '@echo off\ncall hook.bat\nset "RC=%ERRORLEVEL%"\n'
        'echo inputs=[%TLIBS%] flags=[%OPT_XTRA%]\nexit /b %RC%\n')
    result = subprocess.run([os.environ["COMSPEC"], "/d", "/c", "check.bat"], cwd=tmp_path,
                            env=dict(os.environ, TCLSH_CMD=tcl, TOOLDIR=str(tmp_path),
                                     SQLITEDIR=str(tmp_path), TSRC=str(tmp_path), VEC1_AVX2="0",
                                     SQLITE_ENABLE_VEC1="1", TLIBS="old.obj", OPT_XTRA="-DKEEP"),
                            text=True, capture_output=True, timeout=20)
    assert result.returncode != 0, result
    assert "expected SQLITE_ENABLE_VEC1, initializer requires SQLITE_ENABLE_RENAMED" in result.stderr
    assert "inputs=[old.obj] flags=[-DKEEP]" in result.stdout
    assert not (tmp_path / "misc_ext_init.c").exists()
