"""Check staged initializer conversion and the registry shared by MSVC hooks."""

from pathlib import Path
import shutil
import subprocess

import pytest


BASE = Path(__file__).resolve().parents[1]
PATCHER = BASE / "tool/patch_sqlite_misc_autoext.tcl"


@pytest.fixture
def patch(tmp_path):
    jim = BASE / "out/build/jimsh0.exe"
    tcl = str(jim) if jim.is_file() else shutil.which("tclsh")
    if not tcl:
        pytest.skip("requires jimsh0.exe or tclsh")

    def run(*files, errors=()):
        result = subprocess.run([tcl, PATCHER, *files], cwd=tmp_path, text=True,
                                capture_output=True, timeout=15)
        if errors:
            assert result.returncode != 0
            for part in errors:
                assert part in result.stderr, result.stderr
        else:
            assert result.returncode == 0, result.stderr

    return run


def loadable(stem, separator=" "):
    return f"""#include "sqlite3ext.h"
SQLITE_EXTENSION_INIT1
int sqlite3_{stem}_init(sqlite3 *db, char **pzErrMsg, const sqlite3_api_routines *pApi){{
  int rc = SQLITE_OK;
  SQLITE_EXTENSION_INIT2(pApi);
  (void)pzErrMsg;{separator}/* keep */ rc = register_module(db);
  return rc;
}}
"""


@pytest.mark.parametrize("separator", [" ", "\n  "], ids=["inline", "separate"])
def test_preserve_registration(tmp_path, patch, separator):
    """Both wrappers share the entire original body, including casts and comments."""
    src = tmp_path / "rot13.c"
    original = loadable("rot", separator)
    src.write_text(original)
    patch(src.name)
    result = src.read_text()
    assert result.count("int sqlite3_rot_init(") == 1
    assert result.count("int sqlite3RotInit(sqlite3 *db)") == 1
    assert "sqlite3RotInitBody(db, &zError, 0)" in result
    assert "sqlite3_free(zError);" in result
    assert "return sqlite3RotInitBody(db, pzErrMsg, pApi);" in result
    assert result.endswith(original[original.index("{"):])
    assert "SQLITE_ENABLE_ROT\n" in (tmp_path / "misc_ext_init.c").read_text()


@pytest.mark.parametrize("eol", ["\n", "\r\n"], ids=["lf", "crlf"])
def test_multiline_comment_in_macro(tmp_path, patch, eol):
    """A block comment cannot end a directive and expose a fake initializer."""
    demo = tmp_path / "demo.c"
    macro = ("#define EXAMPLE /* first\nsecond */ "
             "int sqlite3GhostInit(sqlite3 *db){return 0;}\n")
    original = macro.replace("\n", eol).encode()
    demo.write_bytes(original)
    patch(demo.name, errors=("no supported initializer",))
    assert demo.read_bytes() == original
    assert not (tmp_path / "misc_ext_init.c").exists()
    demo.write_bytes(original + loadable("demo").replace("\n", eol).encode())
    patch(demo.name)
    assert demo.read_text().startswith(macro)
    dispatcher = (tmp_path / "misc_ext_init.c").read_text()
    assert "sqlite3DemoInit(db)" in dispatcher and "Ghost" not in dispatcher


def test_match_definitions_only(tmp_path, patch):
    """Ignore prototypes, directives, comments and literals. Preserve the original tokens."""
    src = tmp_path / "demo.c"
    preamble = r'''/* int sqlite3_ghost_init(void) { } */
// int sqlite3GhostInit(sqlite3 *db) { }
#define EXAMPLE int sqlite3OtherInit(sqlite3 *db) { }
static const char *example = "int sqlite3_bad_init(void) { \" }";
int sqlite3DemoInit(sqlite3 *db);
int sqlite3_forward_init(sqlite3 *, char **, const sqlite3_api_routines *);
static void helper(char **pzErrMsg){ (void)pzErrMsg; }
'''
    original = preamble + loadable("demo").replace(
        '#include "sqlite3ext.h"', '#include <sqlite3ext.h> /* public API */'
    ).replace("demo_init(", "demo_init( /* loader */ ").replace(
        "/* keep */", '/* keep (void)pzErrMsg; */ const char *s = "csv(void)pzErrMsg;demo";'
    ).replace("pzErrMsg", "errOut", 2).replace("pApi", "api")
    src.write_text(original)
    patch(src.name)
    result = src.read_text()
    assert result.startswith(preamble)
    assert "return sqlite3DemoInitBody(db, errOut, api);" in result
    assert result.endswith(original[original.index("{\n  int rc"):])
    assert "sqlite3DemoInit(db)" in (tmp_path / "misc_ext_init.c").read_text()
    patch(src.name)
    assert src.read_text() == result


@pytest.mark.parametrize("eol", ["\n", "\r\n"], ids=["lf", "crlf"])
def test_long_comments_and_literals(tmp_path, patch, eol):
    """Long tokens must not exhaust the bootstrap Jim stack or expose false definitions."""
    padding = "x" * 65536
    fake = "int sqlite3GhostInit(sqlite3 *db){return 0;}"
    prefix = (
        f"/* {padding} {fake} **//**/\n"
        f"// {padding} \\\n{fake}\n"
        f"#define EXAMPLE \\\n{fake}\n"
        + r"""static const char quote = '\'';""" + "\n"
        + r'static const char *msg = "a\"' + padding + fake + r'\\";' + "\n"
    )
    src = tmp_path / "long.c"
    src.write_bytes((prefix + loadable("demo")).replace("\n", eol).encode("ascii"))
    patch(src.name)
    result = src.read_text()
    assert result.startswith(prefix)
    assert "int sqlite3DemoInit(sqlite3 *db)" in result
    dispatcher = (tmp_path / "misc_ext_init.c").read_text()
    assert "sqlite3DemoInit(db)" in dispatcher and "Ghost" not in dispatcher
    patch(src.name)
    assert src.read_text() == result


def test_windows_export_only_on_loadable_branch(tmp_path, patch):
    src = tmp_path / "win.c"
    decoration = "#ifdef _WIN32\n__declspec(dllexport)\n#endif\n/* export */\n"
    src.write_text(loadable("win").replace("int sqlite3_win_init", decoration + "int sqlite3_win_init"))
    patch(src.name)
    result = src.read_text()
    assert result.count(decoration) == 1
    assert result.index("int sqlite3WinInit(") < result.index("#else") < result.index(decoration)
    assert result.index(decoration) < result.index("int sqlite3_win_init(")


@pytest.mark.parametrize(("source", "reason"), [
    ("int sqlite3DemoInit(sqlite3 *db);", "no supported"),
    ("int sqlite3DemoInit(int db){ return db; }", "core signature"),
    ("int sqlite3DemoInit(sqlite3 *db){", "unterminated"),
    (loadable("a") + "/* open", "unterminated block comment"),
    (loadable("a") + 'const char *msg = "open', "unterminated quoted literal"),
    ("static int sqlite3DemoInit(sqlite3 *db){ return 0; }", "unsupported declaration"),
    (loadable("a") + loadable("b"), "ambiguous"),
    (loadable("a") + "int sqlite3BInit(sqlite3 *db){return 0;}", "mismatched"),
    (loadable("a").replace("char **", "char *"), "loader signature"),
    (loadable("a").replace('sqlite3ext.h', 'other.h'), "sqlite3ext.h"),
    (loadable("a").replace("SQLITE_EXTENSION_INIT1", ""), "INIT1"),
    (loadable("a").replace("SQLITE_EXTENSION_INIT2(pApi);", ""), "INIT2"),
    (loadable("a").replace("return rc;", "return pApi->libversion_number();"), "dedicated adapter"),
    (loadable("a") + "\nint sqlite3AInitBody;", "reserved helper"),
    (loadable("a").rstrip()[:-1], "unterminated"),
])
def test_invalid_definition_aborts_group(tmp_path, patch, source, reason):
    (tmp_path / "good.c").write_text(loadable("good"))
    (tmp_path / "bad.c").write_text(source)
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    patch("good.c", "bad.c", errors=("bad.c", reason))
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == before


@pytest.mark.parametrize("spelling", ["misc_ext_init.c", "./misc_ext_init.c", "absolute"])
def test_reserved_output_path(tmp_path, patch, spelling):
    output = tmp_path / "misc_ext_init.c"
    output.write_text(loadable("csv"))
    before = output.read_bytes()
    patch(output if spelling == "absolute" else spelling, errors=("misc_ext_init.c", "reserved"))
    assert output.read_bytes() == before


def test_reject_final_link_before_installation(tmp_path, patch):
    actual = tmp_path / "real.c"
    alias = tmp_path / "alias.c"
    actual.write_text(loadable("real"))
    before = actual.read_bytes()
    try:
        alias.symlink_to(actual.name)
    except OSError:
        pytest.skip("symlinks unavailable")
    for args in [(alias,), (alias,), (actual, alias), (alias, actual)]:
        patch(*args, errors=("alias.c", "symbolic link"))
        assert actual.read_bytes() == before and alias.is_symlink()
        assert not (tmp_path / "misc_ext_init.c").exists()


def test_failed_rescan_cannot_reuse_old_registration(tmp_path, patch):
    (tmp_path / "other.c").write_text(loadable("other"))
    patch("other.c")
    src = tmp_path / "retry.c"
    src.write_text(loadable("retry"))
    patch(src.name)
    dispatcher = tmp_path / "misc_ext_init.c"
    saved = dispatcher.read_bytes()
    assert b"sqlite3OtherInit(db)" in saved
    patch(errors=("Usage:",))
    src.unlink()
    patch(src.name, errors=("retry.c",))
    src.write_text("/* no initializer */\n")
    patch(src.name, errors=("retry.c", "no supported"))
    assert dispatcher.read_bytes() == saved
    src.write_text(loadable("retry"))
    patch(src.name)
    assert dispatcher.read_bytes() == saved


@pytest.mark.parametrize("split", [False, True], ids=["one-group", "successive-hooks"])
@pytest.mark.parametrize(("first", "second", "symbols"), [
    (loadable("extension"), loadable("extension"),
     ("sqlite3ExtensionInit", "SQLITE_ENABLE_EXTENSION")),
    (loadable("json2_text"), "int sqlite3Json2TextInit(sqlite3 *db){return 0;}\n",
     ("sqlite3Json2TextInit", "SQLITE_ENABLE_JSON2_TEXT", "SQLITE_ENABLE_JSON2TEXT")),
    ("int sqlite3ABCInit(sqlite3 *db){return 0;}\n", loadable("abc"),
     ("sqlite3ABCInit", "sqlite3AbcInit", "SQLITE_ENABLE_ABC")),
], ids=["generic", "same-symbol", "same-guard"])
def test_collision_before_writes(tmp_path, patch, split, first, second, symbols):
    """One invocation and successive hooks must reject the same conflicts."""
    (tmp_path / "first.c").write_text(first)
    (tmp_path / "second.c").write_text(second)
    (tmp_path / "other.c").write_text(loadable("other"))
    if split:
        patch("first.c")
    inputs = ["other.c", "second.c"] if split else ["first.c", "other.c", "second.c"]
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    patch(*inputs, errors=("first.c", "second.c", *symbols))
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == before


def test_repeated_source_preserves_guard(tmp_path, patch):
    """A relative or absolute spelling of the same input is a safe retry."""
    src = tmp_path / "two words.c"
    src.write_text(loadable("json2_text"))
    other = tmp_path / "other.c"
    other.write_text(loadable("other"))
    patch(src.name)
    patch(other.name)
    dispatcher = tmp_path / "misc_ext_init.c"
    before = {p: p.read_bytes() for p in (src, other, dispatcher)}
    patch(src, "./two words.c", other.name)
    assert {p: p.read_bytes() for p in before} == before
    text = dispatcher.read_text()
    assert text.count("rc = sqlite3Json2TextInit(db);") == 1
    assert "#ifdef SQLITE_ENABLE_JSON2_TEXT\n" in text
    assert "#ifdef SQLITE_ENABLE_JSON2TEXT\n" not in text
    assert str(tmp_path) not in text


def test_existing_declaration_without_source(tmp_path, patch):
    """Preserve an unrelated guard. An unknown owner cannot prove a safe retry."""
    dispatcher = tmp_path / "misc_ext_init.c"
    dispatcher.write_text("#ifdef SQLITE_ENABLE_JSON2_TEXT\nint sqlite3Json2TextInit(sqlite3*);\n#endif\n")
    (tmp_path / "other.c").write_text(loadable("other"))
    patch("other.c")
    before = dispatcher.read_bytes()
    assert b"#ifdef SQLITE_ENABLE_JSON2_TEXT" in before
    assert b"rc = sqlite3OtherInit(db);" in before
    (tmp_path / "candidate.c").write_text(loadable("json2_text"))
    patch("candidate.c", errors=("unknown source", "candidate.c", "sqlite3Json2TextInit",
                                 "Regenerate the dispatcher"))
    assert dispatcher.read_bytes() == before


def test_reserved_dispatcher(tmp_path, patch):
    src = tmp_path / "bad.c"
    src.write_text(loadable("extra_auto_ext"))
    patch(src.name, errors=(src.name, "sqlite3ExtraAutoExtInit"))
    assert src.read_text() == loadable("extra_auto_ext")
    assert not (tmp_path / "misc_ext_init.c").exists()


@pytest.mark.parametrize("bad", ["truncated", "guard", "call", "list", "empty"])
def test_corrupt_registry_preserves_pending_inputs(tmp_path, patch, bad):
    first = tmp_path / "first.c"
    candidate = tmp_path / "second.c"
    first.write_text(loadable("first"))
    candidate.write_text(loadable("second"))
    patch(first)
    dispatcher = tmp_path / "misc_ext_init.c"
    text = dispatcher.read_text()
    changes = {
        "truncated": ("FirstInit(sqlite3*);", "FirstInit("),
        "guard": ("SQLITE_ENABLE_FIRST", "SQLITE_ENABLE_WRONG"),
        "call": ("sqlite3FirstInit(db)", "sqlite3OtherInit(db)"),
        "list": ("SQLITE_AUTOEXT_ITEM_FIRST", "SQLITE_AUTOEXT_ITEM_OTHER"),
        "empty": (text, ""),
    }
    broken = text.replace(*changes[bad], 1)
    assert broken != text
    dispatcher.write_text(broken)
    snapshot = {p: p.read_bytes() for p in (first, candidate, dispatcher)}
    patch(candidate, errors=("misc_ext_init.c", "malformed dispatcher"))
    assert all(p.read_bytes() == data for p, data in snapshot.items())


@pytest.mark.parametrize("kind", ["live", "dangling", "directory"])
def test_dispatcher_itself_must_be_regular(tmp_path, patch, kind):
    output = tmp_path / "misc_ext_init.c"
    other = tmp_path / "other.c"
    if kind == "directory":
        output.mkdir()
    else:
        if kind == "live":
            other.write_text("#ifdef SQLITE_ENABLE_OLD\nint sqlite3OldInit(sqlite3*);\n#endif\n")
        try:
            output.symlink_to(other.name)
        except OSError:
            pytest.skip("symlinks unavailable")
    src = tmp_path / "demo.c"
    src.write_text(loadable("demo"))
    before = other.read_bytes() if other.exists() else None
    patch(src, errors=("misc_ext_init.c",))
    assert src.read_text() == loadable("demo")
    assert output.is_dir() if kind == "directory" else output.is_symlink()
    assert (other.read_bytes() if other.exists() else None) == before


@pytest.mark.parametrize("macro", ["sqlite3DemoInitBody(x,y,z) 0", "sqlite3DemoInitBody value",
                                  "sqlite3DemoInit function", "sqlite3DemoInitBo\\\ndy 42"])
def test_reserved_macro_names(tmp_path, patch, macro):
    source = tmp_path / "demo.c"
    source.write_text("#define " + macro + "\n" + loadable("demo"))
    before = source.read_bytes()
    patch(source, errors=("reserved identifier", "macro"))
    assert source.read_bytes() == before and not (tmp_path / "misc_ext_init.c").exists()


@pytest.mark.parametrize("eol", ["\r\n", "\n"])
def test_spliced_comments_and_macro_bodies(tmp_path, patch, eol):
    """C removes line continuations before tokenization, but edits keep the source."""
    source = tmp_path / "demo.c"
    prefix = ("#define EXAMPLE sqlite3DemoInitBody\n/\\\n* int sqlite3_ghost_init(void){} *\\\n/\n"
              "/\\\n/ int sqlite3_fake_init(void){}\n")
    body = loadable("demo").replace("sqlite3_demo_init", "sqlite3_de\\\nmo_init")
    source.write_bytes((prefix + body).replace("\n", eol).encode())
    patch(source)
    assert source.read_text().startswith(prefix)
    assert "sqlite3_de\\\nmo_init" in source.read_text()
    assert "sqlite3DemoInit(db)" in (tmp_path / "misc_ext_init.c").read_text()
    before = source.read_bytes()
    patch(source)
    assert source.read_bytes() == before


@pytest.mark.parametrize("guards", [("RENAMED", "BETA"), ("BETA", "ALPHA")])
def test_guard_pairs_fail_before_source_changes(tmp_path, patch, guards):
    for name in ("alpha", "beta"):
        (tmp_path / f"{name}.c").write_text(loadable(name))
    patch("--expect-guards", guards[0], "alpha.c", guards[1], "beta.c",
          errors=("alpha.c", "SQLITE_ENABLE_" + guards[0], "SQLITE_ENABLE_ALPHA"))
    for name in ("alpha", "beta"):
        assert (tmp_path / f"{name}.c").read_text() == loadable(name)
    assert not (tmp_path / "misc_ext_init.c").exists()
