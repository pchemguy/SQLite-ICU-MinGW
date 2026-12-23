"""Stock MSVC preflight. Run with pytest in a Windows developer prompt for PE checks."""

import os
from pathlib import Path
import shutil
import struct
import subprocess

import pytest


STOCK = Path(__file__).resolve().parents[1]
TOOLS = ("cl.exe", "nmake.exe", "dumpbin.exe", "lib.exe", "curl.exe")


def test_one_preflight_before_icu_paths():
    main = (STOCK / "sqlite_msbuild.bat").read_text()
    check = 'call "%~dp0msbuild.bat"'
    assert main.count(check) == 1
    assert main.index("call :CORE_ENV") < main.index(check) < main.index("call :ICU_OPTIONS")


@pytest.fixture(scope="module")
def link_probe(tmp_path_factory):
    if os.name != "nt":
        pytest.skip("executes Windows batch files")
    cc = shutil.which("cl.exe")
    if not cc:
        pytest.skip("requires a developer prompt to build the isolated linker probe")
    directory = tmp_path_factory.mktemp("link-probe")
    (directory / "probe.c").write_text('#include <stdio.h>\nint main(void) { puts("Microsoft (R) Incremental Linker"); return 0; }\n')
    subprocess.run([cc, "/nologo", "/MT", "probe.c"], cwd=directory, check=True)
    return directory / "probe.exe"


@pytest.fixture
def preflight(tmp_path, link_probe):
    sys32 = Path(os.environ["SystemRoot"]) / "System32"
    for name in ("where.exe", "findstr.exe"):
        shutil.copyfile(sys32 / name, tmp_path / name)
    for name in TOOLS:
        (tmp_path / name).touch()  # WHERE probes only, except in the real DUMPBIN test.
    shutil.copyfile(link_probe, tmp_path / "link.exe")
    windows = tmp_path / "Windows"
    (windows / "System32").mkdir(parents=True)
    (windows / "System32" / "tar.exe").touch()

    def run(**settings):
        env = os.environ.copy()
        env.update(PATH=str(tmp_path), WINDIR=str(windows), VSINSTALLDIR=str(tmp_path), VCINSTALLDIR=str(tmp_path),
                   VISUALSTUDIOVERSION="17.0", VSCMD_ARG_TGT_ARCH="x64", USE_ICU="0",
                   CONDA_PREFIX="", NO_COLOR="1")
        env.update(settings)
        return subprocess.run(f'"{env["COMSPEC"]}" /d /v:on /s /c ""{STOCK / "msbuild.bat"}""',
                              env=env, cwd=tmp_path, capture_output=True, text=True, timeout=20)

    return run


@pytest.mark.parametrize("arch", ["X86", "x64", "", "arm64"])
def test_target_and_optional_tcl(preflight, arch):
    result = preflight(VSCMD_ARG_TGT_ARCH=arch)
    assert (result.returncode == 0) == (arch.lower() in {"x86", "x64"}), result.stdout
    assert any("[WARN]" in line and "TCLSH_EXE" in line for line in result.stdout.splitlines())
    if result.returncode:
        assert "VSCMD_ARG_TGT_ARCH" in result.stdout


@pytest.mark.parametrize("missing", ["curl.exe", "lib.exe", "dumpbin.exe", "link.exe", "Windows/System32/tar.exe"])
def test_missing_required_tool(preflight, tmp_path, missing):
    (tmp_path / missing).unlink()
    result = preflight()
    assert result.returncode != 0
    assert Path(missing).stem.lower() in result.stdout.lower()


def test_missing_vcinstalldir(preflight):
    result = preflight(VCINSTALLDIR="")
    assert result.returncode != 0
    assert "VCINSTALLDIR is not set" in result.stdout


def test_vcinstalldir_with_cmd_punctuation(preflight, tmp_path):
    directory = tmp_path / "VC (x86) & tools"
    directory.mkdir()
    result = preflight(VCINSTALLDIR=str(directory))
    assert result.returncode == 0, result.stdout
    assert str(directory) in result.stdout


@pytest.mark.parametrize("dircmd", ["", "/s /l"])
def test_icu_machine(preflight, tmp_path, dircmd):
    dumpbin = shutil.which("dumpbin.exe")
    if not dumpbin:
        pytest.skip("requires MSVC DUMPBIN on PATH")
    (tmp_path / "dumpbin.exe").unlink()
    prefix = tmp_path / "Conda env"
    dll = prefix / "Library" / "bin" / "icuuc78.dll"
    dll.parent.mkdir(parents=True)
    options = dict(DIRCMD=dircmd, USE_ICU="1", CONDA_PREFIX=str(prefix),
                   PATH=os.pathsep.join([str(tmp_path), str(Path(dumpbin).parent), os.environ["PATH"]]))
    assert preflight(**options).returncode != 0  # No versioned common DLL.
    shutil.copyfile(Path(os.environ["SystemRoot"]) / "System32" / "kernel32.dll", dll)
    image = dll.read_bytes()
    pe = struct.unpack_from("<I", image, 60)[0]
    machine = struct.unpack_from("<H", image, pe + 4)[0]
    if machine not in (0x14C, 0x8664):
        pytest.skip("fixture DLL is neither x86 nor x64")
    for arch, expected in [("x86", 0x14C), ("x64", 0x8664)]:
        result = preflight(VSCMD_ARG_TGT_ARCH=arch, **options)
        assert (result.returncode == 0) == (machine == expected), result.stdout
        assert str(dll) in result.stdout and arch in result.stdout
        assert f"{machine:X}" in result.stdout.upper()
    dll.write_bytes(b"not a PE image")
    assert preflight(**options).returncode != 0


@pytest.mark.skipif(os.name != "nt", reason="requires Windows CMD")
@pytest.mark.parametrize("dircmd", ["", "/s /l"])
def test_vs_discovery_preserves_caller(tmp_path, dircmd):
    """Resolve only direct VS children without changing the caller's DIR options."""
    relative = Path("VC/Auxiliary/Build/vcvars64.bat")
    script = tmp_path / "Program Files/Microsoft Visual Studio/2022/BuildTools" / relative
    script.parent.mkdir(parents=True)
    script.touch()
    probe = tmp_path / "discover.bat"
    # Set both search roots inside CMD, after startup, relative to the probe.
    probe.write_bytes(
        b'@echo off\r\nsetlocal EnableExtensions EnableDelayedExpansion\r\n'
        b'set "ProgramFiles=%~dp0Program Files"\r\n'
        b'set "ProgramFiles(x86)=%~dp0Program Files (x86)"\r\n'
        b'set "_VCVARS="\r\n'
        b'set "VCVARS64=VC\\Auxiliary\\Build\\vcvars64.bat"\r\n'
        b'call :MSVS_LOCATIONS || exit /b 1\r\n'
        b'echo found=[%_VCVARS%]\r\necho preserved=[%DIRCMD%]\r\nexit /b 0\r\n'
        + (STOCK / "msbuild.bat").read_bytes())
    result = subprocess.run([os.environ["COMSPEC"], "/d", "/c", probe.name],
                            env=dict(os.environ, DIRCMD=dircmd),
                            cwd=tmp_path, text=True, capture_output=True, timeout=15)
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert f"found=[{script}]" in result.stdout
    assert f"preserved=[{dircmd}]" in result.stdout
