"""Export parser fixtures and an optional native MSVC smoke test."""

import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest


BASE = Path(__file__).resolve().parents[1]
PARSER = BASE / "tool/generate_exports.tcl"


@pytest.fixture
def tclsh():
    jim = BASE / "out/build/jimsh0.exe"
    exe = str(jim) if jim.is_file() else shutil.which("tclsh")
    if not exe:
        pytest.skip("requires built jimsh0.exe or tclsh on PATH")
    return exe


def parse(tclsh, data):
    return subprocess.run([tclsh, str(PARSER)], input=data,
                          capture_output=True, timeout=20)


@pytest.mark.parametrize("prefix", [b"", b"_"], ids=["x64", "x86"])
@pytest.mark.parametrize("newline", [b"\n", b"\r\n"], ids=["lf", "crlf"])
def test_exports(tclsh, prefix, newline):
    data = newline.join([
        b"  20 public symbols",
        b"    10 000000AB",
        b"     2 " + prefix + b"sqlite3_open",
        b"     3 " + prefix + b"sqlite3session_create",
        b"     4\t" + prefix + b"sqlite3_demo_init",
        b"     5 " + prefix + b"custom_extension_api",
        b"     6 " + prefix + b"sqlite3_version",
        b"     7 __imp__sqlite3_open",
        b"     8 ?sqlite3_open@@YAHXZ",
        b"     9 __security_cookie",
        b"    10 plainname",
        b"    11 sqlite3_bad@not_numeric",
        b"    12 sqlite3_bad trailing text",
        b"    13 " + prefix + b"sqlite3IcuexInit",
        b"    14 " + prefix + b"sqlite3ExtraAutoExtInit",
        b"    15 " + prefix + b"sqlite3Fts5Init",
        b"    16 " + prefix + b"sqlite3Init",
        b"    17 " + prefix + b"sqlite3Icuexinit",
        b"    18 " + prefix + b"sqlite3IcuexInitExtra",
        b"    19 " + prefix + b"otherIcuexInit",
        b"    20 __sqlite3IcuexInit",
        b"    21 __imp__sqlite3IcuexInit",
        b"    22 " + prefix + b"sqlite3Vec1Init",
        b"    23 " + prefix + b"sqlite3Vec1InitAVX2",
        b"",
    ])
    result = parse(tclsh, data)
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        b"EXPORTS", b"custom_extension_api", b"sqlite3ExtraAutoExtInit",
        b"sqlite3Fts5Init", b"sqlite3IcuexInit", b"sqlite3Vec1Init", b"sqlite3_demo_init",
        b"sqlite3_open", b"sqlite3_version", b"sqlite3session_create",
    ]


def test_normalize_before_deduplication(tclsh):
    result = parse(tclsh, b" 1 _sqlite3_open\n 2 sqlite3_open\n"
                   b" 3 _sqlite3_open\n 4 _custom_init@8\n"
                   b" 5 custom_init\n 6 custom_Init\n"
                   b" 7 _sqlite3IcuexInit@8\n 8 sqlite3IcuexInit\n"
                   b" 9 _sqlite3IcuexInit\n")
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        b"EXPORTS", b"custom_Init", b"custom_init", b"sqlite3IcuexInit",
        b"sqlite3_open",
    ]


@pytest.mark.parametrize("data", [b"", b" 1 __imp__sqlite3_open\n",
                                  b" 1 custom_init\n"])
def test_missing_core_export_fails(tclsh, data):
    result = parse(tclsh, data)
    assert result.returncode != 0
    assert result.stdout == b""
    assert b"sqlite3_open" in result.stderr


def test_final_export_flush_is_checked(tclsh, tmp_path):
    """Jim can otherwise discard a final write error during channel teardown."""
    wrapper = tmp_path / "flush.tcl"
    wrapper.write_text("""
rename flush real_flush
proc flush {channel} {
    if {$channel eq "stdout"} { error "injected DEF flush failure" }
    real_flush $channel
}
source [lindex $argv 0]
""")
    result = subprocess.run([tclsh, wrapper, PARSER], input=b"1 sqlite3_open\n",
                            capture_output=True, timeout=15)
    assert result.returncode != 0
    assert b"injected DEF flush failure" in result.stderr


@pytest.mark.skipif(os.name != "nt", reason="requires native Windows MSVC")
def test_native_exports(tclsh, tmp_path):
    arch = os.environ.get("VSCMD_ARG_TGT_ARCH", "").lower()
    if arch not in ("x86", "x64") or not all(
        shutil.which(tool) for tool in ("cl.exe", "lib.exe", "dumpbin.exe", "link.exe")
    ):
        pytest.skip("requires an initialized x86 or x64 MSVC prompt")

    env = dict(os.environ, BUILDDIR=str(tmp_path), TOOLDIR=str(PARSER.parent),
               TCLSH_CMD=tclsh, NO_COLOR="1")

    def cmd(*args, check=True):
        result = subprocess.run(
            [os.environ["COMSPEC"], "/d", "/c", subprocess.list2cmdline(args)],
            cwd=tmp_path, env=env, capture_output=True, timeout=60,
        )
        if check:
            assert result.returncode == 0, (result.stdout, result.stderr)
        return result

    stage = tmp_path / "stage.bat"
    stage.write_bytes(b"@echo off\r\nsetlocal EnableExtensions EnableDelayedExpansion\r\n"
                      b"call :SQLITE_EXPORTS\r\nexit /b %ERRORLEVEL%\r\n"
                      + (BASE / "sqlite_msbuild.bat").read_bytes())
    source = tmp_path / "exports.c"
    archive = tmp_path / "libsqlite3.lib"
    definition = tmp_path / "sqlite3.def"

    def build_archive(code):
        source.write_text(code, encoding="ascii")
        cmd("cl.exe", "/nologo", "/c", "/TC", "exports.c")
        archive.unlink(missing_ok=True)
        cmd("lib.exe", "/nologo", "/out:libsqlite3.lib", "exports.obj")

    core = "int sqlite3_open(void) { return 7; }\n"
    custom = ("int custom_init(void) { return 9; }\n"
              "int sqlite3IcuexInit(void) { return 11; }\n")
    build_archive(core + custom + "int stale_init(void) { return 1; }\n")
    (tmp_path / "exports.txt").write_text(" 1 old_init\n", encoding="ascii")
    (tmp_path / "sqlite3.def.tmp").write_text("EXPORTS\nold_init\n", encoding="ascii")
    cmd("stage.bat")
    assert definition.read_text().splitlines() == [
        "EXPORTS", "custom_init", "sqlite3IcuexInit", "sqlite3_open", "stale_init",
    ]

    build_archive(core + custom)
    cmd("stage.bat")
    assert definition.read_text().splitlines() == [
        "EXPORTS", "custom_init", "sqlite3IcuexInit", "sqlite3_open",
    ]
    cmd("cl.exe", "/nologo", "/LD", "exports.obj", "/link",
        "/DEF:sqlite3.def", "/OUT:sqlite3.dll")
    exported = cmd("dumpbin.exe", "/exports", "sqlite3.dll").stdout.splitlines()
    names = {line.split()[-1] for line in exported if line.split()}
    assert {b"sqlite3_open", b"custom_init", b"sqlite3IcuexInit"} <= names
    assert not {b"_sqlite3_open", b"_custom_init", b"_sqlite3IcuexInit", b"stale_init"} & names
    cmd("lib.exe", "/nologo", "/def:sqlite3.def", "/out:sqlite3.lib", f"/machine:{arch}")
    (tmp_path / "client.c").write_text(
        "int sqlite3_open(void); int custom_init(void);\n"
        "int sqlite3IcuexInit(void);\n"
        "int main(void) { return sqlite3_open()!=7 || custom_init()!=9 "
        "|| sqlite3IcuexInit()!=11; }\n",
        encoding="ascii",
    )
    cmd("cl.exe", "/nologo", "client.c", "sqlite3.lib")
    cmd("client.exe")

    previous = definition.read_bytes()
    # A silent filter that writes a partial list must never replace the DEF.
    (tmp_path / "generate_exports.tcl").write_text(
        "print('EXPORTS')\nraise SystemExit(-1073741571)\n"
    )
    env.update(TCLSH_CMD=sys.executable, TOOLDIR=str(tmp_path))
    failed = cmd("stage.bat", check=False)
    assert failed.returncode & 0xffffffff == 0xc00000fd
    assert b"generate_exports.tcl" in failed.stderr and b"-1073741571" in failed.stderr
    assert definition.read_bytes() == previous
    env.update(TCLSH_CMD=tclsh, TOOLDIR=str(PARSER.parent))
    build_archive(custom)
    assert cmd("stage.bat", check=False).returncode != 0
    assert definition.read_bytes() == previous
    archive.unlink()
    assert cmd("stage.bat", check=False).returncode != 0
    assert definition.read_bytes() == previous
