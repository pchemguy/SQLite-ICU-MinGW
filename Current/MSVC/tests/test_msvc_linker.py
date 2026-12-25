"""Exercise verification, repair and re-verification through the actual CMD entry point."""

import os
from pathlib import Path
import re
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_helper_copies_and_launcher_order():
    script = (ROOT / "msbuild.bat").read_bytes()
    assert script == (ROOT / "pyenv/msbuild.bat").read_bytes()
    launcher = (ROOT / "pyenv/conda_far.bat").read_text()
    check = 'call "%~dp0msbuild.bat"'
    assert (ROOT / "sqlite_msbuild.bat").read_text().count(check) == 1
    assert launcher.count(check) == 1
    assert launcher.index(check) < launcher.index('call "%CONDA_BAT%" activate')


def test_preflight_has_no_environment_dump_or_archive_dependency():
    source = (ROOT / "msbuild.bat").read_text()
    assert not re.search(r"^\s*set\s*$", source, re.I | re.M)
    assert "tar.exe" not in source.lower()


@pytest.fixture
def linker_probe(tmp_path):
    if os.name != "nt" or not shutil.which("cl.exe"):
        pytest.skip("requires an MSVC developer prompt")
    tools = Path(shutil.which("cl.exe")).parent
    assert (tools / "link.exe").is_file()
    system = Path(os.environ["SystemRoot"]) / "System32"
    launcher = tmp_path / "local installation"
    launcher.mkdir()
    probe = launcher / "msbuild.bat"
    shutil.copy2(ROOT / "msbuild.bat", probe)
    work = tmp_path / "unrelated"
    work.mkdir()
    prefix = launcher / "Anaconda"
    prefix.with_suffix(".bat").touch()
    local = prefix / "Library/usr/bin/link.exe"
    local.parent.mkdir(parents=True)
    shutil.copyfile(system / "where.exe", local)
    # A leaked _LINK_EXE from the caller must never become the rename target.
    decoy = tmp_path / "link.exe"
    decoy.write_bytes(b"unrelated")

    def run(marker="", active=None, first=None, fallback=None, *, helper=probe):
        paths = []
        if first:
            paths.append(first)
        elif active:
            paths.append(active / "Library/usr/bin")
        if fallback:
            paths.append(fallback)
        paths.extend([tools, system])
        env = dict(os.environ, PATH=os.pathsep.join(map(str, paths)),
                   __CONDA_PREFIX=str(marker), CONDA_PREFIX=str(active or ""),
                   _LINK_EXE=str(decoy), LINKER_TEST_SENTINEL="never-print-this-value",
                   VSINSTALLDIR=str(launcher), VCINSTALLDIR=str(tools),
                   VISUALSTUDIOVERSION="17.0", VSCMD_ARG_TGT_ARCH="x64",
                   USE_ICU="0", NO_COLOR="1")
        result = subprocess.run(
            f'"{env["COMSPEC"]}" /d /e:on /v:on /s /c ""{helper}""',
            cwd=work, env=env, text=True, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, timeout=30,
        )
        assert decoy.read_bytes() == b"unrelated"
        assert "never-print-this-value" not in result.stdout
        return result

    return prefix, local, run


def test_independent_discovery_warns_without_marker(linker_probe):
    _, local, run = linker_probe
    original = local.read_bytes()
    result = run()
    assert result.returncode == 0, result.stdout
    assert "__CONDA_PREFIX is not defined" in result.stdout and str(local) in result.stdout
    assert local.read_bytes() == original and not local.with_name("link_.exe").exists()


def test_marker_must_match_detected_linker(linker_probe):
    prefix, local, run = linker_probe
    # A prefix of the right name passes a substring check. No second env is needed.
    wrong = prefix.with_name("Ana")
    expected = wrong / "Library/usr/bin/link.exe"
    original = local.read_bytes()
    backup = local.with_name("link_.exe")
    backup.write_bytes(b"previous")
    result = run(marker=wrong)
    assert result.returncode != 0 and "__CONDA_PREFIX linker mismatch" in result.stdout
    assert str(local) in result.stdout and str(expected) in result.stdout
    assert local.read_bytes() == original and backup.read_bytes() == b"previous"


@pytest.mark.parametrize("mode", ["before", "active", "active-with-marker"])
def test_repair_replaces_backup_and_rechecks_path(linker_probe, mode):
    prefix, local, run = linker_probe
    original = local.read_bytes()
    backup = local.with_name("link_.exe")
    backup.write_bytes(b"previous")
    marker = "" if mode == "active" else prefix.as_posix().swapcase()
    result = run(marker, active=None if mode == "before" else prefix)
    assert result.returncode == 0, result.stdout
    assert "Verified Microsoft linker after rename" in result.stdout
    assert not local.exists() and backup.read_bytes() == original
    assert not local.with_name("link_1.exe").exists()


@pytest.mark.parametrize("case", ["no-bootstrap", "wrong-tool", "outside"])
def test_unmanaged_linker_is_untouched(linker_probe, tmp_path, case):
    prefix, local, run = linker_probe
    if case == "no-bootstrap":
        prefix.with_suffix(".bat").unlink()
    elif case == "wrong-tool":
        local = prefix.parent / "tools/link.exe"
    else:
        prefix = tmp_path / "external"
        prefix.with_suffix(".bat").touch()
        local = prefix / "Library/usr/bin/link.exe"
    if not local.exists():
        local.parent.mkdir(parents=True)
        shutil.copyfile(Path(os.environ["SystemRoot"]) / "System32/where.exe", local)
    original = local.read_bytes()
    result = run(active=prefix, first=local.parent)
    assert result.returncode != 0 and "No files renamed" in result.stdout
    assert local.read_bytes() == original and not local.with_name("link_.exe").exists()


@pytest.fixture
def bundled_linker(linker_probe):
    prefix, local, run = linker_probe
    nested = prefix.parent / "pyenv" / prefix.name
    nested.parent.mkdir()
    shutil.copy2(ROOT / "pyenv/msbuild.bat", nested.parent)
    prefix.with_suffix(".bat").rename(nested.with_suffix(".bat"))
    prefix.rename(nested)
    return nested, nested / local.relative_to(prefix), run


def test_root_helper_does_not_search_pyenv(bundled_linker):
    prefix, local, run = bundled_linker
    original = local.read_bytes()
    backup = local.with_name("link_.exe")
    backup.write_bytes(b"previous")

    dormant = run()
    assert dormant.returncode == 0, dormant.stdout
    assert str(local) not in dormant.stdout

    active = run(active=prefix)
    assert active.returncode != 0 and "No files renamed" in active.stdout, active.stdout
    assert str(local) in active.stdout
    assert local.read_bytes() == original and backup.read_bytes() == b"previous"


def test_pyenv_helper_repairs_bundled_linker_before_activation(bundled_linker):
    prefix, local, run = bundled_linker
    original = local.read_bytes()
    result = run(marker=prefix, helper=prefix.parent / "msbuild.bat")
    assert result.returncode == 0, result.stdout
    assert str(local) in result.stdout and "Verified Microsoft linker after rename" in result.stdout
    assert not local.exists() and local.with_name("link_.exe").read_bytes() == original


def test_recheck_rejects_another_shadowing_tool(linker_probe, tmp_path):
    prefix, local, run = linker_probe
    other = tmp_path / "tools/link.exe"
    other.parent.mkdir()
    shutil.copyfile(local, other)
    result = run(active=prefix, fallback=other.parent)
    assert result.returncode != 0 and str(other) in result.stdout
    assert not local.exists() and local.with_name("link_.exe").is_file()
    assert other.exists() and not other.with_name("link_.exe").exists()
