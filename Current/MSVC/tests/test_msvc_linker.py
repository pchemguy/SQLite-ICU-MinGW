"""Exercise the linker check in a disposable launcher directory."""

import os
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_launcher_copies_and_activation_order():
    script = (ROOT / "msbuild.bat").read_bytes()
    assert script == (ROOT / "pyenv/msbuild.bat").read_bytes()
    guard = script.decode().replace("\r\n", "\n").split("\n:VERIFY_MS_LINKER\n", 1)[1]
    detection = guard.index('for /d %%D in ("%~dp0*")')
    check = guard.index('if /i not "!EXPECTED_LINK!"=="!MSYS_LINK!"')
    assert detection < guard.index("if not defined __CONDA_PREFIX") < check
    assert 'exit /b 1' in guard[check:guard.index('ren "%MSYS_LINK%"')]
    launcher = (ROOT / "pyenv/conda_far.bat").read_text()
    before, after = launcher.split("Activating Conda PREFIX", 1)
    check = 'call "%~dp0msbuild.bat"'
    assert check in before and check in after
    assert after.index(check) < after.index("python.exe --version")


@pytest.fixture
def linker_probe(tmp_path):
    if os.name != "nt" or not shutil.which("cl.exe") or not shutil.which("link.exe"):
        pytest.skip("requires an MSVC developer prompt")
    launcher = tmp_path / "local installation"
    launcher.mkdir()
    probe = launcher / "probe.bat"
    source = (ROOT / "msbuild.bat").read_text()
    probe.write_text(
        '@echo off\nsetlocal EnableDelayedExpansion\n'
        'call :WHERE_CLI "cl.exe" CL\nset "CC=!CLIPATH!"\n'
        'call :WHERE_CLI "link.exe" LINK\n'
        'call :VERIFY_MS_LINKER "!CC!" "!CLIPATH!"\nexit /b !errorlevel!\n'
        + source[source.index("\n:WHERE_CLI\n"):]
    )
    prefix = launcher / "Anaconda"
    prefix.with_suffix(".bat").touch()
    local = prefix / "Library/usr/bin/link.exe"
    local.parent.mkdir(parents=True)
    shutil.copyfile(Path(os.environ["SystemRoot"]) / "System32/where.exe", local)

    def run(marker="", active=None):
        env = dict(os.environ, __CONDA_PREFIX=str(marker), CONDA_PREFIX="")
        if active:
            env.update(CONDA_PREFIX=str(active), PATH=str(active / "Library/usr/bin") + ";" + env["PATH"])
        return subprocess.run(
            f'cmd.exe /d /s /c ""{probe}""', cwd=tmp_path, env=env, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=20,
        )

    return prefix, local, run


def test_independent_discovery_warns_without_marker(linker_probe):
    _, local, run = linker_probe
    result = run()
    assert result.returncode == 0, result.stdout
    assert "__CONDA_PREFIX is not defined" in result.stdout and str(local) in result.stdout
    assert local.exists()


def test_marker_must_match_detected_linker(linker_probe, tmp_path):
    _, local, run = linker_probe
    wrong = tmp_path / "inconsistent-marker"
    candidate = wrong / "Library/usr/bin/link.exe"
    candidate.parent.mkdir(parents=True)
    candidate.write_bytes(b"untouched")
    original = local.read_bytes()
    result = run(wrong)
    assert result.returncode != 0 and "__CONDA_PREFIX linker mismatch" in result.stdout
    assert str(local) in result.stdout and str(candidate) in result.stdout
    assert local.read_bytes() == original and candidate.read_bytes() == b"untouched"
    assert not local.with_name("link_.exe").exists()


@pytest.mark.parametrize("active", [False, True])
def test_repair_preserves_backup_and_rechecks_path(linker_probe, active):
    prefix, local, run = linker_probe
    original = local.read_bytes()
    backup = local.with_name("link_.exe")
    backup.write_bytes(b"previous")
    result = run(prefix, prefix if active else None)
    assert result.returncode == 0, result.stdout
    assert "Verified Microsoft linker after rename" in result.stdout
    assert not local.exists() and backup.read_bytes() == b"previous"
    assert local.with_name("link_1.exe").read_bytes() == original


def test_active_nonlocal_collision_fails(linker_probe):
    prefix, local, run = linker_probe
    prefix.with_suffix(".bat").unlink()
    result = run(active=prefix)
    assert result.returncode != 0 and "No files renamed" in result.stdout
    assert local.exists()
