"""Portable file staging checks with SQLite's bootstrap Jim or Tcl 8.6."""

import os
from pathlib import Path
import shutil
import subprocess

import pytest


BASE = Path(__file__).resolve().parents[1]
TOOL = BASE / "tool"


@pytest.fixture
def run(tmp_path):
    jim = BASE / "out/build/jimsh0.exe"
    tcl = str(jim) if jim.is_file() else shutil.which("tclsh")
    if not tcl:
        pytest.skip("requires jimsh0.exe or tclsh")

    def invoke(script, *args, error=None, cwd=tmp_path):
        result = subprocess.run([tcl, TOOL / script, *args], cwd=cwd,
                                text=True, capture_output=True, timeout=15)
        if error is None:
            assert result.returncode == 0, result.stderr
        else:
            assert result.returncode != 0 and error in result.stderr, result.stderr

    return invoke


def test_source_alias(tmp_path, run):
    # On Windows these arguments use native backslashes. The guard must run
    # before the adapter attempts to parse the deliberately invalid fixture.
    src = tmp_path / "upstream.c"
    src.write_bytes(b"original")
    (tmp_path / "sub dir").mkdir()
    for dst in (src, tmp_path / "sub dir" / ".." / src.name):
        run("patch_sqlite_vec1.tcl", src, dst, error="must differ")
        assert src.read_bytes() == b"original"


def test_windows_backslash_alias(tmp_path, run):
    # Model Jim's full-path normalization without teaching dirname or tail
    # to split on backslashes. This also runs on a case-sensitive host.
    script = tmp_path / "windows.tcl"
    script.write_text(r"""
set adapter [lindex $argv 0]
set argv [list {B:/SQLite/vec1.c} {b:\sqlite\VEC1.C}]
set argc 2
set ::tcl_platform(platform) windows
set ::tcl_platform(engine) Jim
rename file native_file
proc file {op args} {
    set path [lindex $args 0]
    if {[string match -nocase b:* $path]} {
        if {$op eq "exists"} { return 1 }
        if {$op eq "normalize"} { return [string map {\\ /} $path] }
    }
    return [native_file $op {*}$args]
}
source $adapter
""")
    run(script, TOOL / "patch_sqlite_vec1.tcl", error="must differ")


@pytest.mark.parametrize("failure", ["write", "install", "restore", "none"])
def test_windows_jim_staging(tmp_path, run, failure):
    # Force the Windows Jim branch even when testing on Unix. Inject failures
    # only at the requested boundary. All other filesystem operations are real.
    script = tmp_path / "fault.tcl"
    script.write_text("""
source [lindex $argv 0]
set failure [lindex $argv 1]
set ::tcl_platform(platform) windows
set ::tcl_platform(engine) Jim
proc pid {} {error "pid unavailable"}
rename file native_file
proc file {op args} {
    if {$op eq "rename" && [lindex $args end] eq "output"} {
        if {[lindex $args 0] eq "-force"} { error "unsafe forced replacement" }
        if {$::failure eq "restore" ||
            ($::failure eq "install" && [lindex $args 0] eq "output.1.tmp")} {
            error "injected rename failure"
        }
    }
    return [native_file $op {*}$args]
}
with_staged_file output ch {
    puts -nonewline $ch new
    if {$failure eq "write"} { error "injected write failure" }
}
""")
    target = tmp_path / "output"
    target.write_bytes(b"old")
    occupied = [tmp_path / ("output.0." + suffix) for suffix in ("tmp", "tmp.orig")]
    for item in occupied:
        item.write_bytes(b"occupied")
    backup = tmp_path / "output.1.tmp.orig"
    errors = {"write": "injected write failure", "install": "injected rename failure",
              "restore": "original retained at output.1.tmp.orig"}
    run(script, TOOL / "file_utils.tcl", failure, error=errors.get(failure))
    if failure == "restore":
        assert not target.exists() and backup.read_bytes() == b"old"
    else:
        assert target.read_bytes() == (b"new" if failure == "none" else b"old")
    assert all(item.read_bytes() == b"occupied" for item in occupied)
    assert set(tmp_path.glob("output.*")) == set(occupied + ([backup] if failure == "restore" else []))


def test_dispatcher_rollback(tmp_path, run):
    """Keep the old dispatcher on failure and identify the generator on retry."""
    module = tmp_path / "plugin.c"
    module.write_text("int sqlite3PluginInit(sqlite3 *db){return 0;}\n")
    dispatcher = tmp_path / "misc_ext_init.c"
    previous = b"#ifdef SQLITE_ENABLE_PRIOR\nint sqlite3PriorInit(sqlite3*);\n#endif\n"
    dispatcher.write_bytes(previous)
    wrapper = tmp_path / "dispatcher.tcl"
    wrapper.write_text("""
set patcher [lindex $argv 0]
set argv [list plugin.c]
set ::tcl_platform(platform) windows
set ::tcl_platform(engine) Jim
rename file native_file
proc file {op args} {
    if {$op eq "rename" && [lindex $args 0] eq "misc_ext_init.c.0.tmp"} {
        error "dispatcher install failed"
    }
    # Preserve the caller's variable scope for file stat PATH ARRAY.
    return [uplevel 1 [list native_file $op {*}$args]]
}
source $patcher
""")
    run(wrapper, TOOL / "patch_sqlite_misc_autoext.tcl", error="dispatcher install failed")
    assert dispatcher.read_bytes() == previous
    assert not list(tmp_path.glob("*.tmp*"))
    run("patch_sqlite_misc_autoext.tcl", module)
    generated = dispatcher.read_text()
    header = generated.split("*/", 1)[0]
    assert "patch_sqlite_misc_autoext.tcl" in header
    assert "sqlite3ExtraAutoExtInit" in header
    assert "rc = sqlite3PluginInit(db);" in generated


def test_replace_preserves_unrelated_temp(tmp_path, run):
    target = tmp_path / "test.txt"
    target.write_bytes(b"One\r\nTWO\n")
    occupied = tmp_path / "test.txt.tmp"
    occupied.write_bytes(b"keep")
    run("replace.tcl", target, "one", "1", "two", "2")
    assert target.read_bytes() == b"1\r\n2\n"
    assert occupied.read_bytes() == b"keep"


def test_deep_include_graph(tmp_path, run):
    """Exceed bootstrap Jim's call limit with short paths in a single directory."""
    last = 1050
    for n in range(last):
        (tmp_path / f"{n}.h").write_bytes(f'#include "{n + 1}.h"\n'.encode())
    leaf = tmp_path / f"{last}.h"
    leaf.write_bytes(b'#include "1048.h"\n')
    # Check that both discovery and ordering reach the cycle before any writes.
    run("bundle_extra_src.tcl", "0.h",
        error="local include cycle detected: 1048.h -> 1049.h -> 1050.h -> 1048.h")
    assert (tmp_path / "0.h").read_bytes() == b'#include "1.h"\n'
    assert not list(tmp_path.glob("*.tmp*"))


def test_copy_files_and_directories(tmp_path, run):
    src = tmp_path / "source"
    (src / "include").mkdir(parents=True)
    (src / "include/new.h").write_bytes(b"new")
    (src / "demo.c").write_bytes(b"demo")
    dest = tmp_path / "include"
    dest.mkdir()
    (dest / "old.h").write_bytes(b"old")
    (tmp_path / "demo.c").write_bytes(b"old")
    run("copy_here.tcl", r"source\*", "source/demo.c")
    assert (tmp_path / "demo.c").read_bytes() == b"demo"
    assert (dest / "new.h").read_bytes() == b"new"
    assert not (dest / "old.h").exists()
    run("copy_here.tcl", "include", error="overlap")
    assert not list(tmp_path.glob("*.tmp*"))


@pytest.fixture
def simulated_jim(tmp_path):
    """Model CMD hiding reparse entries even when Jim sees ordinary paths."""
    wrapper = tmp_path / "directory.tcl"
    wrapper.write_text(r"""
set tool [lindex $argv 0]
set argv [lrange $argv 1 end]
set argc [llength $argv]
set ::tcl_platform(platform) windows
set ::tcl_platform(os) windows
set ::tcl_platform(engine) Jim
set ::tcl_platform(bootstrap) 1
set ::base [pwd]
proc readdir {args} { error "unsafe native readdir" }
proc exec {args} {
    if {"dir" ni $args || "/b" ni $args || [lindex $args end-1] ne ">"} {
        error "unexpected command: $args"
    }
    # Simulate stat and normalize reporting alias.c as an ordinary file.
    # Only a directory listing that excludes reparse points can distinguish it.
    if {[pwd] eq [file dirname $::base]} {
        set names [list [file tail $::base]]
    } else {
        switch -- [file tail [pwd]] {
            vec1 { set names [list [string map {/ \\} "[string toupper [pwd]]/out"]] }
            out { set names {{.\build}} }
            build {
                set names [list "[pwd]/nested/tsrc" "[file dirname [pwd]]/other/tsrc"]
                if {![file exists omit]} { lappend names "[pwd]/tsrc" }
            }
            misc { set names {csv.c} }
            tsrc {
                # DIR with no matches fails. The reserved listing must be local.
                set listing [file tail [lindex $args end]]
                if {![file exists $listing]} { error "empty output directory" }
                set names [list $listing]
            }
            {source & headers} {
                if {[file exists old.h]} { set names {old.h} } else { set names {{nested file.h} .private} }
            }
            input { set names {{source & headers} inaccessible malformed include} }
            malformed { set names {{nested\child.h}} }
            include { set names {nested} }
            nested {
                set names {old.h}
                if {"/a:-l" ni $args} { lappend names via }
            }
            old { set names {old.h} }
            inaccessible { error "cannot enumerate" }
            via { error "followed a reparse point" }
            default {
                set names {real.c input include {source & headers} demo.c upstream.c}
                if {"/a:-l" ni $args} { lappend names alias.c via }
            }
        }
    }
    set fd [open [lindex $args end] w]
    foreach name $names { puts $fd $name }
    close $fd
}
source $tool
""")
    return wrapper


def test_msvc_jim_directory_access(tmp_path, run, simulated_jim):
    """Exercise Windows Jim's directory checks without invoking its native reader."""
    wrapper = simulated_jim
    data = b"int sqlite3RealInit(sqlite3 *db){return 0;}\n"
    for name in ("real.c", "alias.c"):
        (tmp_path / name).write_bytes(data)
    patcher = TOOL / "patch_sqlite_misc_autoext.tcl"
    run(wrapper, patcher, "real.c", "alias.c", error="symbolic link")
    assert not (tmp_path / "misc_ext_init.c").exists()
    assert (tmp_path / "alias.c").read_bytes() == data
    run(wrapper, patcher, "real.c")
    assert "sqlite3RealInit(db)" in (tmp_path / "misc_ext_init.c").read_text()

    dest = tmp_path / "source & headers"
    dest.mkdir()
    (dest / "old.h").touch()
    src = tmp_path / "input" / dest.name
    src.mkdir(parents=True)
    for name in ("nested file.h", ".private"):
        (src / name).write_bytes(b"new")
    run(wrapper, TOOL / "copy_here.tcl", "input/source & headers")
    assert sorted(p.name for p in dest.iterdir()) == [".private", "nested file.h"]
    assert (dest / "nested file.h").read_bytes() == b"new"
    (tmp_path / "input/inaccessible").mkdir()
    run(wrapper, TOOL / "copy_here.tcl", "input/inaccessible", error="cannot enumerate")
    assert not (tmp_path / "inaccessible").exists()
    (tmp_path / "input/malformed").mkdir()
    run(wrapper, TOOL / "copy_here.tcl", "input/malformed", error="unexpected directory entry")
    assert not (tmp_path / "malformed").exists()
    assert not list(tmp_path.glob("*.tmp*"))


def test_msvc_jim_stock_copy_paths(tmp_path, run, simulated_jim):
    """Check the ext/misc -> out/build/tsrc path against qualified CMD rows."""
    source = tmp_path / "vec1/out/sqlite/ext/misc"
    source.mkdir(parents=True)
    dest = tmp_path / "vec1/out/build/tsrc"
    dest.mkdir(parents=True)
    (source / "csv.c").write_bytes(b"original")
    args = (simulated_jim, TOOL / "copy_here.tcl", "--files-to", dest, "--owner", "ext/misc", "csv.c")
    run(*args, cwd=source)
    assert (dest / "csv.c").read_bytes() == b"original"
    assert (dest / ".extension-owners").is_file()

    # With the direct entry missing, neither of the other two matches counts.
    (dest / "csv.c").write_bytes(b"keep")
    (dest.parent / "omit").touch()
    run(*args, cwd=source, error="reparse point")
    assert (dest / "csv.c").read_bytes() == b"keep"
    assert not list(tmp_path.rglob(".jim dir.*"))


@pytest.mark.parametrize("native", [False, True], ids=["modeled", "ntfs"])
def test_reparse_ancestors(tmp_path, run, simulated_jim, native):
    """Refuse a junction before any stage can change files through it."""
    if native and (os.name != "nt" or not (BASE / "out/build/jimsh0.exe").is_file()):
        pytest.skip("requires Windows and MSVC bootstrap Jim")
    front = [] if native else [simulated_jim]

    def junction(path):
        if not native:
            path.mkdir()
            return path
        target = tmp_path / ("external-" + path.parent.name)
        target.mkdir()
        subprocess.run([os.environ["COMSPEC"], "/d", "/c", "mklink", "/J",
                        path.relative_to(tmp_path), target.name], cwd=tmp_path,
                       check=True, capture_output=True, timeout=10)
        return target

    via = tmp_path / "via"
    external = junction(via)
    (external / "inner").mkdir()
    header = external / "inner/sub.h"
    original = b'#include "sqlite3.h"\n'
    header.write_bytes(original)
    demo = tmp_path / "demo.c"
    demo.write_bytes(b'#include "via/inner/sub.h"\n')
    (tmp_path / "upstream.c").write_bytes(b"check paths before parsing")
    for tool, args in [
        ("bundle_extra_src.tcl", ["demo.c"]),
        ("patch_sqlite_vec1.tcl", ["upstream.c", "via/inner/vec1.c"]),
        ("copy_here.tcl", ["--files-to", "via/inner", "demo.c"]),
        ("copy_here.tcl", ["via/inner"]),
    ]:
        run(*front, TOOL / tool, *args, error="reparse point")
    assert header.read_bytes() == original and list(header.parent.iterdir()) == [header]
    assert demo.read_bytes() == b'#include "via/inner/sub.h"\n'
    assert not (tmp_path / "inner").exists()

    src = tmp_path / "input/include"
    src.mkdir(parents=True)
    (src / "new.h").touch()
    old = tmp_path / "include/nested"
    old.mkdir(parents=True)
    (old / "old.h").write_bytes(b"keep")
    other = junction(old / "via")
    (other / "protected.h").write_bytes(b"protected")
    run(*front, TOOL / "copy_here.tcl", "input/include", error="reparse point")
    assert (old / "old.h").read_bytes() == b"keep"
    assert (other / "protected.h").read_bytes() == b"protected"
    assert not (tmp_path / "include/new.h").exists()
    assert not list(tmp_path.glob("*.tmp*"))


def test_copy_retry_after_cleanup_error(tmp_path, run):
    """An installed tree and a retained backup must both survive a cleanup failure."""
    wrapper = tmp_path / "fail-cleanup.tcl"
    wrapper.write_text(r"""
set tool [lindex $argv 0]
set argv [list source/include]
rename file original_file
proc file {op args} {
    if {$op eq "delete" && [string match "*/old" [lindex $args end]]} {
        error "injected cleanup failure"
    }
    return [uplevel 1 [list original_file $op {*}$args]]
}
source $tool
""")
    source = tmp_path / "source/include"
    source.mkdir(parents=True)
    (source / "new.h").write_bytes(b"one")
    dest = tmp_path / "include"
    dest.mkdir()
    (dest / "old.h").write_bytes(b"keep")
    run(wrapper, TOOL / "copy_here.tcl", error="include.0.tmp.dir/old")
    assert (dest / "new.h").read_bytes() == b"one"
    backup = tmp_path / "include.0.tmp.dir/old/old.h"
    assert backup.read_bytes() == b"keep"
    (source / "new.h").write_bytes(b"two")
    run("copy_here.tcl", "source/include")
    assert (dest / "new.h").read_bytes() == b"two"
    assert backup.read_bytes() == b"keep"
    assert list(tmp_path.glob("*.tmp*")) == [backup.parents[1]]


def test_stage_literal_files(tmp_path, run):
    """The build passes file paths and an existing target directory to the copier."""
    source = tmp_path / "source files"
    source.mkdir()
    dest = tmp_path / "target files"
    dest.mkdir()
    for name, data in (("empty.c", b""), ("exact.c", b"x" * 65536),
                       ("multi [1].c", bytes(range(256)) * 777)):
        (source / name).write_bytes(data)
        (dest / name).write_bytes(b"old")
    run("copy_here.tcl", "--files-to", dest, *sorted(source.iterdir()))
    for path in source.iterdir():
        assert (dest / path.name).read_bytes() == path.read_bytes()
    run("copy_here.tcl", "--files-to", dest, source, error="regular file")
    (source / "later.c").write_bytes(b"later")
    run("copy_here.tcl", "--files-to", dest, "source files/*.c", source / "later.c",
        error="regular file")
    assert not (dest / "later.c").exists()
    run("copy_here.tcl", "--files-to", "missing", source / "exact.c", error="directory")
    assert not (tmp_path / "missing").exists()
    assert not list(dest.glob("*.tmp*"))


@pytest.mark.parametrize("mode", ["standalone", "build"])
@pytest.mark.parametrize("failure", ["flush", "short"])
def test_failed_copy_keeps_destination(tmp_path, run, mode, failure):
    src = tmp_path / "source"
    src.mkdir()
    (src / "demo.c").write_bytes(b"new")
    target = tmp_path / "demo.c"
    target.write_bytes(b"old")
    wrapper = tmp_path / "fail-copy.tcl"
    wrapper.write_text("""
set tool [lindex $argv 0]
set failure [lindex $argv 1]
set argv [lrange $argv 2 end]
set argc [llength $argv]
rename flush real_flush
proc flush {channel} {
    if {$::failure eq "flush"} { error "injected copy failure" }
    real_flush $channel
}
rename puts real_puts
proc puts {args} {
    if {$::failure eq "short" && [lindex $args end] eq "new"} {
        set args [lreplace $args end end ne]
    }
    real_puts {*}$args
}
source $tool
""")
    options = ["--files-to", "."] if mode == "build" else []
    message = "injected copy failure" if failure == "flush" else "size mismatch"
    run(wrapper, TOOL / "copy_here.tcl", failure, *options, "source/demo.c", error=message)
    assert target.read_bytes() == b"old"
    assert not list(tmp_path.glob("*.tmp*"))


def test_staging_ownership_precedes_replacement(tmp_path, run):
    """A group reserves only free names. A retry must be from the same owner."""
    src = tmp_path / "source"
    src.mkdir()
    dest = tmp_path / "tsrc"
    dest.mkdir()
    (dest / "main.c").write_text("core")
    for name in ("demo.c", "main.c", "misc_ext_init.c"):
        (src / name).write_text("incoming")
    args = ("copy_here.tcl", "--files-to", dest, "--owner")
    run(*args, "one", src / "demo.c", src / "main.c", error="owned by SQLite")
    assert (dest / "main.c").read_text() == "core"
    assert not (dest / "demo.c").exists()
    run(*args, "one", src / "misc_ext_init.c", error="reserved")
    run(*args, "one", src / "demo.c")
    (src / "demo.c").write_text("new")
    run(*args, "another", src / "demo.c", error="conflicting staged source owner")
    assert (dest / "demo.c").read_text() == "incoming"
    run(*args, "one", src / "demo.c")
    assert (dest / "demo.c").read_text() == "new"


def test_staging_case_folded_collision(tmp_path, run):
    """Case variants cannot reserve two different inputs on a Windows target."""
    wrapper = tmp_path / "windows.tcl"
    wrapper.write_text("""
set script [lindex $argv 0]
set argv [lrange $argv 1 end]
set ::tcl_platform(platform) windows
source $script
""")
    src = tmp_path / "source"
    src.mkdir()
    dest = tmp_path / "tsrc"
    dest.mkdir()
    other = tmp_path / "other"
    other.mkdir()
    (src / "one.c").touch()
    (other / "ONE.c").touch()
    run(wrapper, TOOL / "copy_here.tcl", "--files-to", dest, "--owner", "group",
        src / "one.c", other / "ONE.c", error="conflicting staged source owner")
    assert not list(dest.iterdir())


def test_msvc_jim_rejects_dispatcher_reparse(tmp_path, run, simulated_jim):
    """The modeled plain directory listing deliberately omits the registry."""
    registry = tmp_path / "misc_ext_init.c"
    original = "#ifdef SQLITE_ENABLE_OLD\nint sqlite3OldInit(sqlite3*);\n#endif\n"
    registry.write_text(original)
    (tmp_path / "real.c").write_text("int sqlite3RealInit(sqlite3 *db){return 0;}\n")
    run(simulated_jim, TOOL / "patch_sqlite_misc_autoext.tcl", "real.c", error="reparse point")
    assert registry.read_text() == original


@pytest.mark.parametrize("operand", ['"api.inc"', '<api.inc>', '"inc/api.inc"', '<inc/api.inc>'])
def test_declared_include_must_reach_staged_basename(tmp_path, run, operand):
    """Keep compiler headers intact and verify nested dependencies using the actual graph."""
    (tmp_path / "demo.c").write_text('#include "a b.h"\n#include <vendor/platform.h>\n')
    (tmp_path / "a b.h").write_text(f'#include {operand}\n')
    (tmp_path / "api.inc").write_text("int demo_value(void);\n")
    failure = "api.inc: declared header" if "/" in operand else None
    run("bundle_staged.tcl", "demo.c", "--headers", "a b.h", "api.inc", error=failure)
    data = (tmp_path / "demo.c").read_text()
    assert "#include <vendor/platform.h>" in data
    assert ("int demo_value(void);" in data) == (failure is None)


def test_declared_include_cannot_depend_on_an_earlier_group(tmp_path, run):
    (tmp_path / "first.c").write_text('#include "late.h"\n')
    run("bundle_extra_src.tcl", "first.c")
    (tmp_path / "second.c").write_text('int other(void){return 1;}\n')
    (tmp_path / "late.h").write_text("#define VALUE 1\n")
    run("bundle_staged.tcl", "second.c", "--headers", "late.h", error="late.h: declared header")


@pytest.mark.parametrize("mode", ["implicit", "declared", "unreachable", "cycle"])
def test_staged_bundle_writes_only_c_roots(tmp_path, run, mode):
    """Sharing a dependency with SQLite or a different hook grants no write access."""
    root = tmp_path / "probe.c"
    root.write_bytes(b'#include "os.h"\n#include "from_hook.h"\n')
    files = {
        "os.h": b'#include <os_setup.h>\r\n#include "sqlite3.h"\r\n',
        "os_setup.h": b'#include "from_hook.h"\n' if mode == "cycle" else b'#define OS_SETUP 1\r\n',
        "from_hook.h": b'#pragma once\n#include "leaf.h"\n',
        "leaf.h": b'#include "os.h"\n' if mode == "cycle" else b'#include <sqlite3ext.h>\nint leaf;\n',
        "unused.h": b'#include "leaf.h"\n',
        ".extension-owners": b'from_hook.h {other other/from_hook.h}',
    }
    for name, data in files.items():
        (tmp_path / name).write_bytes(data)
    before = {name: (tmp_path / name).stat().st_ino for name in files}
    args = [] if mode == "implicit" else ["--headers", "from_hook.h"]
    if mode == "unreachable":
        args.append("unused.h")
    error = {"unreachable": "unused.h: declared header", "cycle": "include cycle"}.get(mode)
    original = root.read_bytes()
    run("bundle_staged.tcl", root.name, *args, error=error)
    for name, data in files.items():
        assert (tmp_path / name).read_bytes() == data
        assert (tmp_path / name).stat().st_ino == before[name]
    if error:
        assert root.read_bytes() == original
    else:
        data = root.read_bytes()
        assert b"#define OS_SETUP 1" in data and b"int leaf;" in data
        assert data.count(b"#ifndef SQLITE_BUNDLE_ONCE_") == 1
        assert data.count(b"sqlite public header already supplied") == 2
        assert b"#include" not in data and b"#pragma once" not in data


def test_standalone_bundler_still_patches_dependencies(tmp_path, run):
    (tmp_path / "probe.c").write_text('#include "parent.h"\n')
    (tmp_path / "parent.h").write_text('#include "child.h"\n')
    (tmp_path / "child.h").write_text('int value;\n')
    run("bundle_extra_src.tcl", "probe.c")
    assert "int value;" in (tmp_path / "parent.h").read_text()


@pytest.fixture
def header_pair(tmp_path):
    src = tmp_path / "FP16-master/include"
    dst = tmp_path / "tsrc"
    dst.mkdir()
    (src / "fp16").mkdir(parents=True)
    (src / "fp16.h").write_bytes(b"public")
    (src / "fp16/macros.h").write_bytes(b"private")
    args = ("--header-tree-to", dst, "--owner", "pblob", src / "fp16.h", src / "fp16")
    return src, dst, args


@pytest.mark.parametrize("name", ["fp16.h", "fp16", "FP16.H", "FP16"])
@pytest.mark.parametrize("first", ["hook", "pblob"])
def test_header_tree_collision_in_either_order(tmp_path, run, header_pair, name, first):
    _, dst, pair = header_pair
    wrapper = tmp_path / "windows.tcl"
    wrapper.write_text("""
set script [lindex $argv 0]
set argv [lrange $argv 1 end]
set ::tcl_platform(platform) windows
source $script
""")
    other = tmp_path / name
    other.write_bytes(b"original")
    hook = ("--files-to", dst, "--owner", "other", other)
    one, two = (hook, pair) if first == "hook" else (pair, hook)
    run(wrapper, TOOL / "copy_here.tcl", *one)
    before = {p: p.read_bytes() for p in dst.rglob("*") if p.is_file()}
    run(wrapper, TOOL / "copy_here.tcl", *two, error="conflicting staged source owner")
    assert {p: p.read_bytes() for p in dst.rglob("*") if p.is_file()} == before
    if first == "hook":
        assert list(dst.glob("*/macros.h")) == []
        assert other.read_bytes() == (dst / name).read_bytes()


@pytest.mark.parametrize("name", ["fp16.h", "fp16"])
def test_pair_rejects_sqlite_destination(tmp_path, run, header_pair, name):
    _, dst, pair = header_pair
    core = dst / name
    if name == "fp16":
        core.mkdir()
        core = core / "old.h"
    core.write_bytes(b"core")
    run("copy_here.tcl", *pair, error="owned by SQLite")
    assert list(dst.iterdir()) == [dst / name]
    assert core.read_bytes() == b"core"


@pytest.mark.parametrize("refresh", [False, True])
@pytest.mark.parametrize("failure", ["fp16", "fp16.h"])
def test_pair_install_rollback_and_retry(tmp_path, run, header_pair, refresh, failure):
    src, dst, pair = header_pair
    wrapper = tmp_path / "fail-install.tcl"
    wrapper.write_text(r"""
set tool [lindex $argv 0]
set failure [lindex $argv 1]
set argv [lrange $argv 2 end]
rename file native_file
proc file {op args} {
    set target [lindex $args end]
    if {$op eq "rename" && [native_file tail $target] eq $::failure &&
            [native_file tail [native_file dirname $target]] eq "tsrc"} {
        set ::failure ""
        error "injected install failure"
    }
    return [uplevel 1 [list native_file $op {*}$args]]
}
source $tool
""")
    header, child = dst / "fp16.h", dst / "fp16/macros.h"
    outside = tmp_path / "original"
    outside.write_bytes(b"old")
    if refresh:
        run("copy_here.tcl", *pair)
        for path in (header, child):
            path.unlink()
            os.link(outside, path)
    run(wrapper, TOOL / "copy_here.tcl", failure, *pair, error="injected install failure")
    record = (dst / ".extension-owners").read_bytes()
    assert b"fp16.h" in record and b"fp16" in record.split()
    if refresh:
        assert outside.samefile(header) and outside.samefile(child)
    else:
        assert not header.exists() and not child.parent.exists()
    (src / "fp16.h").write_bytes(b"refreshed")
    run("copy_here.tcl", *pair)
    assert header.read_bytes() == b"refreshed" and child.read_bytes() == b"private"
    assert (dst / ".extension-owners").read_bytes() == record
    assert outside.read_bytes() == b"old"
    assert not list(dst.glob("*.tmp*"))
