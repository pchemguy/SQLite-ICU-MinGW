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
    """The registration and its comment survive on either line."""
    src = tmp_path / "rot13.c"
    src.write_text(loadable("rot", separator))
    patch(src.name)
    core, wrapper = src.read_text().split("int sqlite3_rot_init(")
    assert "int sqlite3RotInit(sqlite3 *db)" in core
    assert "/* keep */ rc = register_module(db);" in core
    assert "(void)pzErrMsg" not in core and "SQLITE_EXTENSION_INIT2" not in core
    assert "return rc;" in core and "return sqlite3RotInit(db);" in wrapper
    assert "SQLITE_EXTENSION_INIT2(pApi);" in wrapper
    assert "SQLITE_ENABLE_ROT\n" in (tmp_path / "misc_ext_init.c").read_text()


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
    patch("candidate.c", errors=("unknown source", "candidate.c", "sqlite3Json2TextInit"))
    assert dispatcher.read_bytes() == before


def test_reserved_dispatcher(tmp_path, patch):
    src = tmp_path / "bad.c"
    src.write_text(loadable("extra_auto_ext"))
    patch(src.name, errors=(src.name, "sqlite3ExtraAutoExtInit"))
    assert src.read_text() == loadable("extra_auto_ext")
    assert not (tmp_path / "misc_ext_init.c").exists()
