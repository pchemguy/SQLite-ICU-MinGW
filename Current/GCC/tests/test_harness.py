import os
from pathlib import Path
import shutil
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from zipfile import ZipFile

import pytest


BASE = Path(__file__).resolve().parents[1]
SOURCES = BASE / "tool/sources.sh"
DEPENDENCIES = BASE / "tool/dependencies.sh"


def shell(script, *args, env=None):
    return subprocess.run(["/bin/bash", "-euc", 'die() { echo "$*" >&2; exit 1; }\n' + script,
                           "test", *map(str, args)], env=env, capture_output=True, text=True)


def test_static_rules_preserve_arguments_and_order():
    """Track each fragment and keep a space-separated object list in one argument."""
    result = shell(r'''
source "$1"
hook_inputs=(alpha.c)
make_extensions=()
add_static_rules "my hooks/alpha.mk" "ALPHA_OBJS=alpha.o extra.o" "ALPHA_MODE=1"
add_static_rules "my hooks/beta.mk"
printf '%s\n' "${hook_inputs[@]}" "${make_extensions[@]}"
''', SOURCES)
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        "alpha.c", "my hooks/alpha.mk", "my hooks/beta.mk",
        "-f", "my hooks/alpha.mk", "ALPHA_OBJS=alpha.o extra.o", "ALPHA_MODE=1",
        "-f", "my hooks/beta.mk",
    ]


@pytest.mark.parametrize("target", ["sqlite3", "libsqlite3.a", "libsqlite3.so"])
def test_static_rules_vec1_link_order(tmp_path, target):
    """Inspect the real Vec1 fragment after an earlier hook, one target at a time."""
    (tmp_path / "tsrc").mkdir()
    for path in ("tsrc/vec1.c", "sqlite3.h", "alpha.o"):
        (tmp_path / path).touch()
    # Print the variables visible to object recipes and to the final target.
    (tmp_path / "Makefile").write_text(r"""
libsqlite3.LIB = libsqlite3.a
libsqlite3.DLL = libsqlite3.so
LIBOBJ = sqlite3.o
T.link = gcc
T.compile = echo $@ / $(LIBOBJ) / $(T.link) /
libsqlite3.a libsqlite3.so sqlite3: alpha.o
libsqlite3.a libsqlite3.so: private LIBOBJ += alpha.o
sqlite3: private T.link += alpha.o
libsqlite3.a libsqlite3.so sqlite3:
	echo $@ / $(LIBOBJ) / $(T.link) / $^
""")
    objects = "vec1-dispatch.o vec1-avx2.o"
    output = subprocess.check_output(
        ["make", "-s", "--no-print-directory", "-f", "Makefile", "-f", BASE / "tool/vec1.mk",
         f"VEC1_OBJS={objects}", target], cwd=tmp_path, text=True, timeout=15,
    ).splitlines()
    assert sorted(line.split(" / ")[0] for line in output[:-1]) == sorted(objects.split())
    assert all(line.split(" / ")[1:3] == ["sqlite3.o", "gcc"] for line in output[:-1])
    inputs = f"alpha.o {objects}"
    library = "sqlite3.o" if target == "sqlite3" else f"sqlite3.o {inputs}"
    command = f"gcc {inputs}" if target == "sqlite3" else "gcc"
    assert output[-1] == f"{target} / {library} / {command} / {inputs}"


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.calls.append(self.path)
        if self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "/ok")
            self.end_headers()
            return
        code = {"/partial": 206, "/missing": 404}.get(self.path, 200)
        body = b"source"
        self.send_response(code)
        if self.path != "/no-type":
            self.send_header("Content-Type", "TeXt/HTML ; charset=utf-8" if self.path == "/html" else "application/octet-stream")
        self.send_header("Content-Length", str(len(body) + (3 if self.path == "/short" else 0)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture
def server():
    http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    http.calls = []
    thread = threading.Thread(target=http.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{http.server_port}", http.calls
    finally:
        http.shutdown()
        thread.join()
        http.server_close()


@pytest.mark.parametrize("bad", ["html", "partial", "missing", "short", "no-type"])
def test_download_rejects_then_recovers(tmp_path, server, bad):
    url, calls = server
    target = tmp_path / "cache/input"
    script = 'source "$1"; work=$2; download "$3" "$4"'
    assert shell(script, SOURCES, tmp_path, f"{url}/{bad}", target).returncode
    assert not target.exists()
    recovered = shell(script, SOURCES, tmp_path, f"{url}/redirect", target)
    assert recovered.returncode == 0, recovered.stderr
    assert target.read_bytes() == b"source"
    count = len(calls)
    assert shell(script, SOURCES, tmp_path, f"{url}/missing", target).returncode == 0
    assert len(calls) == count


def test_archive_requires_complete_source_root(tmp_path):
    archive = tmp_path / "src.zip"
    script = 'shopt -s nullglob; source "$1"; unpack_zip "$2" "$3" configure main.mk'
    with ZipFile(archive, "w") as zipfile:
        zipfile.writestr("sqlite/configure", "configure")
    assert shell(script, SOURCES, archive, tmp_path / "incomplete").returncode
    with ZipFile(archive, "a") as zipfile:
        zipfile.writestr("sqlite/main.mk", "rules")
    ok = shell(script, SOURCES, archive, tmp_path / "valid")
    assert ok.returncode == 0 and Path(ok.stdout.strip()).name == "sqlite"
    with ZipFile(archive, "a") as zipfile:
        zipfile.writestr("second/file", "data")
    assert shell(script, SOURCES, archive, tmp_path / "ambiguous").returncode


def test_file_helpers_match_msvc():
    other = BASE.parent / "MSVC/tool"
    if not other.exists():
        pytest.skip("standalone GCC checkout")
    for name in ("file_utils", "patch_sqlite_vec1", "patch_sqlite_misc_autoext",
                 "bundle_extra_src", "bundle_staged"):
        script = f"{name}.tcl"
        assert (BASE / "tool" / script).read_bytes() == (other / script).read_bytes()


def test_vec1_symlink_alias(tmp_path):
    tcl = shutil.which("tclsh") or shutil.which("jimsh")
    if not tcl:
        pytest.skip("requires tclsh or jimsh")
    source = tmp_path / "input.c"
    source.write_bytes(b"original")
    alias = tmp_path / "alias.c"
    alias.symlink_to(source)
    result = subprocess.run([tcl, BASE / "tool/patch_sqlite_vec1.tcl", source, alias],
                            cwd=tmp_path, text=True, capture_output=True, timeout=15)
    assert result.returncode != 0 and "must differ" in result.stderr
    assert alias.is_symlink() and source.read_bytes() == b"original"


def test_staged_writes_and_bundling(tmp_path):
    tcl = shutil.which("tclsh") or shutil.which("jimsh")
    if not tcl:
        pytest.skip("requires tclsh or jimsh")
    src = tmp_path / "demo.c"
    original = b'#include "demo.h"\r\n/* end */\n'
    src.write_bytes(original)
    (tmp_path / "demo.h").write_bytes(b"#define DEMO 1\n")
    dangling = tmp_path / "demo.c.0.tmp"
    dangling.symlink_to("missing")
    script = tmp_path / "fail.tcl"
    script.write_text("""
source [lindex $argv 0]
with_staged_file demo.c out {
    puts $out partial
    error "interrupted writer"
}
""")
    result = subprocess.run([tcl, script, BASE / "tool/file_utils.tcl"], cwd=tmp_path,
                            text=True, capture_output=True, timeout=15)
    assert result.returncode != 0 and "interrupted writer" in result.stderr
    assert src.read_bytes() == original
    subprocess.run([tcl, BASE / "tool/bundle_extra_src.tcl", "demo.c"], cwd=tmp_path,
                   check=True, timeout=15)
    assert b"#define DEMO 1" in src.read_bytes() and src.read_bytes().endswith(b"/* end */\n")
    assert dangling.is_symlink() and not dangling.exists()
    assert list(tmp_path.glob("*.tmp*")) == [dangling]


@pytest.mark.parametrize("staged", [False, True])
def test_bundle_shared_headers_and_cycle(tmp_path, staged):
    """Reject late cycles and expand shared dependencies for both roots."""
    tcl = shutil.which("tclsh") or shutil.which("jimsh")
    if not tcl:
        pytest.skip("requires tclsh or jimsh")
    files = {
        "main.c": '#include "first.h"\n#include "second.h"\n',
        "first.h": '#include "shared.h"\n',
        "second.h": '#include "shared.h"\n',
        "shared.h": '#include "sqlite3.h"\n#define SHARED 1\n',
        "last.c": '#include "loop.h"\n',
        "loop.h": '#include "last.c"\n',
    }
    for name, body in files.items():
        (tmp_path / name).write_text(body)

    def bundle():
        tool = "bundle_staged.tcl" if staged else "bundle_extra_src.tcl"
        return subprocess.run([tcl, BASE / "tool" / tool, "main.c", "last.c"],
                              cwd=tmp_path, text=True, capture_output=True, timeout=15,
                              env=dict(os.environ, BUNDLE_EXTRA_SRC_TRACE="1"))

    result = bundle()
    assert result.returncode != 0
    assert "last.c -> loop.h -> last.c" in result.stderr
    assert all((tmp_path / name).read_text() == body for name, body in files.items())
    (tmp_path / "loop.h").write_text('#include "shared.h"\n')
    result = bundle()
    assert result.returncode == 0, result.stderr
    scans = [line for line in result.stderr.splitlines() if line.startswith("scan ")]
    assert scans == ["scan main.c", "scan first.h", "scan shared.h", "scan second.h",
                     "scan last.c", "scan loop.h"]
    patched = result.stdout.splitlines()[:-1]
    if staged:
        assert patched == ["patched main.c", "patched last.c"]
        assert (tmp_path / "shared.h").read_text() == files["shared.h"]
    else:
        assert patched == [
            "patched shared.h", "patched first.h", "patched second.h", "patched main.c",
            "patched loop.h", "patched last.c",
        ]
    assert (tmp_path / "main.c").read_text().count("#define SHARED 1") == 2
    assert (tmp_path / "last.c").read_text().count("#define SHARED 1") == 1


def test_dispatcher_accepts_filenames_and_packed_source_lists(tmp_path):
    """Generate a toolchain-neutral dispatcher for both argument formats."""
    tclsh = shutil.which("tclsh") or shutil.which("jimsh")
    if not tclsh:
        pytest.skip("requires tclsh or jimsh")
    for name, module in [("two words.c", "Demo"), ("one.c", "One"), ("other.c", "Other")]:
        (tmp_path / name).write_text(f"int sqlite3{module}Init(sqlite3 *db){{return 0;}}\n")
    subprocess.run([tclsh, BASE / "tool/patch_sqlite_misc_autoext.tcl", "two words.c", "one.c other.c"],
                   cwd=tmp_path, check=True)
    dispatcher = (tmp_path / "misc_ext_init.c").read_text()
    header = dispatcher.split("*/", 1)[0]
    assert "patch_sqlite_misc_autoext.tcl" in header
    assert "sqlite3ExtraAutoExtInit" in header
    assert "nmake" not in header.lower()
    for module in ("Demo", "One", "Other"):
        assert f"rc = sqlite3{module}Init(db);" in dispatcher


@pytest.mark.parametrize("separate", [False, True])
@pytest.mark.parametrize(("earlier", "later", "key"), [
    ("Extension", "Extension", "sqlite3ExtensionInit"),
    ("FooBar", "Foo_Bar", "SQLITE_ENABLE_FOO_BAR"),
])
def test_dispatcher_rejects_conflicting_sources(tmp_path, separate, earlier, later, key):
    """Guard against collisions across directories, packed lists and successive hooks."""
    tcl = shutil.which("tclsh") or shutil.which("jimsh")
    if not tcl:
        pytest.skip("requires tclsh or jimsh")
    cmd = [tcl, BASE / "tool/patch_sqlite_misc_autoext.tcl"]
    for folder, stem in (("a", earlier), ("b", later)):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "plugin.c").write_text(
            f"int sqlite3{stem}Init(sqlite3 *db){{return 0;}}\n")
    if separate:
        subprocess.run([*cmd, "a/plugin.c"], cwd=tmp_path, check=True)
    before = {p: p.read_bytes() for p in tmp_path.rglob("*.c")}
    files = "b/plugin.c" if separate else "a/plugin.c b/plugin.c"
    result = subprocess.run([*cmd, files], cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode != 0
    assert all(s in result.stderr for s in ("a/plugin.c", "b/plugin.c", key)), result.stderr
    assert {p: p.read_bytes() for p in tmp_path.rglob("*.c")} == before


@pytest.mark.parametrize(("manager", "packages"), [
    ("apt-get", "libicu-dev zlib1g-dev"), ("dnf", "libicu-devel pkgconfig(zlib)")])
def test_install_only_missing_dependencies(tmp_path, manager, packages):
    def command(name, body):
        path = tmp_path / name
        path.write_text("#!/bin/sh\n" + body)
        path.chmod(0o755)

    command("sudo", 'exec "$@"\n')
    command("pkg-config", 'test -f "$STATE"\n')
    command(manager, """echo "$*" >> "$CALLS"
if test "$1" = install; then
    test "$FAIL" = 0 || exit 42
    : > "$STATE"
fi
""")
    calls = tmp_path / "calls"
    env = dict(os.environ, PATH=str(tmp_path), STATE=str(tmp_path / "present"), CALLS=str(calls), FAIL="0")
    script = 'source "$1"; USE_ICU=$2; SQLITE_EXTRA=$3; ensure_dependencies'
    assert shell(script, DEPENDENCIES, 0, 0, env=env).returncode == 0
    assert not calls.exists()
    assert shell(script, DEPENDENCIES, 1, 1, env=dict(env, FAIL="1")).returncode
    calls.unlink()
    for _ in range(2):
        result = shell(script, DEPENDENCIES, 1, 1, env=env)
        assert result.returncode == 0, result.stderr
    installs = [line for line in calls.read_text().splitlines() if line.startswith("install ")]
    assert len(installs) == 1 and installs[0].endswith(packages)


@pytest.mark.parametrize(("arguments", "settings", "reason"), [
    (["--preset", "unknown"], {}, "Unknown preset"),
    (["--preset", "full"], {"USE_ICU": "maybe"}, "must be 0 or 1"),
    ([], {"SQLITE_ENABLE_PBLOB": "yes"}, "SQLITE_ENABLE_PBLOB must be 0 or 1"),
    ([], {"SQLITE_ENABLE_VEC1": "yes"}, "SQLITE_ENABLE_VEC1 must be 0 or 1"),
    ([], {"VEC1_AVX2": "auto"}, "VEC1_AVX2 must be 0 or 1"),
    ([], {"SQLITE_ENABLE_ENVIRON": "yes"}, "SQLITE_ENABLE_ENVIRON must be 0 or 1"),
    ([], {"SQLITE_ENABLE_INFOSCHEMA": "invalid"}, "SQLITE_ENABLE_INFOSCHEMA must be 0 or 1"),
    ([], {"USE_ICU": "0", "SQLITE_ENABLE_ICUEX": "1"}, "ICUex requires"),
    ([], {"SQLITE_EXTRA": "0", "SQLITE_ENABLE_REGEXPMATCHES": "1"}, "RegexpMatches requires"),
    (["--preset", "bare"], {"USE_EXTRAS": "1"}, "ICUex requires"),
    (["--preset", "bare"], {"USE_EXTRAS": "1", "SQLITE_ENABLE_ICUEX": "0"}, "RegexpMatches requires"),
])
def test_invalid_configuration_precedes_download(tmp_path, arguments, settings, reason):
    root = tmp_path / "out"
    env = dict(os.environ, OUT_DIR=str(root), **settings)
    result = subprocess.run([BASE / "sqlite_build.sh", *arguments], env=env, capture_output=True, text=True)
    assert result.returncode and reason in result.stderr
    assert not (root / "cache").exists()


@pytest.mark.parametrize(("hook", "reason"), [
    ('add_source "$base/misc_ext_init.c" DEMO', "reserved"),
    ('add_plain_source "$base/misc_ext_init.c"', "reserved"),
    ('add_plain_source "$base/a.c"\nadd_header "$base/.extensions-ready"', "reserved"),
    ('add_plain_source "$base/a.c"\nadd_header "$base/.extension-sources"', "reserved"),
    ('add_plain_source "$base/a.h"', "C source"),
    ('add_header "$base/a.h"', "C source"),
    ('add_source "$base/a.h" A', "C source"),
    ('add_plain_source "$base/a.c"\nadd_header "$base/b.c"', "header"),
    ('add_plain_source "$base/a.c"\nadd_source other/a.c A', "Duplicate staged basename"),
    ('add_plain_source "$base/a.c"\nseparate_names+=(a.c)', "Duplicate staged basename"),
    ('add_plain_source "$base/a.c"\nadd_plain_source "$base/a.c"', "Duplicate staged basename"),
    ('add_plain_source "$base/a.c"\nadd_header a.h\nadd_header other/a.h', "Duplicate staged basename"),
    ('prepare_steps+=(stage_demo)', "C source"),
    ('separate_names+=(misc_ext_init.c)', "reserved"),
    ('separate_names+=(./misc_ext_init.c)', "reserved"),
    ('add_source "$base/a.c" A\nseparate_names+=(a.c)', "Duplicate staged basename"),
])
def test_dispatcher_names_checked_before_staging(tmp_path, hook, reason):
    """A colliding hook must not overwrite a source or remove a previous dispatcher."""
    driver = tmp_path / "sqlite_build.sh"
    shutil.copy2(BASE / driver.name, driver)
    shutil.copytree(BASE / "tool", tmp_path / "tool")
    (tmp_path / "sqlite_ext_demo.sh").write_text(hook + "\n")
    root = tmp_path / "out"
    staged = root / "build/tsrc/misc_ext_init.c"
    staged.parent.mkdir(parents=True)
    (root / ".sqlite-gcc-root").touch()
    staged.write_text("keep\n")
    result = subprocess.run([driver, "--preset", "bare"], capture_output=True, text=True,
                            env=dict(os.environ, OUT_DIR=str(root), USE_EXTRAS="1"))
    assert result.returncode and reason in result.stderr, result
    assert staged.read_text() == "keep\n" and not (root / "cache").exists()


@pytest.mark.parametrize("link", ["hardlink", "symlink"])
def test_staging_preserves_aliased_dispatcher(tmp_path, link):
    """Catch aliases before copying and after a hook supplies its own file."""
    staged = tmp_path / "tsrc"
    staged.mkdir()
    dispatcher = staged / "misc_ext_init.c"
    dispatcher.write_text("keep\n")
    original = tmp_path / "demo.c"
    original.write_text("new\n")
    alias = staged / original.name
    if link == "hardlink":
        os.link(dispatcher, alias)
    else:
        alias.symlink_to(dispatcher.name)
    for step in ("copy_extension_sources", "generate_extension_dispatcher"):
        result = shell(r'''
source "$1" --help
tsrc=$2
sources=("$3")
names=(demo.c)
"$4"
''', BASE / "sqlite_build.sh", staged, original, step)
        assert result.returncode and "regular staged copy" in result.stderr, result
        assert dispatcher.read_text() == "keep\n" and alias.samefile(dispatcher)


@pytest.mark.parametrize("target", ["other-input", "unrelated", "staged", "failed-copy"])
def test_copy_replaces_hard_links_without_writing_through_them(tmp_path, target):
    staged = tmp_path / "tsrc"
    staged.mkdir()
    one, two = tmp_path / "one.c", tmp_path / "two.c"
    one.write_bytes(b"one")
    two.write_bytes(b"two")
    original = two if target == "other-input" else tmp_path / "original"
    if original != two:
        original.write_bytes(b"keep")
    os.link(original, staged / one.name)
    if target == "staged":
        os.link(original, staged / two.name)
    if target == "failed-copy":
        two.unlink()
    result = shell(r'''
source "$1" --help
tsrc=$2
sources=("$3" "$4")
names=(one.c two.c)
copy_extension_sources
''', BASE / "sqlite_build.sh", staged, one, two)
    assert original.read_bytes() == (b"two" if original == two else b"keep")
    assert not list(staged.glob(".sources.*"))
    if target == "failed-copy":
        assert result.returncode and (staged / one.name).samefile(original)
    else:
        assert result.returncode == 0, result.stderr
        assert (staged / one.name).read_bytes() == b"one"
        assert (staged / two.name).read_bytes() == b"two"
        assert not (staged / one.name).samefile(original)
        assert not (staged / two.name).samefile(staged / one.name)


def test_static_callback_cannot_overwrite_linked_source(tmp_path):
    staged = tmp_path / "tsrc"
    staged.mkdir()
    source = tmp_path / "original.c"
    source.write_bytes(b"keep")
    os.link(source, staged / "static.c")
    result = shell(r'''
source "$1" --help
tsrc=$2
separate_names=(static.c)
copy_extension_sources
''', BASE / "sqlite_build.sh", staged)
    assert result.returncode and "separate regular staged copy" in result.stderr
    assert source.read_bytes() == b"keep" and source.samefile(staged / "static.c")


@pytest.mark.parametrize("registered,static", [(False, False), (True, False), (False, True), (True, True)])
def test_plain_staging_lifecycle(tmp_path, registered, static):
    """A missing header must trigger restaging even with a valid stamp and no dispatcher."""
    if not (shutil.which("tclsh") or shutil.which("jimsh")):
        pytest.skip("requires Tcl or Jim")
    tree = tmp_path / "tsrc"
    tree.mkdir()
    (tree / "sqlite3.h").write_text("core")
    (tmp_path / ".target_source").touch()
    (tmp_path / "helper file.c").write_text('#include "outer.h"\nint plain_add(int x){return x+OFFSET;}\n')
    (tmp_path / "outer.h").write_text('#include <offset.inc>\n')
    (tmp_path / "offset.inc").write_text("#define OFFSET 12\n")
    for stem in ("Demo", "Other"):
        (tmp_path / f"{stem}.c").write_text(f"int sqlite3{stem}Init(sqlite3 *db){{return 0;}}\n")
    result = shell(r'''
source "$1/sqlite_build.sh" --help
base=$1
source "$base/tool/sources.sh"
build=$2
work=$2
tsrc=$build/tsrc
extension_stamp=$tsrc/.extensions-ready
make_sqlite() { [[ $1 == .target_source ]]; }
select_tcl_interpreter() { tcl=$(command -v tclsh || command -v jimsh); }
stage_other() { cp "$build/Other.c" "$tsrc/"; }
if [[ $4 == True ]]; then
    macros+=(OTHER)
    separate_names+=(Other.c)
    prepare_steps+=(stage_other)
fi
add_plain_source "$build/helper file.c"
add_header "$build/outer.h"
add_header "$build/offset.inc"
if [[ $3 == True ]]; then add_source "$build/Demo.c" DEMO; fi
validate_extension_names
finalize_extension_list
printf 'input=%s\n' "${extra_src[@]}"
printf 'option=%s\n' "${options[@]}"
prepare_target_sources
[[ -f $extension_stamp ]]
if extensions_need_staging; then die "unexpected restaging"; fi
rm "$tsrc/offset.inc"
extensions_need_staging
prepare_target_sources
[[ -s $tsrc/offset.inc ]]
''', BASE, tmp_path, str(registered), str(static))
    assert result.returncode == 0, result
    expected = (["misc_ext_init.c"] if registered or static else []) + (["Demo.c"] if registered else [])
    lines = result.stdout.splitlines()
    assert [line for line in lines if line.startswith("input=")] == [
        "input=tsrc/" + name for name in [*expected, "helper file.c"]
    ]
    assert result.stdout.count("-DSQLITE_EXTRA_AUTOEXT=") == int(registered or static)
    assert "-DSQLITE_ENABLE_PLAIN" not in result.stdout
    registry = tree / "misc_ext_init.c"
    assert registry.exists() == (registered or static)
    if registry.exists():
        dispatch = registry.read_text()
        assert dispatch.count("rc = sqlite3") == int(registered) + int(static)
        assert "helper" not in dispatch.lower()
    assert "#define OFFSET 12" in (tree / "helper file.c").read_text()
    assert "offset.inc" in (tree / ".extension-sources").read_text()


@pytest.mark.parametrize(("guards", "error"), [
    ("ALPHA ALPHA GAMMA", "Duplicate extension guard"),
    ("BETA ALPHA GAMMA", "alpha.c"),
    ("ALPHA GAMMA BETA", "beta.c"),
    ("ALPHA BETA", "guard count"),
    ("ALPHA BETA GAMMA", None),
])
def test_dispatcher_checks_each_hook_guard(tmp_path, guards, error):
    """A static hook can register between two amalgamated sources."""
    tcl = shutil.which("jimsh") or shutil.which("tclsh")
    if not tcl:
        pytest.skip("requires jimsh or tclsh")
    for name in ("alpha", "beta", "gamma"):
        (tmp_path / f"{name}.c").write_text(
            f"int sqlite3{name.title()}Init(sqlite3 *db){{return 0;}}\n")
    result = shell(r'''
source "$1/sqlite_build.sh" --help
base=$1
tsrc=$2
tcl=$3
source "$base/tool/sources.sh"
add_source alpha.c "$4"
macros+=("$5")
separate_names+=(beta.c)
add_source gamma.c "${6:-GAMMA}"
if (( $# == 5 )); then unset 'macros[2]'; fi
validate_extension_names
generate_extension_dispatcher
''', BASE, tmp_path, tcl, *guards.split())
    dispatcher = tmp_path / "misc_ext_init.c"
    if error:
        assert result.returncode != 0 and error in result.stderr, result
        assert not dispatcher.exists()
        assert all("_Standalone" not in f.read_text() for f in tmp_path.glob("*.c"))
    else:
        assert result.returncode == 0, result.stderr
        assert dispatcher.read_text().count("rc = sqlite3") == 3


def test_dispatcher_on_a_small_stack(tmp_path):
    """Exercise the shared Windows scanner with the 1 MiB stack used by MSVC."""
    tcl = shutil.which("jimsh") or shutil.which("tclsh")
    if not tcl:
        pytest.skip("requires jimsh or tclsh")
    src = tmp_path / "series.c"
    prefix = "/*\n" + ("** A long source header with a 'quote' and a slash /.\n" * 512) + "*/\n"
    src.write_text(prefix + "int sqlite3SeriesInit(sqlite3 *db){return 0;}\n")
    result = shell('cd "$1"; shift; ulimit -c 0; ulimit -s 1024; exec "$@"',
                   tmp_path, tcl, BASE / "tool/patch_sqlite_misc_autoext.tcl", src.name)
    assert result.returncode == 0, result
    assert src.read_text().startswith(prefix)
    assert "sqlite3SeriesInit(db)" in (tmp_path / "misc_ext_init.c").read_text()


def test_dispatcher_definition_and_retry(tmp_path):
    tcl = shutil.which("tclsh") or shutil.which("jimsh")
    if not tcl:
        pytest.skip("requires tclsh or jimsh")
    cmd = [tcl, BASE / "tool/patch_sqlite_misc_autoext.tcl"]
    source = tmp_path / "demo.c"
    original = r'''#include <sqlite3ext.h> /* public interface */
SQLITE_EXTENSION_INIT1
/* int sqlite3_ghost_init(void) {} */
int sqlite3DemoInit(sqlite3 *db);
int sqlite3_demo_init( /* loader */ sqlite3 *db, char **msg, const sqlite3_api_routines *api){
    if (db) SQLITE_EXTENSION_INIT2(api);
    if (!db) (void)msg;
    (void)msg; /* (void)pzErrMsg; */ return register_name("csv(void)pzErrMsg;demo");
}
'''
    source.write_text(original)
    subprocess.run([*cmd, source.name], cwd=tmp_path, check=True)
    patched = source.read_text()
    assert "sqlite3DemoInitBody(db, msg, api)" in patched
    assert "sqlite3_free(zError);" in patched
    assert patched.endswith(original[original.index("{\n    if"):])
    dispatcher = tmp_path / "misc_ext_init.c"
    assert "sqlite3DemoInit(db)" in dispatcher.read_text()
    before = dispatcher.read_bytes()
    subprocess.run([*cmd, source], cwd=tmp_path, check=True)
    assert source.read_text() == patched and dispatcher.read_bytes() == before

    alias = tmp_path / "alias.c"
    alias.symlink_to(source.name)
    hardlink = tmp_path / "reserved.c"
    os.link(dispatcher, hardlink)
    for args in [[], [alias], [source, alias], [alias, source], [dispatcher], [hardlink]]:
        result = subprocess.run([*cmd, *args], cwd=tmp_path, capture_output=True, text=True)
        assert result.returncode and result.stderr
        assert dispatcher.read_bytes() == before and source.read_text() == patched
        assert alias.is_symlink()
    source.unlink()
    for content in [None, "int sqlite3DemoInit(sqlite3 *db);", original.replace("char **", "char *")]:
        if content is not None:
            source.write_text(content)
        result = subprocess.run([*cmd, source], cwd=tmp_path, capture_output=True, text=True)
        assert result.returncode and source.name in result.stderr
        assert dispatcher.read_bytes() == before


def test_clean_preserves_unmanaged_directory(tmp_path):
    valuable = tmp_path / "build"
    valuable.mkdir()
    result = subprocess.run([BASE / "sqlite_build.sh", "clean"], env=dict(os.environ, OUT_DIR=str(tmp_path)),
                            capture_output=True, text=True)
    assert result.returncode and valuable.is_dir()


def test_help_precedes_preset_validation_and_output_creation(tmp_path):
    root = tmp_path / "missing"
    result = subprocess.run([BASE / "sqlite_build.sh", "--preset", "unused", "--help"],
                            env=dict(os.environ, OUT_DIR=str(root)), capture_output=True, text=True, check=True)
    assert result.stdout.startswith("Usage: sqlite_build.sh") and not root.exists()


def test_clean_missing_root_does_not_create_it(tmp_path):
    root = tmp_path / "missing"
    subprocess.run([BASE / "sqlite_build.sh", "clean"], env=dict(os.environ, OUT_DIR=str(root)), check=True)
    assert not root.exists()


def test_clean_managed_root_retains_cache_and_user_files(tmp_path):
    (tmp_path / ".sqlite-gcc-root").touch()
    (tmp_path / "cache").mkdir()
    (tmp_path / "cache/sqlite.zip").write_bytes(b"archive")
    (tmp_path / "notes").write_text("keep")
    (tmp_path / "build").mkdir()
    subprocess.run([BASE / "sqlite_build.sh", "clean"], env=dict(os.environ, OUT_DIR=str(tmp_path)), check=True)
    assert not (tmp_path / "build").exists()
    assert (tmp_path / "cache/sqlite.zip").read_bytes() == b"archive"
    assert (tmp_path / "notes").read_text() == "keep"


@pytest.mark.parametrize(("command", "status"), [
    ("exit 73", 73),
    ('kill -TERM "$BUILD_PROCESS_ID"', 143),
])
def test_workspace_cleanup_preserves_exit_status(tmp_path, command, status):
    root = tmp_path / "out"
    (root / "cache").mkdir(parents=True)
    (root / "cache/sqlite.zip").write_bytes(b"cached")
    digest = tmp_path / "sha256sum"
    digest.write_text(f"#!/bin/sh\n{command}\n")
    digest.chmod(0o755)
    env = dict(os.environ, OUT_DIR=str(root), PATH=f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    # exec keeps the driver's PID available to the signal-injecting child.
    result = subprocess.run(["bash", "-c", 'export BUILD_PROCESS_ID=$$; exec "$@"', "test",
                             BASE / "sqlite_build.sh", "--preset", "bare"], env=env)
    assert result.returncode == status
    assert not list(root.glob(".work.*"))
    assert (root / "cache/sqlite.zip").read_bytes() == b"cached"


@pytest.fixture
def fp16_stage(tmp_path):
    """Run the PBLOB callback independently of the driver's normal preflight."""
    with ZipFile(tmp_path / "fp16_master.zip", "w") as archive:
        for name in ("fp16.h", "fp16/fp16.h", "fp16/macros.h", "fp16/bitcasts.h"):
            archive.writestr("FP16-master/include/" + name, "new")

    def stage(mode="install"):
        return shell(r'''
source "$1/sqlite_build.sh" --help
base=$1
cache=$2
work=$2/work
mkdir -p "$work"
tsrc=$2/tsrc
load_build_helpers
hook_owner=sqlite_ext_pblob.sh
SQLITE_ENABLE_PBLOB=1
source "$base/sqlite_ext_pblob.sh"
validate_extension_names
mode=$3
if [[ $mode == claim ]]; then claim_extension_names; exit; fi
mv() {
    if [[ $3 == */include/"$mode" ]]; then return 1; fi
    command mv "$@"
}
stage_fp16_headers
''', BASE, tmp_path, mode)

    return stage


@pytest.mark.parametrize("link", ["file", "hard-child", "subtree", "staging"])
def test_fp16_never_writes_through_staged_links(tmp_path, link, fp16_stage):
    outside = tmp_path / "outside"
    outside.mkdir()
    original = outside / "macros.h"
    original.write_bytes(b"original")
    tsrc = tmp_path / "tsrc"
    if link == "staging":
        tsrc.symlink_to(outside, target_is_directory=True)
    else:
        tsrc.mkdir()
        assert fp16_stage("claim").returncode == 0
    if link == "subtree":
        (tsrc / "fp16").symlink_to(outside, target_is_directory=True)
    elif link != "staging":
        (tsrc / "fp16").mkdir()
        os.link(original, tsrc / "fp16/macros.h")
        if link == "file":
            (tsrc / "fp16.h").symlink_to(original)
        else:
            os.link(original, tsrc / "fp16.h")
    result = fp16_stage()
    assert list(outside.iterdir()) == [original]
    assert original.read_bytes() == b"original"
    if link == "hard-child":
        assert result.returncode == 0, result.stderr
        assert (tsrc / "fp16/macros.h").read_bytes() == b"new"
        assert (tsrc / "fp16.h").read_bytes() == b"new"
    else:
        assert result.returncode and "Invalid FP16 staging" in result.stderr


@pytest.mark.parametrize("name", ["fp16", "fp16.h"])
def test_fp16_requires_both_reservations(tmp_path, name, fp16_stage):
    tree = tmp_path / "tsrc"
    tree.mkdir()
    path = tree / name
    if name == "fp16":
        path.mkdir()
        path = path / "macros.h"
    path.write_bytes(b"core")
    result = fp16_stage("claim")
    assert result.returncode and "already owned by SQLite" in result.stderr
    assert list(tree.iterdir()) == [tree / name]
    for record in (None, b"foreign"):
        if record:
            (tree / ".extension-sources").write_bytes(record)
        result = fp16_stage()
        assert result.returncode and "ownership" in result.stderr
        assert path.read_bytes() == b"core"
        assert not (tree / ("fp16" if name == "fp16.h" else "fp16.h")).exists()


@pytest.mark.parametrize("failure", ["fp16", "fp16.h"])
@pytest.mark.parametrize("refresh", [False, True])
def test_fp16_install_rollback_and_retry(tmp_path, failure, refresh, fp16_stage):
    tree = tmp_path / "tsrc"
    tree.mkdir()
    assert fp16_stage("claim").returncode == 0
    record = (tree / ".extension-sources").read_bytes()
    assert b"sqlite_ext_pblob.sh" in record and b"fp16_master.zip" in record
    header, child = tree / "fp16.h", tree / "fp16/macros.h"
    if refresh:
        assert fp16_stage().returncode == 0
        header.write_bytes(b"old")
        child.write_bytes(b"older")
    result = fp16_stage(failure)
    assert result.returncode and "Cannot install" in result.stderr
    if refresh:
        assert (header.read_bytes(), child.read_bytes()) == (b"old", b"older")
    else:
        assert not header.exists() and not child.parent.exists()
    assert not list(tree.glob(".fp16.*"))
    assert fp16_stage("claim").returncode == 0
    assert fp16_stage().returncode == 0
    assert (header.read_bytes(), child.read_bytes()) == (b"new", b"new")
    assert (tree / ".extension-sources").read_bytes() == record


@pytest.mark.parametrize("item", ["vec1.c", "demo.c", "misc_ext_init.c", "tsrc", "hard", "warm"])
def test_staging_checks_warm_tree_before_compilation(tmp_path, item):
    """A valid stamp must not allow a linked source, dispatcher or staging root."""
    tree = tmp_path / "tsrc"
    tree.mkdir()
    (tree / "sqlite3.h").write_text("header")
    (tmp_path / ".target_source").touch()
    outside = tmp_path / "outside"
    outside.write_text("untouched")
    result = shell(r'''
source "$1/sqlite_build.sh" --help
work=$2
build=$2
tsrc=$build/tsrc
extension_stamp=$tsrc/.extensions-ready
macros=(DEMO VEC1)
names=(demo.c)
separate_names=(vec1.c)
guard_sources=(demo.c vec1.c)
extra_src=(tsrc/demo.c tsrc/misc_ext_init.c)
make_sqlite() { [[ $1 == .target_source ]]; }
copy_extension_sources() { die 'unexpected restaging'; }
claim_extension_names
for f in demo.c vec1.c misc_ext_init.c; do echo regular > "$tsrc/$f"; done
mark_extensions_ready
case $3 in
  tsrc) mv "$tsrc" "$build/other"; ln -s other "$tsrc" ;;
  hard) ln -f "$build/outside" "$tsrc/demo.c" ;;
  warm) ;;
  *) ln -sf "$build/outside" "$tsrc/$3" ;;
esac
prepare_target_sources
''', BASE, tmp_path, item)
    assert (result.returncode == 0) == (item == "warm"), result
    assert "unexpected restaging" not in result.stderr
    if item != "warm":
        assert "regular" in result.stderr
    assert outside.read_text() == "untouched"


@pytest.mark.parametrize("static", [False, True])
def test_staging_reserves_core_before_copy_or_callbacks(tmp_path, static):
    root = tmp_path / "tsrc"
    root.mkdir()
    (root / "main.c").write_text("core")
    result = shell(r'''
source "$1/sqlite_build.sh" --help
source "$1/tool/sources.sh"
tsrc=$2/tsrc
work=$2
build=$2
extension_stamp=$tsrc/.extensions-ready
add_source demo.c DEMO
if [[ $3 == True ]]; then
    separate_names+=(main.c)
    macros+=(MAIN)
else
    add_source main.c MAIN
fi
validate_extension_names
prepare_target_tree() { :; }
copy_extension_sources() { die 'unexpected copy'; }
prepare_target_sources
''', BASE, tmp_path, str(static))
    assert result.returncode and "owned by SQLite: main.c" in result.stderr
    assert (root / "main.c").read_text() == "core"
    assert not (root / "demo.c").exists()


@pytest.mark.parametrize("shape", ["diamond", "inactive-first", "two-roots"])
@pytest.mark.parametrize("tool", ["bundle_extra_src.tcl", "bundle_staged.tcl"])
def test_bundle_once_compiles_across_include_sites(tmp_path, shape, tool):
    """Only the preprocessor knows which occurrence will actually be active."""
    tcl = shutil.which("tclsh") or shutil.which("jimsh")
    if not tcl or not shutil.which("gcc"):
        pytest.skip("requires Tcl or Jim and GCC")
    header = b"#pragma once\r\nstatic int demo(void){return 17;}\r\n"
    (tmp_path / "shared.h").write_bytes(header)
    for name in ("left", "right"):
        (tmp_path / f"{name}.h").write_text('#include "shared.h"\n')
    left = '#include "left.h"\n'
    if shape == "inactive-first":
        left = "#if 0\n" + left + "#endif\n"
    roots = [tmp_path / "a.c"]
    right = '#include "right.h"\nint use(void){return demo();}\n'
    if shape == "two-roots":
        roots.append(tmp_path / "b.c")
        roots[0].write_text(left)
        roots[1].write_text(right)
    else:
        roots[0].write_text(left + right)
    for root in roots:
        subprocess.run([tcl, BASE / "tool" / tool, root.name],
                       check=True, cwd=tmp_path, timeout=15)
    merged = b"\n".join(p.read_bytes() for p in roots)
    assert b"#pragma once" not in merged and b"#include" not in merged
    assert (tmp_path / "shared.h").read_bytes() == header
    subprocess.run(["gcc", "-x", "c", "-Werror=implicit-function-declaration",
                    "-fsyntax-only", "-"], input=merged, cwd=tmp_path, check=True, timeout=15)


@pytest.mark.parametrize("item", ["source", "header", "after-callback", "callback-failure"])
def test_plain_hook_cannot_reuse_or_bundle_linked_inputs(tmp_path, item):
    """Enforce private copies after callbacks and when reusing plain-only builds."""
    tree = tmp_path / "tsrc"
    tree.mkdir()
    origin = tmp_path / "source.c"
    origin.write_text('#include "local.h"\n')
    header = tmp_path / "local.h"
    header.write_text('#include "sqlite3.h"\n')
    result = shell(r'''
source "$1/sqlite_build.sh" --help
base=$1
source "$base/tool/sources.sh"
build=$2
work=$2
tsrc=$build/tsrc
extension_stamp=$tsrc/.extensions-ready
prepare_target_tree() { :; }
select_tcl_interpreter() { die_if_bundled() { die 'unexpected bundle'; }; tcl=die_if_bundled; }
add_plain_source "$build/source.c"
add_header "$build/local.h"
validate_extension_names
finalize_extension_list
claim_extension_names
case $3 in
    source|header)
        cp "$build/source.c" "$build/local.h" "$tsrc/"
        if [[ $3 == header ]]; then
            ln -f "$build/local.h" "$tsrc/local.h"
        else
            ln -sf "$build/source.c" "$tsrc/source.c"
        fi
        mark_extensions_ready
        ;;
    after-callback)
        replace_header() { ln -f "$build/local.h" "$tsrc/local.h"; }
        prepare_steps+=(replace_header)
        ;;
    callback-failure)
        prepare_steps+=(false)
        ;;
esac
prepare_target_sources
''', BASE, tmp_path, item)
    assert result.returncode != 0 and "unexpected bundle" not in result.stderr, result
    if item != "callback-failure":
        assert "regular staged copy" in result.stderr, result
    if item in {"after-callback", "callback-failure"}:
        assert not (tree / ".extensions-ready").exists()
    assert header.read_text() == '#include "sqlite3.h"\n'
    assert origin.read_text() == '#include "local.h"\n'


@pytest.mark.parametrize("order", ["before", "after"])
@pytest.mark.parametrize("name", ["fp16", "fp16.h"])
def test_plain_header_and_pblob_reserve_the_same_namespace(tmp_path, name, order):
    harness = tmp_path / "harness"
    harness.mkdir()
    for filename in ("sqlite_build.sh", "sqlite_ext_pblob.sh"):
        shutil.copy2(BASE / filename, harness)
    shutil.copytree(BASE / "tool", harness / "tool")
    hook = harness / ("sqlite_ext_a.sh" if order == "before" else "sqlite_ext_z.sh")
    hook.write_text('add_plain_source "$base/helper.c"\n' + f'add_header "$base/{name}"\n')
    root = tmp_path / "root"
    env = dict(os.environ, USE_EXTRAS="1", OUT_DIR=str(root), SQLITE_ENABLE_PBLOB="1")
    result = subprocess.run([harness / "sqlite_build.sh", "--preset", "bare"],
                            env=env, capture_output=True, text=True)
    assert result.returncode and f"Duplicate staged basename: {name}" in result.stderr, result
    assert not (root / "cache").exists()


@pytest.mark.parametrize("declared", [False, True])
def test_driver_only_rewrites_selected_roots(tmp_path, declared):
    tcl = shutil.which("tclsh") or shutil.which("jimsh")
    if not tcl:
        pytest.skip("requires Tcl or Jim")
    (tmp_path / "root.c").write_bytes(b'#include "extra.h"\n')
    (tmp_path / "extra.h").write_bytes(b'#include "os.h"\r\n')
    (tmp_path / "os.h").write_bytes(b'#include "os_setup.h"\n')
    (tmp_path / "os_setup.h").write_bytes(b'#define HAVE_OS 1\n')
    before = {p: p.read_bytes() for p in tmp_path.glob("*.h")}
    result = shell(r'''
source "$1/sqlite_build.sh" --help
base=$1
tsrc=$2
tcl=$3
plain_names=(root.c)
if [[ $4 == True ]]; then header_names=(extra.h); fi
bundle_extension_headers
''', BASE, tmp_path, tcl, str(declared))
    assert result.returncode == 0, result.stderr
    assert b"#define HAVE_OS 1" in (tmp_path / "root.c").read_bytes()
    assert {p: p.read_bytes() for p in tmp_path.glob("*.h")} == before
