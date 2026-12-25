# Building SQLite with MSVC on Windows

This project provides a customizable SQLite build harness for Windows. [sqlite_msbuild.bat](sqlite_msbuild.bat) uses MSVC and NMake with SQLite’s unmodified `Makefile.msc` to produce an x86 or x64 distribution comprising the command-line shell, DLL, static and import libraries, and public headers.

**Feature highlights**

- **[Extended SQLite configuration](#presets).** All presets include FTS5 full-text search, STAT4 query planner statistics, session support, and resumable bulk updates. The default configuration also enables ICU-based Unicode processing.
- **[Stock extension integration](#stock-sqlite-extensions).** The harness incorporates 15 modules from SQLite’s `ext/misc` directory directly into the amalgamation (`sqlite3.c`). They include CSV, decimal arithmetic, regular expressions, and `generate_series`.
- **[Custom extension integration](#project-extension-hooks).** Four project hooks integrate ICUex, InfoSchema, PBLOB, and RegexpMatches into the amalgamation using the same source preparation and registration machinery. A fifth hook handles SQLite’s Vec1 extension separately.
- **[Automatic extension initialization](#how-extensions-enter-the-amalgamation).** The harness adapts loadable extension entry points where necessary and generates a common dispatcher that initializes the selected extensions on every new database connection. Applications require no separate extension DLLs or explicit loading calls.
- **[Built-in vector search](#static-vec1-integration).** SQLite’s Vec1 extension is compiled separately and linked statically into the SQLite targets. The default build includes both scalar and AVX2 implementations, with runtime selection based on CPU and operating system capabilities. Separate compilation confines AVX2-specific compiler settings to the optimized implementation.

[Build](#quick-start) · [Select extensions](#presets-and-extensions) · [Verify and deploy](#artifacts-and-verification) · [Recover a build](#recovery-and-reproducibility) · [Trace the build](#build-internals) · [Add a hook or run tests](#extending-and-testing-the-harness)

## Quick start

**One base directory is for one build.** Use a separate copy of the harness and tools for each architecture, configuration, or dependency installation. The script anchors its output paths to its own directory regardless of your working directory.

**Use a build base whose full path contains no spaces, even for the bare preset.** SQLite’s NMake file (`Makefile.msc`) does not handle paths with spaces reliably. Its [`.target_source` rule](https://github.com/sqlite/sqlite/blob/915d9c4acea4a9036d1df7dcf9e8bd747ba726c4/Makefile.msc#L1957-L1965) uses `$(TOP)` without quotes. Quoting paths in the batch harness does not change those recipes. Keep `!` and `%` out of the build path as well. Delayed expansion interprets `!`, and bootstrap Jim rejects either character in the path it passes to CMD for directory-listing redirection.

1. Use Windows CMD with the MSVC C/C++ tools and Windows SDK installed (available with [Visual Studio or Build Tools](https://visualstudio.microsoft.com/downloads/)). The driver can activate the x64 tools automatically. For x86, start from an initialized x86 Native Tools Command Prompt.
2. For the default build, activate a matching Conda environment with ICU. On first use, the driver checks that `%CONDA_PREFIX%\python.exe` and `%CONDA_PREFIX%\Library\bin\icuinfo.exe` exist. It runs neither executable. See [ICU staging](#conda-icu-staging) for the required headers, libraries, and versioned DLLs.
3. For a build without ICU or Conda, choose the [bare preset](#presets). For a custom selection, disable ICU and either ICUex or the whole project hook group.

> [!WARNING]
> During preflight, the [linker check](#msvc-activation-and-environment-verification) can rename a conflicting Conda/MSYS `Library\usr\bin\link.exe` outside the build base. [Collection](#packaged-artifacts) replaces managed files and retires binaries omitted by a successful partial build.

Run the default build in CMD from the directory containing `sqlite_msbuild.bat`. It builds or reuses ZLIB, stages ICU, and enables the 15 `ext/misc` modules and all five project hooks.

```cmd
sqlite_msbuild.bat
out\bin\sqlite3.exe -batch -init NUL :memory: "SELECT sqlite_version(),sqlite_compileoption_used('EXTRA_AUTOEXT');"
```

Expect a version and `1` for the default configuration. Check `out\bin` for `sqlite3.exe`, `sqlite3.dll`, and the versioned ICU DLLs. ZLIB is linked statically by default, even if the collector also finds `zlib1.dll`. The shell has its own SQLite code. [Verify the packaged libraries](#artifacts-and-verification) separately.

Automatic MSVC activation is local to the driver’s `setlocal` scope. Returning to CMD restores the original environment. You can run the packaged shell in ordinary CMD with its runtime DLLs available. For manual checks with `dumpbin`, `cl`, or `lib`, use an MSVC developer prompt for the target architecture.

## Presets and extensions

The four [preset launchers](#presets) call the same build driver. See [Project extension hooks](#project-extension-hooks) for the five hook scripts and [Static Vec1 integration](#static-vec1-integration) for the Vec1 adapter and NMake rules.

| Harness component | Files and roles |
|---|---|
| Core | [`sqlite_msbuild.bat`](sqlite_msbuild.bat) coordinates the build. It locates the [tool directory](#directory-layout) and calls [`msbuild.bat`](msbuild.bat) to activate or verify MSVC. |
| Downloads and extraction | [`download_file.bat`](download_file.bat) fetches sources and dependencies. [`extract_archive.bat`](extract_archive.bat) uses Windows tar. [`extract_archive_7z.bat`](extract_archive_7z.bat) is the [optional 7-Zip alternative](#switching-to-7-zip). |
| [Source preparation](#source-preparation-tools) | [`tool\stage_sources.bat`](tool/stage_sources.bat) runs [`tool\copy_here.tcl`](tool/copy_here.tcl), [`tool\patch_sqlite_misc_autoext.tcl`](tool/patch_sqlite_misc_autoext.tcl), and [`tool\bundle_staged.tcl`](tool/bundle_staged.tcl) for amalgamated extensions. The Tcl scripts share [`tool\file_utils.tcl`](tool/file_utils.tcl). |
| [DLL exports](#exports-and-import-library) | [`tool\generate_exports.tcl`](tool/generate_exports.tcl) converts `dumpbin` output into the export list for `sqlite3.def`. |

### Presets

Run each launcher from its own build base.

| Launcher | Conda ICU | ZLIB | Stock `ext/misc` | Project hooks |
| --- | --- | ---- | --- | --- |
| [sqlite_msbuild_bare.bat](sqlite_msbuild_bare.bat) | No | No | No | None |
| [sqlite_msbuild_bare_icu.bat](sqlite_msbuild_bare_icu.bat) | Yes | No | No | None |
| [sqlite_msbuild_bare_icu_ext.bat](sqlite_msbuild_bare_icu_ext.bat) | Yes | Yes | Yes | None |
| [sqlite_msbuild_bare_icu_ext_extra.bat](sqlite_msbuild_bare_icu_ext_extra.bat) | Yes | Yes | Yes | All bundled hooks |

Each launcher sets the group switches shown above. The full preset also sets every bundled hook switch to `1`, overriding any inherited `0`. Use `sqlite_msbuild.bat` directly for a custom combination or an NMake target. The launchers do not forward arguments.

> [!WARNING]
> The full launcher also sets `SQLITE_ENABLE_ENVIRON=1`, overriding an inherited `0`. Enabling `SQLITE_ENABLE_ENVIRON` allows database views and triggers to read the host application’s environment variables, potentially exposing passwords, API keys, and other credentials. Setting `trusted_schema=OFF` does not prevent access because InfoSchema registers `infoschema_environ` with `SQLITE_VTAB_INNOCUOUS`. The same build option also enables SQLite binary path reporting. To omit both, set `SQLITE_ENABLE_ENVIRON=0` and call `sqlite_msbuild.bat` directly.

The launchers set these variables in the calling CMD session. After running the bare launcher, for example, changing to a different build base does not turn the four group switches back on. Run a launcher in a child process (e.g., `cmd /c sqlite_msbuild_bare.bat`) to keep the current prompt unchanged, or explicitly set the switches before the next build.

### Switches

Use `0` or `1`. Defaults apply when the variables are unset.

| Variable | Default | Effect |
| --- | ---: | --- |
| `USE_ICU` | `1` | Stage Conda ICU, set the ICU include/library paths, add `SQLITE_ENABLE_ICU_COLLATIONS`, and collect ICU runtime DLLs. |
| `USE_ZLIB` | `1` | Obtain and build ZLIB, or reuse it from this build. SQLite links ZLIB statically by default. Collect `zlib1.dll` only if present. |
| `SQLITE_EXTRA` | `1` | Integrate the 15 `ext/misc` modules. Any value other than `0` forces `USE_ZLIB=1`. Only `1` runs the extension stage. |
| `USE_EXTRAS` | `1` | Run the [project extension hooks](#project-extension-hooks) beside the driver. Setting it to `0` skips the hooks and their downloads without changing `SQLITE_EXTRA` or `USE_ZLIB`. |

**Console colors.** Set `NO_COLOR=1` or `NOCOLOR=1` to suppress colors for either architecture.

### Project extension hooks

With all five hooks and the 15 `ext/misc` modules enabled, the dispatcher registers 16 SQLite-supplied extensions (including Vec1) and four external extensions.

`SQLITE_EXTRA` controls the [15 `ext/misc` modules](#stock-sqlite-extensions). `USE_EXTRAS=1` runs the project hooks below, each enabled by default. Disable any hook whose prerequisite you turn off. Both groups use the [same dispatcher](#how-extensions-enter-the-amalgamation). See [functional SQL checks](#functional-sql-checks) for the five interfaces.

| Extension | Switch and staging hook | Source and compilation | Prerequisites |
|---|---|---|---|
| [ICUex](https://github.com/pchemguy/SQLiteICUex) | `SQLITE_ENABLE_ICUEX` via [`sqlite_ext_icuex.bat`](sqlite_ext_icuex.bat) | `icuex.c`, amalgamated | `USE_ICU=1` supplies ICU. |
| [InfoSchema](https://github.com/pchemguy/SQLiteInfoSchema) | `SQLITE_ENABLE_INFOSCHEMA` via [`sqlite_ext_infoschema.bat`](sqlite_ext_infoschema.bat). The hook adds `-DSQLITE_ENABLE_ENVIRON` only when `SQLITE_ENABLE_ENVIRON` (unset by default) is exactly `1`. | `infoschema.c`, amalgamated | SQLite virtual tables and metadata APIs. No external library. |
| [PBLOB](https://github.com/pchemguy/SQLitePackedBlob) | `SQLITE_ENABLE_PBLOB` via [`sqlite_ext_pblob.bat`](sqlite_ext_pblob.bat) | `pblob.c` with FP16 headers, amalgamated | SQLite’s private JSON code and [FP16 headers](#fp16-headers-for-pblob). No FP16 library. |
| [RegexpMatches](https://github.com/pchemguy/SQLiteRegexpMatches) | `SQLITE_ENABLE_REGEXPMATCHES` via [`sqlite_ext_regexpmatches.bat`](sqlite_ext_regexpmatches.bat) | `regexpmatches.c`, amalgamated | SQLite’s private JSON code and the stock `regexp.c` engine (`SQLITE_EXTRA=1`), which must precede this source in the amalgamation. |
| [Vec1](https://sqlite.org/vec1.html) | `SQLITE_ENABLE_VEC1` via [`sqlite_ext_vec1.bat`](sqlite_ext_vec1.bat). If [`VEC1_AVX2`](#choose-a-vec1-mode) is undefined, the hook automatically sets it to `1` for x86 and x64 targets and `0` otherwise. | SQLite’s `ext/vec1/vec1.c`, [separate objects](#static-vec1-integration) | SQLite source ZIP containing Vec1. |

To build ICUex, InfoSchema, PBLOB, and Vec1 without the 15 `ext/misc` modules, start in a fresh base and leave `USE_EXTRAS=1`. Disable RegexpMatches as well because it requires `regexp.c`.

```cmd
set "SQLITE_EXTRA=0"
set "SQLITE_ENABLE_REGEXPMATCHES=0"
sqlite_msbuild.bat
```

To select just one project extension, set the other hook switches to `0` and keep the selected hook’s prerequisites enabled. To skip all project hooks and their downloads, set `USE_EXTRAS=0`.

### Choose a Vec1 mode

With `USE_EXTRAS=1`, `SQLITE_ENABLE_VEC1` defaults to `1`. The full launcher explicitly enables it and preserves your `VEC1_AVX2` choice. For a custom selection, run the driver directly. Each x86 or x64 build targets one Windows architecture. The two implementations are instruction-set choices within that binary.

| Hook selection | `VEC1_AVX2` | Objects linked into each target | Runtime choice |
|---|---|---|---|
| `USE_EXTRAS=0` or `SQLITE_ENABLE_VEC1=0` | Ignored by the hook | None | No Vec1 registration |
| Vec1 enabled | `0` | `vec1-only.lo` | Scalar |
| Vec1 enabled | `1` (x86/x64 default) | `vec1-dispatch.lo`, `vec1-avx2.lo` | AVX2 with FMA when usable, otherwise scalar |

For an isolated build, open a fresh developer prompt in the harness directory and run these commands. This configuration exercises the dispatcher even with every amalgamated extension disabled.

```cmd
set "USE_ICU=0"
set "USE_ZLIB=0"
set "SQLITE_EXTRA=0"
set "USE_EXTRAS=1"
set "SQLITE_ENABLE_ICUEX=0"
set "SQLITE_ENABLE_INFOSCHEMA=0"
set "SQLITE_ENABLE_PBLOB=0"
set "SQLITE_ENABLE_REGEXPMATCHES=0"
set "SQLITE_ENABLE_VEC1=1"
set "VEC1_AVX2=1"
sqlite_msbuild.bat
```

Use `set "VEC1_AVX2=0"` before the driver in a separate base for a scalar-only comparison. Keep `CL`, `_CL_`, and global compiler options at your deployment baseline. Global `/arch:AVX2` could introduce unsupported instructions before CPU detection. The staged source rejects a baseline build that defines `__AVX2__`.

[Check the mode and symbols](#verify-vec1) in each base before comparing results.

### NMake targets and diagnostics

Use `sqlite_msbuild.bat [NMAKE_TARGET_OR_OPTION ...]`. Ordinary arguments go to the **final** NMake invocation. Naming a target does not bypass environment checks, source preparation, initial `sqlite3.def` generation, or the later import-library and collection steps.

| Invocation | What happens |
|---|---|
| `sqlite_msbuild.bat sqlite3.dll` | Requests the DLL target from `Makefile.msc`. |
| `sqlite_msbuild.bat clean` | Forwards `clean` to NMake. It does not reset `out\`. Later steps can fail if the clean target removes their inputs. |
| `sqlite_msbuild.bat env` | Runs a diagnostic after preflight and option setup, before downloads or extraction. `tcl-env` and `tcl-test` follow the same path. |

`:MAKE_DEBUG` checks only the **first** argument. NMake needs an existing `out\sqlite\Makefile.msc` to run the diagnostic successfully. The driver then returns `100` regardless of NMake’s status. Check NMake’s output for the result. A preflight failure stops the driver before it reaches `:MAKE_DEBUG`.

## Artifacts and verification

### Packaged artifacts

| Files collected | Destination | Use |
|---|---|---|
| `sqlite3.exe`, `sqlite3.dll` | `out\bin` | Command-line shell and SQLite runtime |
| `zlib1.dll` | `out\bin` | Collected when ZLIB is enabled and the file is present. The default `sqlite3.dll` links ZLIB statically. |
| `icu*.dll` | `out\bin` | ICU runtime libraries when ICU is enabled. |
| `sqlite3.h`, `sqlite3ext.h`, `sqlite3session.h` | `out\include` | Generated SQLite headers |
| `sqlite3.def`, `sqlite3.lib` | `out\lib\import` | Export definition and import library for linking against `sqlite3.dll` |
| `libsqlite3.lib` | `out\lib\static` | Static SQLite library, not the DLL import library |

The [collector](tool/collect_artifacts.tcl) requires the static library, DEF, import library and `sqlite3.h`, `sqlite3ext.h` and `sqlite3session.h`. The default build, `core` and `all` require both the DLL and the shell. An explicit `dll` or `sqlite3.dll` target requires the DLL alone in addition to the common files. The `shell` and `sqlite3.exe` targets select the shell. Other explicit targets publish the common files. ICU builds require matching common, data and internationalization DLLs. The collector copies `zlib1.dll` when enabled and still present after the upstream static rebuild.

The driver returns a failure for missing or empty required files, failed copies or failed installation. Collection stages and checks byte counts before replacement, rolls back a failed installation and reports any backup it cannot restore. A successful partial build removes omitted managed binaries, including an old shell or DLL. Unrelated files remain in place. A failed build can leave the previous package available, so check the exit status before using it.

#### Static library vs. import library

| How the client uses SQLite | Link-time input | Runtime consequence |
|---|---|---|
| Static linking | `out\lib\static\libsqlite3.lib` plus the link inputs for the enabled dependencies (below) | SQLite’s object code is part of the client. ICU remains a runtime dependency when enabled. |
| DLL linking | `out\lib\import\sqlite3.lib` | The client needs the matching `sqlite3.dll` and its enabled runtime dependencies. The import library itself is not needed at runtime. |

For a static client using the default build, also link `out\sqlite\compat\zlib\zlib.lib` and the ICU import libraries `icuuc.lib` and `icuin.lib` from `out\sqlite\compat\icu\lib64` (x64) or `out\sqlite\compat\icu\lib` (x86). These files are not copied to `out\lib\static`. Deploy the matching ICU runtime DLLs. There is no ZLIB DLL to deploy for default static ZLIB linkage. Omit the inputs for dependencies disabled in your build.

For a DLL client, compile against `out\include\sqlite3.h`, link the matching import library, and run with the matching DLLs from `out\bin`. Verify the [actual DLL exports](#exports-and-import-library) and open a fresh database through the client. For a custom build from `sqlite3.c`, follow the [recompilation requirements](#recompiling-the-amalgamation).

### Post-build registration checks

From the build base, open a fresh connection with `out\bin\sqlite3.exe -init NUL :memory:`. The registry queries below are safe for any preset. An omitted project hook contributes no matching rows. Run a functional query only for an extension you enabled.

The shell registers some `ext/misc` extensions itself. To check which modules the packaged DLL or static library supplies, run the following query through a [client linked to that library](#static-library-vs-import-library). A bare library returns `0|0|0|0`. Its shell can still return `0|1|0|1` because it registers Series and Decimal. A full build returns `1|1|1|1` on both connections.

```sql
SELECT sqlite_compileoption_used('EXTRA_AUTOEXT'),
       EXISTS(SELECT 1 FROM pragma_module_list WHERE name='generate_series'),
       EXISTS(SELECT 1 FROM pragma_module_list WHERE name='csv'),
       EXISTS(SELECT 1 FROM pragma_function_list WHERE name='decimal');
```

#### Verify dispatcher integration

Read the first column of the query above. It returns `1` when the dispatcher option was compiled in and `0` when no extension sources were selected. The [quick start](#quick-start) checks this option on its own. With InfoSchema enabled, [`information_schema.autoexts`](#infoschema) lists configured entries and selected SQLite built-ins. Use the [functional queries](#functional-sql-checks) to verify registration on the connection.

#### Verify upstream ICU

Run these statements on the **same connection** in any ICU-enabled build, including the bare ICU preset with no project extensions. The first query exercises SQLite’s upstream ICU casing. The last compares the same two characters using two locales’ collation data. Neither check uses ICUex or the extension dispatcher.

```sql
SELECT hex(lower('I', 'tr_TR')) AS turkish_lower_i;  -- C4B1
SELECT icu_load_collation('sv_SE', 'probe_sv');
SELECT icu_load_collation('de_DE', 'probe_de');
SELECT (char(228) COLLATE probe_sv > 'z') AS swedish_after_z,
       (char(228) COLLATE probe_de < 'z') AS german_before_z;
```

The last query should return `1 | 1`. Swedish sorts `ä` after `z`. German sorts it before `z`. This exercises the data for these two locales.

### Functional SQL checks

Run the query for each enabled extension. The first column links to its detailed registration or symbol checks.

| Extension | Query | Expected value |
|---|---|---|
| [ICUex](#icuex) | `SELECT str_casefold('ABC');` | `abc` |
| [InfoSchema](#infoschema) | `SELECT name FROM information_schema.functions WHERE builtin = 1 AND name = 'abs' AND narg = 1;` | `abs` |
| [PBLOB](#pblob) | `SELECT typeof(pblob_pack('[1,2]'));` | `blob` |
| [RegexpMatches](#regexpmatches) | `SELECT regexp_matches('[0-9]+', 'a12b3');` | `["12","3"]` |
| [Vec1](#verify-vec1) | `SELECT vec1_cos_distance(vec1_from_json('[1,0]'),vec1_from_json('[0,1]'));` | `1.0` |

#### ICUex

ICUex registers Unicode collations, `str_casefold()`, and `str_normalize()`.

```sql
SELECT name FROM pragma_collation_list
WHERE name IN ('UTF_CI', 'UTF_CI_AI') ORDER BY name;

SELECT name, builtin, type, enc, narg, flags FROM pragma_function_list
WHERE name IN ('str_casefold', 'str_normalize') ORDER BY name, narg;
```

Expect `UTF_CI` and `UTF_CI_AI`, with the following function registrations.

| name | builtin | type | enc | narg | flags |
|---|---:|---|---|---:|---:|
| str_casefold | 0 | s | utf8 | 1 | 2099200 |
| str_normalize | 0 | s | utf8 | 2 | 2099200 |

#### InfoSchema

```sql
SELECT name FROM pragma_module_list
WHERE name IN ('infoschema_functions', 'infoschema_stats', 'infoschema_tables')
ORDER BY name;
```

InfoSchema exposes read-only views of connection metadata and objects in `main` through the default `information_schema` attachment. This registration probe returns `infoschema_functions`, `infoschema_stats`, and `infoschema_tables` in order. The [functional query](#functional-sql-checks) assumes the default attachment, view suffix, and activation settings.

With default activation, `SELECT name FROM information_schema.autoexts;` lists build selections, including `icuex`, `infoschema`, `pblob`, `regexpmatches`, and `vec1` in the full preset. The list does not track runtime loads. To verify the full launcher’s environment and path features without printing environment values, run the following query. Expect `1` and the path of the loaded SQLite binary on Windows.

```sql
SELECT EXISTS (SELECT 1 FROM pragma_module_list WHERE name='infoschema_environ'),
       infoschema_sqlite_path();
```

#### PBLOB

`pblob_pack()` and `pblob_unpack()` convert between numeric JSON arrays and binary16/binary32 BLOBs.

```sql
SELECT name, builtin, type, enc, narg, flags FROM pragma_function_list
WHERE name IN ('pblob_pack', 'pblob_unpack') ORDER BY name, narg;
```

| name | builtin | type | enc | narg | flags |
|---|---:|---|---|---:|---:|
| pblob_pack | 0 | s | utf8 | 1 | 2099200 |
| pblob_pack | 0 | s | utf8 | 2 | 2099200 |
| pblob_unpack | 0 | s | utf8 | 1 | 2099200 |

#### RegexpMatches

`regexp_matches()` and `regexpi_matches()` return successive matches as a JSON array.

```sql
SELECT name, builtin, type, enc, narg, flags FROM pragma_function_list
WHERE name IN ('regexp_matches', 'regexpi_matches') ORDER BY name, narg;
```

| name | builtin | type | enc | narg | flags |
|---|---:|---|---|---:|---:|
| regexp_matches | 0 | s | utf8 | 2 | 2099200 |
| regexpi_matches | 0 | s | utf8 | 2 | 2099200 |

#### Verify Vec1

Check the `vec1` virtual-table module and `vec1_info/0` on a fresh connection. Expect one row from each query.

```sql
SELECT name FROM pragma_module_list WHERE name='vec1';
SELECT name, narg FROM pragma_function_list WHERE name='vec1_info' AND narg=0;
```

From the selected build base, run the shell query and both `dumpbin` checks in an MSVC developer prompt matching the build architecture.

```cmd
out\bin\sqlite3.exe -batch -init NUL :memory: "SELECT vec1_info(),vec1_cos_distance(vec1_from_json('[1,0]'),vec1_from_json('[0,1]'));"
dumpbin /linkermember:2 out\lib\static\libsqlite3.lib | findstr /i Vec1Init
dumpbin /exports out\bin\sqlite3.dll | findstr /i Vec1Init
```

Expect a version string containing `Scalar` or `AVX2` and a distance of `1.0`. The dual archive contains both initializer symbols even on a scalar host. The DLL export filter selects `sqlite3Vec1Init` and excludes the internal AVX2 bridge. A scalar-only archive contains only the first initializer.

A scalar-only build must report `Scalar`. A dual build can also report `Scalar` on a host without usable AVX2 and FMA. Use the archive to check what was compiled. See [snapshot and mode changes](#cleaning-and-rebuilding) if the result is unexpected.

### Use and test custom SQLite from Conda Python

On Windows, Conda Python’s standard-library `sqlite3` module normally loads `%CONDA_PREFIX%\Library\bin\sqlite3.dll`. A fresh Python process can use a compatible MSVC build through the same API without rebuilding Python. For Linux, see the [GCC Conda wrapper](../GCC/README.md#use-the-build-from-conda-python) and [manual installation](../GCC/README.md#use-a-different-existing-conda-environment).

- **Match the architecture.** The custom SQLite library **must** target the same architecture as the Conda Python interpreter. An x86 Python needs an x86 DLL even on 64-bit Windows.
- **Match the binary interface.** Use a compatible toolchain and build configuration. The library must export the SQLite C API functions that Python’s `_sqlite3` extension was built to call.
- **Supply missing runtime DLLs.** If the environment or system lacks a shared dependency, place the matching DLL beside `sqlite3.dll`.

#### Use SQLite from Python in a Windows Conda environment

The harness packages the DLL in `out\bin`. Install it into the target Conda environment manually. For the default build, open an MSVC developer prompt for the target architecture and activate the Conda environment that supplied ICU.

From the build base, run `dumpbin /dependents out\bin\sqlite3.dll`. A Conda update can change the ICU version without refreshing the [staged copy](#conda-icu-staging). Check that `%CONDA_PREFIX%\Library\bin` still contains the named ICU DLLs and their matching data DLL. If the versions match, `sqlite3.dll` is the only file required from `out\bin`. ZLIB is linked statically.

1. From the harness directory, run `python tool\sqlite3_dll_path.py` to see which DLL Python’s `sqlite3` module loads. Continue only if it reports `%CONDA_PREFIX%\Library\bin\sqlite3.dll`.
2. Close processes using that DLL. Rename the original to an unused backup name before copying the build, so the copy cannot overwrite a file hard-linked to Conda’s package cache.

   ```cmd
   ren "%CONDA_PREFIX%\Library\bin\sqlite3.dll" sqlite3.dll.conda && copy "out\bin\sqlite3.dll" "%CONDA_PREFIX%\Library\bin\sqlite3.dll"
   ```

3. Start a fresh Python process and check the loaded DLL again. If at least one extension source was selected, the dispatcher query should print `1`. Then run the SQL checks for the interfaces you need.

   ```cmd
   python tool\sqlite3_dll_path.py
   python -c "import sqlite3; db = sqlite3.connect(':memory:'); print(db.execute('SELECT sqlite_compileoption_used(?)', ('EXTRA_AUTOEXT',)).fetchone()[0]); db.close()"
   ```

If the rename succeeded but the copy or Python import failed, close processes using the DLL. Move any failed replacement aside, then restore the original with `ren "%CONDA_PREFIX%\Library\bin\sqlite3.dll.conda" sqlite3.dll` (use the backup name you chose). Start a fresh Python process and recheck the loaded DLL.

#### Test the SQL surface from Python

Use a fresh connection in the target interpreter. The Windows default build and Linux `full` preset register the shipped extensions without `load_extension()`. Save this as `test_sqlite_surface.py` and run `python -m pytest -q test_sqlite_surface.py` in the environment. For a smaller build, keep the cases for the extensions you enabled.

```python
import sqlite3
from contextlib import closing

import pytest


@pytest.mark.parametrize(("sql", "params", "expected"), [
    pytest.param("SELECT str_casefold(?)", ("ABC",), "abc", id="icuex"),
    pytest.param("SELECT name FROM information_schema.functions WHERE builtin = 1 AND name = ? AND narg = 1",
                 ("abs",), "abs", id="infoschema"),
    pytest.param("SELECT typeof(pblob_pack(?))", ("[1,2]",), "blob", id="pblob"),
    pytest.param("SELECT regexp_matches(?, ?)", ("[0-9]+", "a12b3"), '["12","3"]', id="regexpmatches"),
    pytest.param("SELECT vec1_cos_distance(vec1_from_json(?),vec1_from_json(?))",
                 ("[1,0]", "[0,1]"), 1.0, id="vec1"),
])
def test_sqlite_surface(sql, params, expected):
    with closing(sqlite3.connect(":memory:")) as db:
        assert db.execute(sql, params).fetchone() == (expected,)
```

A matching `sqlite3.sqlite_version` cannot distinguish two builds of the same release. If all probes fail, first confirm that the interpreter running pytest loads your DLL with `python tool\sqlite3_dll_path.py`. The [registration queries](#post-build-registration-checks) also work through `db.execute()`.

## Recovery and reproducibility

### What is reused?

Downloads, archive extraction, and ICU staging use different reuse rules.

| Existing item (relative to the build base) | What it skips | What still happens |
|---|---|---|
| Target file under `out\cache\` | Its download | Preflight still runs. A cache hit does not verify the file or invalidate existing build products. |
| `out\sqlite\Makefile.msc` | SQLite extraction unless `out\sqlite.zip.part` exists | The source ZIP and destination are still required. |
| `out\sqlite\compat\zlib\win32\Makefile.msc` | ZLIB extraction unless `out\sqlite\compat\zlib.tar.gz.part` exists | The source archive is still required. |
| `out\sqlite\compat\zlib\zlib1.dll` | The driver’s explicit `ZLIBLIB=all` invocation | The upstream shell build can rebuild ZLIB. The collector copies the DLL only if it remains. |
| `out\sqlite\compat\FP16-master\` | FP16 extraction unless `out\sqlite\compat\fp16_master.zip.part` exists | With PBLOB enabled, the ZIP is required, and headers are copied into `tsrc`. |
| `out\sqlite\compat\icu\.icu-staged` | Copying ICU from the active prefix | Preflight checks the prefix. Staging revalidates the files already in the build tree. |

### Cleaning and rebuilding

`sqlite_msbuild.bat clean` forwards `clean` to the final NMake invocation. The download cache, extracted source, and staged dependencies are separate from NMake’s outputs. Replacing just a cached file does not force regeneration of `tsrc`, `sqlite3.c`, or its binaries.

SQLite’s [`sqlite3.c` rule](https://github.com/sqlite/sqlite/blob/915d9c4acea4a9036d1df7dcf9e8bd747ba726c4/Makefile.msc#L1968) passes `EXTRA_SRC` to the generator but omits those files from the prerequisites. NMake can therefore reuse `sqlite3.c` even after an input changes.

| Situation | Action |
|---|---|
| You need to download a cached file again | Move the existing target file out of the cache, then rerun the build. |
| An archive extraction was interrupted | Leave the destination’s `<archive-name>.part` marker in place and rerun with the cached archive. Extraction is in place. If partial or conflicting trees prevent a retry, move the affected tree aside. For SQLite, `out\sqlite` also contains the staged dependencies. |
| A staged ICU tree fails validation | Move `out\sqlite\compat\icu` aside, then rerun from the matching Conda prefix. Do not mix individual files from different installations. |
| ICU staging stopped and left `icu.stage` | Inspect the staging directory and move it aside before retrying. Fresh ICU staging requires a new directory. |
| You changed the implementation of a static extension without changing its registration | Rerun the driver. The [extension’s makefile fragment](#static-extension-hooks) tells NMake which objects and SQLite targets to rebuild. |
| You edited a C source included through `EXTRA_SRC`, a bundled header, or a preparation tool that changes the generated code | Refresh any affected cached files or extracted copies. For the same configuration, move `out\build` aside and rerun the driver. Edits made only in `tsrc` will be lost. |
| You changed the generated dispatcher within the same configuration | Move `out\build` aside and rerun the driver. Changing `tsrc\misc_ext_init.c` alone does not trigger regeneration of `sqlite3.c`. |
| The patcher reports `misc_ext_init.c (unknown source)` | The patcher retains untagged declarations but cannot verify ownership when a new input claims the same symbol or guard. NMake can reuse `tsrc` when `.target_source` is current. For the same configuration, move `out\build` aside and rerun the driver to regenerate the dispatcher from known sources. |
| Two staged sources claim the same initializer or guard | Give each source a distinct [entry point and guard](#initializer-names-and-collisions) and update the hook definitions. For an unchanged selection, move `out\build` aside and rerun the driver. Rebuilding with the same conflicting names will fail again. |
| You removed a hook or changed the feature selection | Start in a separate clean base. Removing a hook leaves generated sources intact and can leave its registration in the amalgamation. |
| You need a different architecture, a different dependency installation or version, or a clean source snapshot | Start in a separate clean base. Replacing a cached archive alone does not invalidate an already completed extraction or rebuild its dependent artifacts. |

To reset the **same** build completely, retain any artifacts you need, then move that base’s generated `out` directory aside.

If the cached ZIP lacks `ext\vec1\vec1.c`, refresh both the ZIP and the extracted tree. If [the Tcl adapter](tool/patch_sqlite_vec1.tcl) rejects the source, compare the initializer and CPU detection code in `vec1.c` with the fragments the adapter expects.

### Reproducing a build

The default inputs are not pinned. A fresh cache can select a different SQLite snapshot, ZLIB release, revision of any project extension (`main`), or FP16 revision (`master`). To reconstruct a build, retain the following inputs.

- The exact archives and extension C sources with their hashes. Record the SQLite check-in, ZLIB release, and extension and FP16 commits.
- The Conda ICU package version, build identifier, and target architecture. ICU comes from the active prefix, not the download cache.
- The MSVC toolset, target architecture, and build switches, including any individual extension overrides.
- The harness commit and any local changes to the driver, hooks, or Tcl tools. Those files determine how the cached inputs become the amalgamation.

Reusing a cache avoids downloading different source bytes. It does not reproduce the toolchain or Conda environment.

### Exit status

Most stages stop on a nonzero status. A dispatched diagnostic returns `100` and ends the build before downloads. Normal completion returns `0` only after [artifact collection](#packaged-artifacts) succeeds for the requested targets.

If a source-preparation or export script exits silently, the batch file reports the failed step, the caller, the interpreter, the Tcl script and the signed exit code on stderr. The build stops with that code. The driver checks for any nonzero value because a Windows process failure can return a negative code.

## Build internals

### Build workflow

The [driver](sqlite_msbuild.bat) forwards its arguments with `call :MAIN %*` and returns that subroutine’s exit status. `:MAIN` calls labeled procedures such as `call :CORE_ENV` in the same local CMD environment, skips disabled stages, and stops on checked errors. The table follows execution order. The [pipeline diagram](#resulting-build-pipeline) shows how the driver passes sources and objects to NMake.

| Stage | Driver procedures and result |
|---|---|
| 1. [Preflight](#msvc-activation-and-environment-verification) | `:CORE_ENV` sets defaults, locates tools, and creates [output directories](#directory-layout). [`msbuild.bat`](msbuild.bat) verifies MSVC before `:BUILD_OPTIONS` and the ICU and ZLIB options initialize the build. `:MAKE_DEBUG` handles [diagnostics](#nmake-targets-and-diagnostics) before downloads. |
| 2. [SQLite sources](#what-is-reused) | `:SQLITE_DOWNLOAD` calls [`download_file.bat`](download_file.bat) for `out\cache\sqlite.zip`. `:SQLITE_EXTRACT` calls [`extract_archive.bat`](extract_archive.bat) to prepare `out\sqlite`. |
| 3. [ZLIB](#zlib-staging-and-build) | With `USE_ZLIB=1`, `:ZLIB_DOWNLOAD` and `:ZLIB_EXTRACT` use the same [download](#download_filebat-walkthrough) and [extraction](#extract_archivebat-walkthrough) helpers. `:ZLIB_BUILD` checks `out\sqlite\compat\zlib` and runs the ZLIB target if needed. |
| 4. [ICU](#conda-icu-staging) | `:ICU_CONDA` stages or validates `compat\icu` for the selected architecture. |
| 5. [Target tree](#target-source-initialization) | `:SQLITE_BUILD_INIT` runs `.target_source`. When selected, `:EXTRA_SRC_STOCK` prepares the `ext/misc` modules, and `:EXTRA_SRC_THIRD` calls project hooks, in that order. |
| 6. [Build and export](#exports-and-import-library) | `:SQLITE_BUILD` passes `EXTRA_SRC` and the registered makefile fragments to NMake, which inherits `OPT_XTRA` and `TLIBS` from the environment. The driver requests `sqlite3.def`, replaces the export list, builds the requested targets and regenerates the import library. `:COLLECT_BINARIES` checks and publishes the [requested artifacts](#packaged-artifacts). |

### Directory layout

The driver sets `PROJDIR` to its own directory. It searches `tool\`, `tools\`, and `extra\` in order for `patch_sqlite_misc_autoext.tcl`. The first matching directory becomes `TOOLDIR`. The initializer patcher must therefore be present even for the bare preset. Paths below are relative to `PROJDIR`.

| Location | What belongs there |
|---|---|
| `tool\` (in the shipped layout) | Harness tools, including the extension patcher and include bundler. This is distinct from SQLite’s own `out\sqlite\tool\`. |
| `out\cache\` | Downloaded SQLite and ZLIB archives, the enabled extension C sources, and the FP16 archive if PBLOB is enabled. |
| `out\sqlite\` | Extracted SQLite source tree, including `Makefile.msc`, `ext\misc\`, and SQLite’s own build tools. |
| `out\sqlite\compat\` | Staged dependencies include `zlib\`, `icu\`, and `FP16-master\` when enabled. |
| `out\build\` | NMake working directory containing generated sources, `jimsh0.exe`, intermediate libraries, and build products before packaging. |
| `out\build\tsrc\` | Generated target-source workspace. The harness patches and bundles copies here, not the maintained source files. |
| `out\bin\` | Packaged shell and runtime DLLs. |
| `out\include\`, `out\lib\import\`, `out\lib\static\` | Packaged headers, DLL link artifacts, and static library, respectively. See [Packaged artifacts](#packaged-artifacts) for filenames. |

### MSVC activation and environment verification

When calling `msbuild.bat` independently, use a CMD session with command extensions and delayed expansion enabled (`cmd /e:on /v:on`). The SQLite driver enables both automatically.

The driver clears `DIRCMD` in its local environment before preflight. Standalone `msbuild.bat` also isolates its Visual Studio and ICU directory lookups so inherited options such as `/s` cannot turn bare names into recursive paths. Toolchain activation remains available to the caller, and the caller’s `DIRCMD` is preserved.

[msbuild.bat](msbuild.bat) runs **once** near the start of the SQLite harness, before architecture-specific dependency paths are selected. Despite its name, it does not build SQLite with MSBuild and does not install Visual Studio or Build Tools. Its job is to establish or validate the MSVC command-line environment required by the NMake build.

If `VSINSTALLDIR` is already defined, the helper skips activation and verifies the active x86 or x64 environment. Otherwise, it looks for `vcvars64.bat` in this order.

1. The explicit `VCVARS` setting or, if unset, `vcvars64.bat` on `PATH`.
2. The `Microsoft Visual Studio` directories under `%ProgramFiles%` and `%ProgramFiles(x86)%`, then `\dev\Microsoft Visual Studio` on the batch file’s drive.
3. Local or sibling Build Tools directories, then the directories named by `MSBUILDTOOLS`, `BUILDTOOLS`, and `MSBUILD`.

Automatic activation selects **x64**. For x86, start from an initialized x86 Native Tools Command Prompt. An x86 ICU build also needs a separately prepared x86 Conda environment with ICU. The target architecture determines the [ICU library and binary directories](#conda-icu-staging) (`lib`/`bin` for x86, `lib64`/`bin64` for x64) and the `/machine:` argument for [SQLite’s import library](#exports-and-import-library).

The same checks run after activation or reuse, including on a fully cached build. The required executables (`cl.exe`, `nmake.exe`, `link.exe`, `lib.exe`, `dumpbin.exe`, and `curl.exe`) must resolve on `PATH`.

| Check | Requirement and purpose |
|---|---|
| MSVC environment | `VisualStudioVersion` must be set, and `VCINSTALLDIR` must name an existing location. `VSCMD_ARG_TGT_ARCH` must be `x86` or `x64` (case-insensitive). The host architecture is not used to select the target. |
| `cl.exe` and `nmake.exe` | `cl.exe` compiles the generated C source. `nmake.exe` drives SQLite’s `Makefile.msc`. `msbuild.exe` is not used. |
| `lib.exe` | Generates the DLL import library from the export definition file. |
| `dumpbin.exe` | Reads ICU DLL machine types during verification and lists static-library symbols during export generation. |
| `curl.exe` | Downloads sources on a cache miss. |
| `link.exe` | Links the DLL and shell. The resolved executable must identify as the Microsoft Incremental Linker. The helper compares its location with the active `cl.exe` toolset and detects common MSYS/Git/Conda linker collisions. |
| Linker collision recovery | The helper checks the independently detected path against `__CONDA_PREFIX` when set. It preserves existing backups and verifies that the recovered linker belongs to the compiler directory. |
| Windows tar | The default extractor uses `%windir%\System32\tar.exe`. Preflight requires that file even when you [use 7-Zip](#switching-to-7-zip) for extraction. Another `tar.exe` on `PATH` does not satisfy the check. |
| External Tcl | `tclsh.exe` on `PATH` is reported if present. Its absence is a **warning**, not an error. The harness sets `TCLSH_CMD` to `out\build\jimsh0.exe` to run its Tcl source-preparation tools. It does not search `TCL_HOME` or modify `PATH` to locate Tcl. |
| Conda ICU (`USE_ICU=1`) | `CONDA_PREFIX` must be set, and `Library\bin` must contain a versioned `icuuc<digits>.dll`. `dumpbin /headers` checks each matching DLL’s PE machine code (`14C` for x86 and `8664` for x64). A missing, unreadable, or mismatched DLL fails verification. A match is printed with its path, machine, and target. This check also runs when the staged ICU tree already exists. |

#### Optional Conda setup

The [Conda environment scripts](pyenv/), [harness tests](#harness-tests), and [Python DLL-path diagnostic](tool/sqlite3_dll_path.py) run separately from the SQLite build.

The [bootstrap script](pyenv/Anaconda.bat) downloads the `win-64` Micromamba executable. [conda_far.bat](pyenv/conda_far.bat) calls its sibling `pyenv\msbuild.bat` before and after Conda activation. On success, the launcher sets `DISTUTILS_USE_SDK=1` for setuptools. The SQLite harness itself does not install Conda, ICU, Visual Studio, or Build Tools.

The [MSVC helper](msbuild.bat) checks the Microsoft signature in `link.exe /?` and compares the linker directory with the active `cl.exe` directory. Before activation, it looks for `<name>.bat` and `<name>\Library\usr\bin\link.exe` beside the script, independently of the working directory and the launcher. With a working Microsoft linker and no `__CONDA_PREFIX`, it warns about the local MSYS file and leaves it alone. Only `conda_far.bat` sets `__CONDA_PREFIX`. If the linker path under that prefix differs from the independently detected path, verification fails before any rename.

If a non-Microsoft linker is already active, its resolved path is the candidate. Without the launcher marker, automatic recovery requires the active `CONDA_PREFIX`, its matching bootstrap script and its exact MSYS linker path. An unmanaged collision fails. The helper preserves any existing `link_.exe` by choosing `link_1.exe`, `link_2.exe` and so on. After a rename it resolves both tools again and requires the Microsoft linker beside `cl.exe`. The launcher repeats the check after activation. Use `where.exe cl.exe` and `where.exe link.exe` to inspect resolution.

### Downloads and cache

| Component | On a cache miss | Cache target |
|---|---|---|
| SQLite | Fetch `https://sqlite.org/src/zip/sqlite.zip` (a source snapshot, not a pinned release). | `out\cache\sqlite.zip` |
| ZLIB | Fetch the current source archive from `https://zlib.net/current/zlib.tar.gz`. | `out\cache\zlib.tar.gz` |
| Project extension sources | The four external hooks fetch their sources from the respective `main` branches. Vec1 comes with SQLite. | `out\cache\<repository>\src\<name>.c` |
| FP16 (PBLOB only) | Fetch the [FP16](https://github.com/Maratyszcza/FP16) `master` archive. | `out\cache\fp16_master.zip` |

#### `download_file.bat` walkthrough

The driver and project hooks call [`download_file.bat`](download_file.bat) with the three required arguments `"NAME" "TARGET" "URL"`. `NAME` labels console messages. The helper resolves `TARGET` to a full path. Its parent directory must already exist.

1. **Check the cache.** If `TARGET` is a file, reuse it as-is without contacting the server. A directory at `TARGET` is an error. A leftover `<target>.part` is not a cache hit.
2. **Fetch on a miss.** Remove the old `<target>.log` if present, then issue a GET with `curl.exe` (no separate HEAD request). Curl follows redirects and retries transient failures up to three times. It writes the body to `<target>.part` and the response headers to `<target>.log`.
3. **Check the final response.** After curl succeeds, `:PARSE_HEADERS` reads the log. Each HTTP status line resets the saved content type, so an earlier redirect cannot supply it. The final response must have status `200` and a nonempty `Content-Type` other than `text/html` (case-insensitive, ignoring parameters). The helper does not inspect the payload or any archive members.
4. **Publish or fail.** Only after validation does the helper rename `<target>.part` to `TARGET`. A failed transfer or rejected response leaves the cache target unpublished. On exit, the helper attempts to remove any leftover partial file. It returns `0` for a cache hit or completed download, and `1` on error, including a failed rename or cleanup.

There is no automatic refresh, checksum verification, ETag check, or version comparison. To fetch a file again, move its cache entry aside. See [Reproducing a build](#reproducing-a-build) for what to retain.

#### Network access

A cold build uses `sqlite.org` for SQLite, `zlib.net` for ZLIB if selected, `raw.githubusercontent.com` for the selected project sources, and GitHub and its archive redirect host for FP16 when needed. ICU is staged from the active Conda prefix. Fully cached source downloads need no network requests. The same local tool and ICU preflight checks still run.

#### Download validation and logs

To diagnose a rejected response, inspect the header log beside the target (for example, `out\cache\sqlite.zip.log` or `out\cache\zlib.tar.gz.log`). It contains the redirect chain and final response headers. Curl progress and errors go to the console, along with the helper’s validation result.

The harness removes old `out\stdout.log` and `out\stderr.log` during setup. Neither is a general build transcript.

### `extract_archive.bat` walkthrough

[`extract_archive.bat`](extract_archive.bat) takes `"NAME" "FLAG" "SRC" "DST"`. `NAME` labels console messages. `FLAG` is the expected on-disk path under `DST` of a file or directory from the archive, not the interruption marker. When a distribution ships inside a version-suffixed top-level directory, the caller supplies the unversioned directory name in `FLAG` without having to know the release version.

1. **Check for reuse.** The archive file (`SRC`) and destination directory (`DST`) must exist, even on a rerun. If `FLAG` exists and `DST\<archive-name>.part` does not, return success without invoking tar. If the marker exists, retry even if `FLAG` is already present.
2. **Find the container name.** Take the path of `FLAG` relative to `DST`, append `*` to its first component only, and pass that glob to Windows `tar -tf`. The helper creates or reuses the interruption marker to hold the listing. The matched path reveals the actual top-level directory name, including any version suffix. No match is an error. Use an archive with one matching root. The glob neither validates a version nor rejects ambiguous matches.
3. **Extract, then strip the suffix.** Extract the whole archive into `DST` and check that the listed member exists on disk. If the container name differs from the one in `FLAG`, rename the extracted directory to the expected name. If the names already match, no rename is needed. Keep the destination clear of conflicting entries.
4. **Finish or retry.** Verify that `FLAG` exists at its final path, then remove the marker. A failed probe or extraction returns a nonzero status and leaves the marker for the next run. Files already extracted are not rolled back. Unlike the downloader’s `.part` file, the extraction marker does not hold archive data.

**ZLIB example.** The archive has a `zlib-<version>` root. The driver supplies `out\sqlite\compat` as `DST` and `zlib\win32\Makefile.msc` beneath it as the flag. The tar command below runs from the build base.

| Step | Path or operation |
|---|---|
| On-disk flag supplied by the caller | `out\sqlite\compat\zlib\win32\Makefile.msc` |
| List the archive using the derived glob | `"%windir%\System32\tar.exe" -tf "out\cache\zlib.tar.gz" "zlib*/win32/Makefile.msc"` |
| Example member reported by tar | `zlib-1.3.1/win32/Makefile.msc` |
| Rename after extraction | Rename `zlib-1.3.1` to `zlib` under `DST`. The makefile is now at the supplied flag path. |

#### Switching to 7-Zip

[`sqlite_msbuild.bat`](sqlite_msbuild.bat) calls `extract_archive.bat` by default. To use 7-Zip, put `7z.exe` on `PATH` and replace `extract_archive.bat` with [`extract_archive_7z.bat`](extract_archive_7z.bat) in `:SQLITE_EXTRACT` and `:ZLIB_EXTRACT`. Both helpers take `"NAME" "FLAG" "SRC" "DST"` in that order. The [PBLOB hook](sqlite_ext_pblob.bat) extracts FP16 separately. To switch it as well, make the same replacement in `:FP16_EXTRACT`.

With `USE_ICU=1`, the build already requires an active Conda environment containing ICU. If `7z.exe` is unavailable system-wide, the simplest option on x64 is to install the [`7zip` package](https://anaconda.org/conda-forge/7zip) in that environment.

7-Zip supports a broader range of compression algorithms than Windows tar. It handles ZIP files directly, but compressed tar archives (`.tar.*`) require two steps. For `out\cache\zlib.tar.gz`, the helper first decompresses the gzip layer, leaving the `.tar` file beside the download. It then probes the `.tar` with `7z l -ba` and extracts it into `DST` with `7z x`. Both extraction steps use `-y` to overwrite partial output without prompting. If the outer step fails, the helper returns its exit code before probing the inner archive and leaves the interruption marker for a retry.

### ZLIB staging and build

When `USE_ZLIB=1`, the driver checks for `out\sqlite\compat\zlib\zlib1.dll` after [extraction](#extract_archivebat-walkthrough). If the DLL is missing, the driver runs SQLite’s `zlib` target with `ZLIBLIB=all` to build both the static library and the DLL. An existing DLL skips only this explicit invocation.

The default SQLite build links `zlib.lib` statically. Building the shell can invoke the upstream [ZLIB recipe](https://github.com/sqlite/sqlite/blob/915d9c4acea4a9036d1df7dcf9e8bd747ba726c4/Makefile.msc#L2383-L2384) again. It cleans the ZLIB outputs before rebuilding the selected library. The collector copies `zlib1.dll` if it remains. Its absence does not indicate that SQLite lacks ZLIB support.

### Conda ICU staging

Conda supplies the ICU headers, import libraries, and runtime DLLs, including the data DLL needed for locale-sensitive operations. Staging one installation prevents a build from mixing files from different prefixes. The checks below establish file presence, nonzero size, and matching runtime names. They do **not** exercise a data-dependent ICU operation.

On first use, `:ICU_CONDA` stages one installation.

1. Check for `%CONDA_PREFIX%\python.exe` and `%CONDA_PREFIX%\Library\bin\icuinfo.exe`. Neither executable is run.
2. Copy the headers, import libraries, DLLs, and `icuinfo.exe` into a fresh `out\sqlite\compat\icu.stage`.
3. Remove unversioned `icu??.dll` and `icutest*.dll` from the staging directory, then validate the remaining set.
4. After validation succeeds, write `.icu-staged` and rename `icu.stage` to `icu`.

Compilation, linking, and packaging use the following paths.

| Source under `%CONDA_PREFIX%\Library` | Destination under `out\sqlite\compat\icu` for x86 | Destination for x64 |
| --- | --- | --- |
| `include\unicode\` (header tree) | `include\unicode\` | `include\unicode\` |
| `lib\icu??.lib` | `lib\` | `lib64\` |
| `bin\icu*.dll` and `bin\icuinfo.exe` | `bin\` | `bin64\` |

A valid set contains exactly one versioned common DLL (`icuuc<digits>.dll`) and these nonempty files.

- Required headers include `unicode\utypes.h`, `unicode\ucol.h`, `unicode\uregex.h`, and `unicode\ustring.h`.
- Import libraries include `icudt.lib`, `icuuc.lib`, and `icuin.lib`.
- Runtime files include `icuinfo.exe`, the common DLL, and `icuin<digits>.dll` and `icudt<digits>.dll` with the **same suffix** as the common DLL.

On later runs, the harness requires `.icu-staged` and revalidates the files already staged. It does not fill missing components from the active prefix or refresh them when Conda changes. Only runtime DLLs are collected into `out\bin`. The staged ICU headers, import libraries, and `icuinfo.exe` stay in the compatibility tree.

### FP16 headers for PBLOB

The [PBLOB hook](sqlite_ext_pblob.bat) uses `out\cache\fp16_master.zip`. Its extraction flag is `out\sqlite\compat\FP16-master\`. The same [interruption-marker rule](#extract_archivebat-walkthrough) applies. Even when extraction is skipped, the hook installs `fp16.h` and the `fp16` subtree from `FP16-master\include\` under `out\build\tsrc\`. Disabling the hook skips both the ZIP and the header copy.

The hook calls [`copy_here.tcl`](tool/copy_here.tcl) with `--header-tree-to "%TSRC%" --owner "%~nx0"` followed by both input paths. The copier reserves both basenames in `.extension-owners` before replacing either entry. A custom `--header` declaration for either name fails in either hook order, including case variants on Windows. A retry must match the hook and both original paths.

Bootstrap Jim checks existing trees for reparse points. The copier stages both inputs, swaps the directory and installs the public header by rename. Existing hard links keep their original contents. If the header install fails, the copier rolls back the directory as well. If an older harness left unclaimed FP16 files, move `out\build` aside and rebuild to regenerate `tsrc`.

### Makefile settings

`:BUILD_OPTIONS` sets the following `Makefile.msc` variables.

| Setting | Role |
|---|---|
| `SESSION=1` | Enable the SQLite session extension. |
| `RBU=1` | Enable resumable bulk updates. |
| `API_ARMOR=1` | Enable additional SQLite API misuse checks. |
| `SYMBOLS=0` | Do not request debug symbols through this setting. This is separate from generating DLL exports. |

The script does not set `NO_TCL` or `WITHOUT_JIMSH`. It initializes `EXTRA_SRC` to an empty list of source paths. The `ext/misc` stage and project hooks extend that list. It is separate from the compiler definitions below.

### SQLite compile-time options

The harness also clears inherited `OPT_XTRA` and builds its own compiler options. The base definitions appear in script order below.

```text
SQLITE_ENABLE_NORMALIZE
SQLITE_ENABLE_FTS4=1
SQLITE_ENABLE_FTS3_PARENTHESIS
SQLITE_ENABLE_FTS3_TOKENIZER
SQLITE_ENABLE_EXPLAIN_COMMENTS=1
SQLITE_ENABLE_OFFSET_SQL_FUNC=1
SQLITE_ENABLE_QPSG
SQLITE_ENABLE_STAT4
SQLITE_DQS=0
SQLITE_LIKE_DOESNT_MATCH_BLOBS
SQLITE_MAX_EXPR_DEPTH=100
SQLITE_MAX_ATTACHED=100
SQLITE_OMIT_DEPRECATED
SQLITE_DEFAULT_FOREIGN_KEYS=1
SQLITE_DEFAULT_SYNCHRONOUS=1
SQLITE_TRUSTED_SCHEMA=1
SQLITE_USE_URI=1
SQLITE_SOUNDEX
```

SQLite’s `Makefile.msc` enables FTS5 through its standard `OPT_FEATURE_FLAGS` when `MINIMAL_AMALGAMATION=0` (the upstream default). The harness supplies the additional FTS4 definition through `OPT_XTRA`.

With `SQLITE_TRUSTED_SCHEMA=1`, `PRAGMA trusted_schema` returns `1` on a fresh library connection. The SQLite CLI sets its own connection to `OFF` during normal startup.

`USE_ICU=1` also adds `SQLITE_ENABLE_ICU_COLLATIONS`. Each enabled extension stage appends its own definitions.

### Target-source initialization

Before staging any extension, `:SQLITE_BUILD_INIT` changes to `out\build` and requests the target tree.

```cmd
nmake /nologo "TOP=%SQLITEDIR%" /f "%SQLITE_MAKEFILE%" .target_source
```

Directory setup creates `out\build\tsrc`, but an empty directory is not a prepared source tree. When SQLite’s [`.target_source` rule](https://github.com/sqlite/sqlite/blob/915d9c4acea4a9036d1df7dcf9e8bd747ba726c4/Makefile.msc#L1957-L1969) runs, it recreates and populates `tsrc` with the sources and generated files needed for the target. The extension steps work on those copies, after generation and before compilation. Do not maintain edits in `tsrc`.

### Stock SQLite extensions

With `SQLITE_EXTRA=1`, `:EXTRA_SRC_STOCK` selects the following 15 modules from SQLite’s `ext\misc` and enables the corresponding compiler definitions.

| Source file | Compile definition |
|---|---|
| `compress.c` | `SQLITE_ENABLE_COMPRESS` |
| `csv.c` | `SQLITE_ENABLE_CSV` |
| `decimal.c` | `SQLITE_ENABLE_DECIMAL` |
| `fuzzer.c` | `SQLITE_ENABLE_FUZZER` |
| `noop.c` | `SQLITE_ENABLE_NOOP` |
| `prefixes.c` | `SQLITE_ENABLE_PREFIXES` |
| `regexp.c` | `SQLITE_ENABLE_REGEXP` |
| `remember.c` | `SQLITE_ENABLE_REMEMBER` |
| `rot13.c` | `SQLITE_ENABLE_ROT` |
| `series.c` | `SQLITE_ENABLE_SERIES` |
| `sha1.c` | `SQLITE_ENABLE_SHA` |
| `shathree.c` | `SQLITE_ENABLE_SHATHREE` |
| `sqlar.c` | `SQLITE_ENABLE_SQLAR` |
| `uint.c` | `SQLITE_ENABLE_UINT` |
| `uuid.c` | `SQLITE_ENABLE_UUID` |

### Source-preparation tools

The driver and the four bundled hooks for amalgamated extensions call [`stage_sources.bat`](tool/stage_sources.bat) with an owner followed by pairs of arguments. Use `ext/misc` for the stock group or `%~nx0` in a hook. Supply at least one `.c` source. The helper stages each file under its basename in `%TSRC%`. Within a driver run, declare each basename once, even across calls by the same owner. The check ignores case. A subsequent build can restage the same inputs.

| Argument pair | How the helper uses the file |
|---|---|
| `ROT "rot13.c"` | Checks the initializer against the guard suffix `ROT`, adds `-DSQLITE_ENABLE_ROT` to `OPT_XTRA` and appends the source to `EXTRA_SRC`. |
| `--plain "helper.c"` | Bundles C code that needs no SQLite registration. The path goes into `PLAIN_SRC` for the driver to append after the dispatcher decision. |
| `--header "helper.h"` | Stages a local include with the same ownership checks. The bundler follows it from the C sources. Headers stay out of both source lists. |

Use a `.c` file for each guarded or plain input. Use `--header` for local includes such as `.h` and `.inc` files. A C file cannot serve as a header. Role and duplicate checks precede copying.

One call can mix all three kinds of input. The helper copies the entire group, changes to `%TSRC%`, passes only the guarded sources to the initializer patcher, then bundles all C sources. A group without guarded sources skips the patcher. The helper publishes compiler definitions and both source lists only after the bundle succeeds. Vec1 uses its own adapter and the same initializer patcher.

Declare every local dependency with its C source in the same call, including transitive headers. A source path such as `src\inc\helper.h` becomes `tsrc\helper.h`. Write `#include "helper.h"` or `#include <helper.h>`. An include spelled `"inc/helper.h"` still refers to a subdirectory. Every declared header must be reachable by literal includes from the group’s C roots. An unused or unreachable declaration fails the stage. Compiler-supplied external headers can remain undeclared. A later hook cannot retroactively expand a missing include in an earlier group.

For a plain module whose `helper.h` includes `values.inc`, place this hook beside the driver. The implementation and both local includes reside under `src`.

```cmd
@echo off
call "%TOOLDIR%\stage_sources.bat" "%~nx0" ^
    --plain "%PROJDIR%\src\helper.c" ^
    --header "%PROJDIR%\src\helper.h" ^
    --header "%PROJDIR%\src\values.inc"
exit /b %ERRORLEVEL%
```

SQLite’s `jimsh0.exe` runs the following tools.

| Tool | Working directory and arguments | Result |
|---|---|---|
| [`copy_here.tcl`](tool/copy_here.tcl) | Pass `--files-to "%TSRC%" --owner "caller"` followed by one or more literal file paths. Relative paths resolve from the caller’s working directory. | Copies each source in binary mode to an existing directory and checks the staged byte count before installation. |
| [`patch_sqlite_vec1.tcl`](tool/patch_sqlite_vec1.tcl) | Pass the upstream source path and the output path. The hook adds `--owner "%~nx0"`. Absolute paths work from any directory. | Stages a fresh `tsrc\vec1.c` for [static dispatch](#tcl-adapter-and-per-connection-dispatch). |
| [`patch_sqlite_misc_autoext.tcl`](tool/patch_sqlite_misc_autoext.tcl) | Run from `tsrc` with `--expect-guards GUARD FILE ...` or just the staged C filenames. | Adapts or recognizes initializers and writes `misc_ext_init.c` in the current directory, preserving earlier registrations. |
| [`bundle_extra_src.tcl`](tool/bundle_extra_src.tcl) | Run standalone from `tsrc` with bare C or header filenames. | Rewrites changed targets and dependencies in place, dependencies first. |
| [`bundle_staged.tcl`](tool/bundle_staged.tcl) | Run from `tsrc` with C roots. For declared includes, append `--headers` and their basenames. | Checks reachability before writing and expands local includes into the selected C roots only. |

Keep `stage_sources.bat`, the five Tcl scripts and [`file_utils.tcl`](tool/file_utils.tcl) together in `TOOLDIR`. Each Tcl script converts backslashes in `[info script]` before calling Jim’s `file dirname`, so it can find the helper from any working directory.

Run the patcher on regular files staged in `tsrc`. Quote an existing filename containing spaces. In filename-only mode, an argument that does not identify an existing file can hold a space-separated list of simple filenames. In paired mode, each filename is literal. For example, `--expect-guards DEMO demo.c` checks that the initializer in `demo.c` requires `SQLITE_ENABLE_DEMO`. Supply the suffix `DEMO` without the prefix. The patcher identifies an input by its staged path, so identical registrations at the same path count as retries.

The patcher rejects an empty input list, missing files, symbolic links in the final path component, unsupported or ambiguous definitions, and conflicting registrations before installing any replacement in that invocation. Copies already staged and earlier hook calls remain in effect.

Before importing earlier registrations, the patcher rejects a linked or nonregular `misc_ext_init.c`. It checks the entire generated dispatcher against its declarations, including the guarded calls and `SQLITE_AUTOEXT_LIST`. It also accepts a file consisting solely of complete untagged guarded declarations. An untagged declaration has no known owner and cannot establish a safe retry. If validation fails, regenerate the dispatcher from the selected sources.

The bundler resolves quoted and angle-bracket includes from `tsrc` at every depth. It checks the whole graph for cycles before changing files. Both graph walks use Tcl arrays to keep deep include chains off Jim’s call stack. The harness expands dependencies in memory and rewrites only the selected C roots. Declared headers, SQLite headers and other hooks’ files keep their original bytes. Calling `bundle_extra_src.tcl` directly with bare filenames retains its standalone behavior of rewriting changed dependencies before their parents. Bare `sqlite3.h` and `sqlite3ext.h` become comments. Ordinary nonlocal includes remain for the compiler.

An embedded header with `#pragma once` gets a guard derived from its normalized path relative to `tsrc`. The definition appears at the pragma site. If the first include is inside `#if 0`, the next active include still supplies the definition. Independent source groups use the same guard for the same header. The header itself retains its pragma, and conventional include guards remain intact.

#### Converting a loadable entry point

For automatic conversion, supply a function definition with a signature such as `int sqlite3_demo_init(sqlite3 *db, char **pzErrMsg, const sqlite3_api_routines *pApi)`. The parameter names may vary.

Include `sqlite3ext.h`, use `SQLITE_EXTENSION_INIT1` at file scope and call `SQLITE_EXTENSION_INIT2` once with the API argument. The patcher ignores prototypes, comments, literals and preprocessing directives when identifying definitions. A block comment spanning several lines inside a macro keeps the remaining text in the directive. It recognizes the usual `_WIN32` export block but does not evaluate conditional compilation. Use a dedicated adapter for alternative definitions or direct access to the API table.

The scanner joins continued lines before recognizing comments and directives, then maps edits back to the original source. Reserve the generated core and helper identifiers, including macro names such as `sqlite3DemoInitBody`. A mention inside another macro’s replacement text is harmless.

The patcher keeps the original body in a private function shared by two entry points. The loadable entry forwards all three arguments, including the loader’s error pointer. The core entry supplies a local error pointer, frees any SQLite-allocated diagnostic and returns the status to the dispatcher. SQLite’s static extension macros handle API setup in the core build. If the module already defines `int sqlite3<Name>Init(sqlite3 *db)`, the dispatcher can call it directly.

#### Initializer names and collisions

The patcher derives the core symbol and guard from the C entry point. For `sqlite3_<name>_init`, it capitalizes each underscore-separated part of `<name>` for the core symbol and uppercases `<name>` for the guard. It recognizes a loadable definition, a core definition, or a matching pair. When both exist, the loadable name determines the guard. For a core-only definition, the patcher separates lowercase-to-uppercase transitions with underscores and converts the result to uppercase.

| Entry point in the staged source | Core symbol | Compiler guard |
|---|---|---|
| `sqlite3_rot_init` in `rot13.c` | `sqlite3RotInit` | `SQLITE_ENABLE_ROT` |
| `sqlite3_sha_init` in `sha1.c` | `sqlite3ShaInit` | `SQLITE_ENABLE_SHA` |
| `sqlite3_extension_init` | `sqlite3ExtensionInit` | `SQLITE_ENABLE_EXTENSION` |
| `sqlite3FooBarInit` alone | `sqlite3FooBarInit` | `SQLITE_ENABLE_FOO_BAR` |
| `sqlite3_json2_text_init` | `sqlite3Json2TextInit` | `SQLITE_ENABLE_JSON2_TEXT` |
| `sqlite3Json2TextInit` alone | `sqlite3Json2TextInit` | `SQLITE_ENABLE_JSON2TEXT` |

The last two rows yield different guards for the same core symbol because the digit in `Json2Text` does not introduce a word boundary. The patcher records the staged path and exact guard with each declaration in `misc_ext_init.c`.

Each source needs a unique initializer and guard. Only one source can export `sqlite3_extension_init`. Renaming the file leaves the C symbol unchanged. Give each loader a distinct entry point or supply a dedicated adapter such as [Vec1’s](tool/patch_sqlite_vec1.tcl). The dispatcher reserves `sqlite3ExtraAutoExtInit`.

For `sqlite3_demo_init`, pass `DEMO` to the staging helper. A static hook must append the corresponding `-DSQLITE_ENABLE_DEMO` to `OPT_XTRA` itself. The patcher emits `#ifdef` tests. Defining a guard to `0` still includes the call. Disabling a hook through its switch omits the definition.

A retry is valid only when the staged path, symbol and guard all match. The patcher checks the current group against itself and any existing registrations. The driver runs the patcher once for the selected `ext/misc` modules, if any, and separately for each enabled hook. For a conflict, identify the two registrations in the diagnostic and follow the [rebuild procedure](#cleaning-and-rebuilding).

#### File staging and recovery

SQLite recreates `tsrc` when its `.target_source` rule runs. Before a group writes any sources, `--owner` reserves its basenames in `tsrc\.extension-owners`. A retry must match the hook and original source path. Existing SQLite files, a different owner, and the reserved dispatcher name are rejected. A failed stage can leave its reservations for the same caller to retry. Outside the harness, `--files-to` without `--owner` allows ordinary file replacement.

MSVC’s bootstrap Jim expands pathnames with `_fullpath`. To detect directory junctions and other reparse points, the Tcl tools check existing components against `dir /b /a:-l` listings, starting at the common directory. The tools clear `DIRCMD` in the child process and accept a bare or qualified name only if it identifies a direct child of the directory being checked. They check `tsrc` itself and each existing component below it before following local includes or writing through a staged path. Each tool caches parent listings for its input checks. The Vec1 adapter checks both paths, using the destination’s parent when the file is new. If a lookup fails and a rejected qualified row has the requested basename, the diagnostic includes that row and the parent directory.

1. If the Vec1 output exists, the adapter compares both complete normalized paths, folding Windows case and slash differences. It rejects an output with the same normalized path as the upstream file. This comparison cannot identify distinct hard links. The staged rename replaces the output entry without writing through a hard link. A clean build can create a new destination without asking Jim to normalize a missing file.
2. `with_staged_file` reserves a numbered sibling such as `vec1.c.0.tmp` with exclusive creation. It skips occupied names and needs no `pid` command. After the writer finishes, the helper flushes and closes the channel. For a binary copy, it compares the closed file’s size with the source size recorded before copying. A write error or size mismatch stops installation and leaves the previous file in place.
3. A fresh file needs one rename. For an existing file, Windows Jim removes the target of a forced rename before attempting the move. The helper therefore reserves a backup such as `vec1.c.0.tmp.orig`, moves the original there, and installs the staged file without forcing the rename. Success removes the backup. Failure restores it. If restoration also fails, the error names the retained backup. Recover that file before retrying.

Ordinary source files are installed independently. A later failure leaves earlier replacements in place. The [FP16 header and directory](#fp16-headers-for-pblob) share a rollback step. An interrupted process or concurrent writers can still require manual recovery.

Outside the build, [`replace.tcl`](tool/replace.tcl) uses the same writer. Without a destination option, `copy_here.tcl` accepts paths and glob patterns, stages each file or directory in the current directory and uses the same rollback procedure. MSVC’s bootstrap Jim uses CMD directory listings for wildcard expansion, directory copies and recursive cleanup to avoid truncating a search handle on x64. The standalone copier checks the old destination tree for reparse points before installing its replacement. If cleanup fails after installation, the diagnostic identifies the live destination and the backup location. A retry skips occupied staging directories and preserves any remaining backup files.

[`generate_exports.tcl`](tool/generate_exports.tcl) reads and writes streams and has no file replacement step.

### How extensions enter the amalgamation

The batch entry point `:MAIN` coordinates the build. Both compilation paths share one generated C dispatcher. With `SQLITE_EXTRA_AUTOEXT=sqlite3ExtraAutoExtInit`, SQLite calls that dispatcher on each new connection. Applications need no extension DLL or `.load` command.

The driver prepares the 15 `ext/misc` modules as one group when `SQLITE_EXTRA=1`. It then runs the enabled project hooks. All registered extensions share one [registry](#initializer-names-and-collisions). The [source-preparation tools](#source-preparation-tools) bundle headers only for sources entering `sqlite3.c`. Static hooks register their initializers here and supply their own compilation rules.

| Order | What determines it | Effect |
|---|---|---|
| Source order in `sqlite3.c` | `Makefile.msc` passes `EXTRA_SRC` to `mksqlite3c.tcl`. | The `ext/misc` sources come first, followed by the dispatcher when needed, then the guarded project sources and finally any plain C sources. RegexpMatches can use `regexp.c` because its implementation appears earlier in the same translation unit. |
| Object order at link time | [Static hooks](#static-extension-hooks) append their objects to `TLIBS` in the order the driver calls the hooks. | The caller’s link inputs come first. Each hook controls the order of its own objects. |
| Initialization order on each connection | The patcher sorts by initializer stem (`Alpha` in `sqlite3AlphaInit`). | The dispatcher calls enabled initializers in that order and stops at the first error. Hook filenames do not determine this order. |

With `SQLITE_EXTRA=1`, `:EXTRA_SRC_STOCK` appends the `ext/misc` files and dispatcher to `EXTRA_SRC` and sets `SQLITE_EXTRA_AUTOEXT`. Otherwise, `:EXTRA_SRC_THIRD` prepends the dispatcher and sets the definition when either `EXTRA_SRC` or `STATIC_EXTRA` is nonempty. If only static hooks are selected, `EXTRA_SRC` contains just the dispatcher.

The driver then appends `PLAIN_SRC` to `EXTRA_SRC`. A hook that stages only plain C can therefore add code to `sqlite3.c` without generating `misc_ext_init.c` or defining `SQLITE_EXTRA_AUTOEXT`. Appending directly to `EXTRA_SRC` in a hook still requests the dispatcher.

The dispatcher defines `SQLITE_AUTOEXT_LIST` for later sources in the amalgamation. Each defined initializer guard contributes a quoted lowercase name followed by a comma. [InfoSchema](https://github.com/pchemguy/SQLiteInfoSchema#autoexts-optional) supplies the array brackets and the selected SQLite built-ins.

### Static extension hooks

A static hook selects separately compiled objects for the SQLite archive, DLL, and shell. Use one when a source needs its own compiler flags or multiple compilations. The hook supplies the link inputs. Its makefile fragment tells NMake how to compile the objects and which targets depend on them.

| Variable | Contents after all hooks run | Consumer |
|---|---|---|
| `EXTRA_SRC` | Ordered amalgamated source paths, including `misc_ext_init.c` when needed | SQLite’s amalgamation generator |
| `PLAIN_SRC` | Staged plain C paths in hook order | `:EXTRA_SRC_THIRD` appends them to `EXTRA_SRC` after selecting the dispatcher |
| `OPT_XTRA` | SQLite compiler definitions, including each initializer guard | Upstream compiler settings |
| `STATIC_EXTRA` | `1` if any static hook needs the dispatcher, otherwise undefined | `:EXTRA_SRC_THIRD` checks the flag when deciding whether to include `misc_ext_init.c` |
| `TLIBS` | The caller’s link inputs followed by the objects from each enabled static hook | SQLite’s librarian and linker commands |
| `STATIC_RULES` | One `/f "path"` argument per static hook | Both NMake calls in `:SQLITE_BUILD`, after SQLite’s `Makefile.msc` |

`:BUILD_OPTIONS` clears `EXTRA_SRC`, `PLAIN_SRC`, the per-run basename list `STAGED_NAMES`, `OPT_XTRA`, `STATIC_EXTRA`, and `STATIC_RULES`. It preserves the caller’s `TLIBS` and sets `SQLITE_MAKEFILE` to SQLite’s upstream `Makefile.msc`. Disabled hooks leave all settings untouched. The driver tests `if defined STATIC_EXTRA`, so setting it to `0` would still request the dispatcher.

#### Resulting build pipeline

```mermaid
flowchart TD
    A["sqlite_msbuild.bat"] --> B["Discover project hooks"]
    A -->|"ext/misc modules"| C["Amalgamated extensions"]
    B --> C
    B -->|"Plain C"| P["PLAIN_SRC"]
    P -->|"Append after dispatcher selection"| E
    B --> D["Static extension hooks"]
    C --> E["EXTRA_SRC"]
    C --> H["Include dispatcher"]
    D -->|"Set STATIC_EXTRA=1"| H
    H --> E
    D -->|"Append selected objects"| J["TLIBS"]
    D --> G["STATIC_RULES"]
    G -->|"Prerequisites and recipes"| K["Build selected objects"]
    I["SQLite Makefile.msc"] -->|"Compiler settings"| K
    I --> L["Generate sqlite3.c"]
    E --> L
    K --> M["Build libsqlite3.lib"]
    L --> M
    J --> M
    M --> N["Generate and replace sqlite3.def"]
    N --> O["Build requested targets"]
    K -->|"DLL and shell prerequisites"| O
    J --> O
```

NMake reads SQLite’s `Makefile.msc` first, so each fragment can use SQLite’s target names and compiler macros. A [dependency line without a recipe](https://learn.microsoft.com/en-us/cpp/build/reference/description-blocks?view=msvc-170#targets-in-multiple-description-blocks) adds the extension’s objects to the prerequisites of `libsqlite3.lib`, `$(SQLITE3DLL)`, and `$(SQLITE3EXE)`. NMake combines the prerequisites from all fragments and retains SQLite’s original commands.

The first NMake call in [`:SQLITE_BUILD`](#exports-and-import-library) requests only `sqlite3.def`. Its dependency on `libsqlite3.lib` brings in the selected objects. The final call forwards the driver’s arguments. With no target specified, SQLite’s default `core` target builds the DLL, static library, and shell.

With the standard amalgamation and shell settings, `Makefile.msc` passes `TLIBS` to `lib.exe` for `libsqlite3.lib` and to the linker for the DLL and shell. The shell compiles its own copy of `sqlite3.c`, so adding the objects only to the archive would leave the shell’s dispatcher calls unresolved. Utility targets with independent link commands are outside this integration.

**Rebuilding after a change.** The fragment’s prerequisites let NMake rebuild a requested target when an extension object is newer. `TLIBS` alone supplies no dependency information. Follow the [clean rebuild procedure](#cleaning-and-rebuilding) for changes to amalgamated inputs, the dispatcher, or the build configuration.

#### Recompiling the amalgamation

Prefer the packaged [static or import library](#static-library-vs-import-library). When recompiling `sqlite3.c`, preserve the effective SQLite compiler command, including `OPT_XTRA`, `SQLITE_EXTRA_AUTOEXT=sqlite3ExtraAutoExtInit`, and each selected initializer guard such as `SQLITE_ENABLE_VEC1`. Link the matching objects, CRT, and dependency libraries. The dispatcher references external initializers only when their guards are defined. A build missing a definition can link successfully and omit registration. Run a [functional query](#functional-sql-checks) on a fresh connection.

Keep separately compiled sources such as `vec1.c` out of `EXTRA_SRC`. Including them in `sqlite3.c` as well would duplicate their implementations and prevent per-object control of CPU flags.

### Exports and import library

`:SQLITE_BUILD` works in `out\build`. The definition file and the two `.lib` files have different roles in its four steps.

1. **Generate the initial definition file.** NMake updates `libsqlite3.lib` and its prerequisites before generating `sqlite3.def`. The archive supplies the symbols for the export scan.

   ```cmd
   nmake /nologo "EXTRA_SRC=%EXTRA_SRC%" "TOP=%SQLITEDIR%" /f "%SQLITE_MAKEFILE%" %STATIC_RULES% sqlite3.def
   ```

2. **Replace `sqlite3.def`.** `:SQLITE_EXPORTS` captures `dumpbin /linkermember:2 libsqlite3.lib` output in `exports.txt` and passes it to [generate_exports.tcl](tool/generate_exports.tcl) using the existing `jimsh0.exe`. The parser accepts names matching `[A-Za-z0-9]+_[A-Za-z0-9_]*` or `sqlite3[0-9A-Za-z]+Init`, including custom extension symbols. It strips an optional leading underscore and numeric `@N` suffix, then sorts and deduplicates the names. Matching and sorting are case-sensitive. The parser writes the `EXPORTS` header and symbol list to redirected stdout, then calls `flush stdout` to detect buffered write errors. The driver moves `sqlite3.def.tmp` over `sqlite3.def` only after the parser exits successfully.
3. **Run the requested build.** The final NMake invocation uses the same prepared sources. Here, `%*` is the target or options passed to the main batch file. With no arguments, NMake uses its default target.

   ```cmd
   nmake /nologo "EXTRA_SRC=%EXTRA_SRC%" "TOP=%SQLITEDIR%" /f "%SQLITE_MAKEFILE%" %STATIC_RULES% %*
   ```

4. **Regenerate the import library.** `lib.exe` uses the replacement definition file and the active MSVC target (`x86` or `x64`). It writes `sqlite3.lib`. The static archive inspected in step 2 is `libsqlite3.lib`.

   ```cmd
   lib /def:"%BUILDDIR%\sqlite3.def" /out:"%BUILDDIR%\sqlite3.lib" /machine:%VSCMD_ARG_TGT_ARCH%
   ```

Each run opens both temporary files for overwrite. A failed `dumpbin`, a missing `sqlite3_open` in the parsed list, a failed flush or a failed definition replacement aborts the build before the final NMake and import-library steps. Temporary files left by an interrupted run are not reused. The required core symbol checks the parser output. It cannot validate the whole ABI.

**x86 and x64.** `_sqlite3_open` and `sqlite3_open` both normalize to `sqlite3_open`, following the decoration handling of [SQLite’s own export rule](https://github.com/sqlite/sqlite/blob/915d9c4acea4a9036d1df7dcf9e8bd747ba726c4/Makefile.msc#L1872-L1876) without restricting exports to SQLite’s built-in API prefixes. Test the linked DLL to verify the intended ABI. Before distributing either architecture, open a matching MSVC developer prompt and use `dumpbin /exports out\bin\sqlite3.dll` to check for `sqlite3_open` and the expected custom exports, then link and run a matching-architecture client using the packaged import library and DLL. See [Harness tests](#harness-tests).

## Extending and testing the harness

### Adding a hook

With `USE_EXTRAS=1` (the default), `:EXTRA_SRC_THIRD` calls each hook with no arguments after `out\build\tsrc` is ready and before SQLite is built. Hooks still run when `SQLITE_EXTRA=0`.

1. **Name and locate the hook.** Place `sqlite_ext_<name>.bat` beside `sqlite_msbuild.bat`. Discovery matches every file named `sqlite_ext_*`, not just `.bat` files, so keep notes and source files outside that prefix. `:EXTRA_SRC_THIRD` quotes the hook path. SQLite’s `Makefile.msc` still requires a space-free build base.
2. **Stage the sources.** Use `%PROJDIR%` for project inputs and `%TSRC%` for prepared sources. Choose a basename unique across hooks and SQLite’s target tree. The staging helper rejects `main.c` because SQLite already owns that name in `tsrc`. Reserve `misc_ext_init.c` for the dispatcher. Do not rely on the caller’s current working directory.
3. **Choose the registration path.** For plain C, pass `--plain "path"` and any `--header "path"` pairs to the [staging helper](#source-preparation-tools). For an amalgamated `demo.c` that defines `sqlite3_demo_init`, use `call "%TOOLDIR%\stage_sources.bat" "%~nx0" DEMO "%PROJDIR%\demo.c"`. Check the return code immediately. For static sources, run the [initializer patcher](#initializer-names-and-collisions) from `tsrc` as in the [example below](#add-an-independently-compiled-extension). Check `misc_ext_init.c` for the expected `SQLITE_ENABLE_*` guard and initializer call. The driver handles [dispatcher placement](#how-extensions-enter-the-amalgamation) for registered extensions.
4. **Extend the build settings.** The staging helper appends the amalgamated paths and their guard definitions. Append any additional definitions to `OPT_XTRA`. For [static extensions](#static-extension-hooks), set `STATIC_EXTRA=1`, append the objects to `TLIBS`, and append the fragment’s `/f` argument to `STATIC_RULES`. Preserve the caller’s inputs and earlier hooks’ contributions. Leave the updated variables in the caller’s environment when the hook returns.

A hook that returns a nonzero exit code stops the build before NMake compiles SQLite. Propagate errors from the initializer patcher and any adapter. The [Vec1 adapter](#tcl-adapter-and-per-connection-dispatch) rejects an unsupported upstream layout.

After building, test a C API through its intended caller. For SQL features, run a functional query on a fresh connection. The [dispatcher flag](#verify-dispatcher-integration) alone cannot confirm registration.

For an example of adapting this workflow to another extension, see [SQLiteExtensionTemplate](https://github.com/pchemguy/SQLiteExtensionTemplate). [Field Note 11 on adapting loadable extensions for automatic registration](https://github.com/pchemguy/Field-Notes/tree/main/notes/11-sqlite-msvc-build) discusses the underlying SQLite build mechanisms.

### Add an independently compiled extension

Suppose `alpha.c` sits beside the driver, includes `sqlite3.h`, and defines `int sqlite3AlphaInit(sqlite3 *db)`. Add `sqlite_ext_alpha.bat` beside it and `tool\alpha.msc` under the tool directory. No central list or driver change is needed. The [native fixture](tests/test_vec1_slow.py) supplies a complete `alpha.c`.

```bat
@echo off
if "%SQLITE_ENABLE_ALPHA%"=="0" exit /b 0
cd /d "%TSRC%" || exit /b 1
"%TCLSH_CMD%" "%TOOLDIR%\copy_here.tcl" --files-to "%TSRC%" --owner "%~nx0" "%~dp0alpha.c"
if not "%ERRORLEVEL%"=="0" (
    echo %ERROR% Copy alpha failed. "%~nx0" ran "%TCLSH_CMD%" "%TOOLDIR%\copy_here.tcl" with exit code %ERRORLEVEL%. 1>&2
    exit /b %ERRORLEVEL%
)
set "ALPHA_GUARD=ALPHA"
"%TCLSH_CMD%" "%TOOLDIR%\patch_sqlite_misc_autoext.tcl" --expect-guards %ALPHA_GUARD% alpha.c
if not "%ERRORLEVEL%"=="0" (
    echo %ERROR% Register alpha failed. "%~nx0" ran "%TCLSH_CMD%" "%TOOLDIR%\patch_sqlite_misc_autoext.tcl" with exit code %ERRORLEVEL%. 1>&2
    exit /b %ERRORLEVEL%
)
set "OPT_XTRA=%OPT_XTRA% -DSQLITE_ENABLE_%ALPHA_GUARD%"
set "STATIC_EXTRA=1"
set "TLIBS=%TLIBS% alpha.lo"
set STATIC_RULES=%STATIC_RULES% /f "%TOOLDIR%\alpha.msc"
exit /b 0
```

The fragment adds `alpha.lo` as a prerequisite of each SQLite target that consumes it, then defines the compilation recipe. Use unique object names and prefix any private NMake macros with the extension name. Start each recipe with a tab.

```makefile
libsqlite3.lib $(SQLITE3DLL) $(SQLITE3EXE): alpha.lo

alpha.lo: tsrc\alpha.c $(SQLITE3H)
	$(LTCOMPILE) $(CORE_CCONV_OPTS) -DSQLITE_CORE -c tsrc\alpha.c
```

Keep `alpha.c` out of `EXTRA_SRC` to avoid compiling it a second time in `sqlite3.c`. When both `alpha` and Vec1 are enabled, [NMake reads both fragments through repeated `/f` arguments](https://learn.microsoft.com/en-us/cpp/build/reference/running-nmake?view=msvc-170). Each hook appends only its own objects to `TLIBS`.

For `alpha`, look for `#ifdef SQLITE_ENABLE_ALPHA` and the call `sqlite3AlphaInit(db)` in `out\build\tsrc\misc_ext_init.c`. With the fixture source, `SELECT alpha_probe();` returns `42` on a fresh connection.

### Static Vec1 integration

[Vec1](https://sqlite.org/vec1.html) comes from the same SQLite source ZIP as the core. Its scalar and AVX2 implementations share one SQL interface. The [upstream Vec1 makefile](https://github.com/sqlite/sqlite/blob/master/ext/vec1/Makefile.msc) builds a loadable DLL. Here the SQLite binaries contain the implementation, and the existing dispatcher registers it for each connection. The Vec1 stage itself needs no Python, separate download, extension DLL, or application registration call. The default Windows build still has [ICU staging prerequisites](#conda-icu-staging).

During `:EXTRA_SRC_THIRD`, [`sqlite_ext_vec1.bat`](sqlite_ext_vec1.bat) validates the [mode switches](#choose-a-vec1-mode), stages the source, and registers the initializer before passing the selected objects to NMake.

#### Tcl adapter and per-connection dispatch

The hook runs these commands from `%TSRC%` using the driver’s variables and checks the exit code after each command. The first reads the original source on every invocation and checks the upstream initializer and CPU detection code. An unsupported layout stops the hook before it replaces `out\build\tsrc\vec1.c`. The second registers the staged `sqlite3Vec1Init(sqlite3*)` with the shared dispatcher.

```cmd
"%TCLSH_CMD%" "%TOOLDIR%\patch_sqlite_vec1.tcl" "%SQLITEDIR%\ext\vec1\vec1.c" "%TSRC%\vec1.c" --owner "%~nx0"
set "VEC1_GUARD=VEC1"
"%TCLSH_CMD%" "%TOOLDIR%\patch_sqlite_misc_autoext.tcl" --expect-guards %VEC1_GUARD% vec1.c
```

The [adapter](tool/patch_sqlite_vec1.tcl) replaces the final block containing `sqlite3_extension_init` and `sqlite3_vec1_extra_init`. Appending a wrapper alone would retain the loadable entry point and a second registration mechanism. It preserves the upstream AVX2 bridge and the macro that redirects `initExtension` to `initMultiExtension` in the scalar half of the dual build. The following wrapper must appear **after** that redirection.

```c
#if !defined(VEC1SIMD) || VEC1SIMD==SCALAR
int sqlite3Vec1Init(sqlite3 *db){
  return initExtension(db, 0, 0);
}
#endif
```

On each connection, `sqlite3ExtraAutoExtInit` calls `sqlite3Vec1Init` in the baseline object. In a dual build, `initMultiExtension` calls `vec1HasAvx2()` to check the CPU features and Windows support for saving XMM/YMM state. The adapter extends the AVX2 test to require FMA. If all checks pass, `initMultiExtension` calls `sqlite3Vec1InitAVX2` in the optimized object. Otherwise, it calls the local scalar initializer.

Both paths return their SQLite status through the same dispatcher. When InfoSchema is enabled, its `autoexts` view lists `vec1` once regardless of the selected implementation.

#### NMake dependencies and link inputs

After staging and registration succeed, the hook supplies these settings for both [NMake invocations](#exports-and-import-library).

- It appends `-DSQLITE_ENABLE_VEC1` to `OPT_XTRA` and sets `STATIC_EXTRA=1` to request the dispatcher.
- It selects `VEC1_OBJS` once for the chosen mode and appends `%VEC1_OBJS%` to the inherited `TLIBS` for linking.
- It appends `/f "%TOOLDIR%\vec1.msc"` to `STATIC_RULES`.

NMake imports `VEC1_OBJS` from the environment. The [fragment](tool/vec1.msc) uses that list to declare the selected objects as prerequisites of all three targets.

```makefile
libsqlite3.lib $(SQLITE3DLL) $(SQLITE3EXE): $(VEC1_OBJS)
```

The fragment reuses `$(LTCOMPILE)` and `$(CORE_CCONV_OPTS)` for compatible CRT, debug, optimization, and calling-convention settings. Each object depends on `tsrc\vec1.c` and `$(SQLITE3H)`. `SQLITE_CORE` keeps the generic patcher’s standalone alias inactive. `VEC1_STATIC` selects direct SQLite API calls. Both defines are local to these recipes.

| Object | Additional compiler options | Symbol responsibility |
|---|---|---|
| `vec1-dispatch.lo` | `-DVEC1SIMD=SCALAR` | Defines `sqlite3Vec1Init` and references the optimized bridge |
| `vec1-avx2.lo` | `-DVEC1SIMD=AVX2 -arch:AVX2` | Defines `sqlite3Vec1InitAVX2` |
| `vec1-only.lo` | `-DVEC1_TEST_SCALAR` with `VEC1SIMD` undefined | Defines `sqlite3Vec1Init` with no bridge reference |

[Verify the symbols and runtime choice](#verify-vec1) in the finished binaries.

### Harness tests

Run these pytest commands from the [tests directory](tests) in an MSVC developer prompt. Paths under `out` are relative to the build base.

```cmd
pytest
```

By default, pytest includes the four native Vec1 cases. The four native plain C cases run only when `SQLITE_TEST_PLAIN_BUILD=1`. Choose a launcher to select the slow modules explicitly.

| Selection | Command from `tests` | Coverage |
|---|---|---|
| Skip both slow modules | `skip_slow.bat -q -rs` | [`skip_slow.bat`](tests/skip_slow.bat) ignores `test_vec1_slow.py` and `test_plain_slow.py`, including when plain C builds are enabled. It keeps the nine Vec1 smoke checks and the other harness tests. |
| Run both slow modules only | `cmd /d /c slow_only.bat -q -rs` | [`slow_only.bat`](tests/slow_only.bat) sets `SQLITE_TEST_PLAIN_BUILD=1` and runs both modules. The child CMD keeps that setting local. |

Both launchers forward additional arguments to pytest and return its exit status. To skip only the Vec1 builds, run `pytest --ignore=test_vec1_slow.py`.

For both slow modules, use a space-free temporary path and cache `out\cache\sqlite.zip` under the harness root. The stock plain C case also needs `out\cache\zlib.tar.gz`. The plain C tests copy the required archives directly and fail if they are missing. The Vec1 cases skip when the SQLite ZIP or toolchain is unavailable.

The [pytest configuration](tests/pytest.ini) and [conftest.py](tests/conftest.py) live alongside the tests. The suite sets the asynchronous fixture loop scope to `function` and also works without pytest-asyncio.

| What you want to verify | How to check it |
|---|---|
| Harness behavior | The pytest suite exercises download caching with a loopback HTTP server, archive staging with local fixtures, environment checks, and project-hook selection. Run `pytest -q -rs test_msbuild_check.py test_dependency_staging.py -k "discovery or icu or 7z or import_library"` for the inherited `DIRCMD`, extraction and import-library cases. The failure fixtures use MSVC to build a small stand-in executable. Verify your own DLL with a linked client. |
| Source preparation in CMD | `pytest -q -rs test_dependency_staging.py -k "stock_stage or stage_pairs or reports_silent_exit or bad_working_directory"` exercises the stock source list, ordinary and negative exit codes, and directory failures. The short fixtures run with Jim or Tcl. The failure cases simulate ordinary errors, stack overflow and access violation. |
| Stock sources with bootstrap Jim | Run `pytest -q -rs test_dependency_staging.py::test_stock_stage_cached_bootstrap`. This test runs the stock batch stage twice on disposable copies of the 15 actual `ext/misc` modules. It checks the registrations, source integrity and identical staged output with `DIRCMD` cleared and with `/s /l` inherited. It requires `out\build\jimsh0.exe` and either `out\cache\sqlite.zip` or `out\sqlite\ext\misc`. Missing prerequisites produce an explicit skip. No network access or full rebuild is needed. |
| Static hook interface | The portable checks in [test_vec1.py](tests/test_vec1.py) cover both NMake calls, the dispatcher flag, and the Vec1 prerequisites. On Windows, `pytest -q test_vec1.py -k native_vec1_hook` runs the hook in CMD with Jim or Tcl. It checks the x64 default, scalar override, and disabled mode, including preservation of existing `TLIBS` and `STATIC_RULES` entries. These hook checks need neither the SQLite ZIP nor a compiler. |
| Initializer conversion | `pytest -q -rs test_autoext.py` checks that comments and registration calls following `(void)pzErrMsg;` survive on the same line or the next line. It also covers definition matching, wrapper arguments, repeated inputs, spliced comments, reserved macros, corrupt or linked dispatchers, exchanged guards, reserved paths and rejection of invalid or conflicting groups before installation. It uses bootstrap Jim when available or falls back to `tclsh`. |
| Staged header ownership | `pytest -q -rs test_file_utils.py -k "staged_bundle or standalone_bundler or header_tree or pair_"` checks that harness bundling writes only selected C roots, standalone bundling still updates dependencies, and a header and its directory stay together across collisions, failed installs and retries. |
| Tcl staging and recovery | `pytest -q -rs test_file_utils.py test_vec1.py -k "not native"` uses `out\build\jimsh0.exe` when available. Otherwise, it uses `tclsh` on `PATH`. It covers backslash aliases, missing `pid`, occupied siblings, failed writes and renames, short copies, deep include cycles, retained backups, retries after cleanup failures, and standalone copy and replacement tools. The native junction case uses the built Jim and creates temporary directory junctions with `mklink /J`. |
| Export parsing | `pytest -q -rs test_exports.py -k "not native"` exercises synthetic x86/x64 symbol lists and an injected final flush failure using the built `out\build\jimsh0.exe` or `tclsh` on `PATH`. It requires neither MSVC nor a built SQLite DLL. |
| Native plain C builds | In a matching x86 or x64 developer prompt, set `SQLITE_TEST_PLAIN_BUILD=1` and run `python -m pytest -q test_plain_slow.py` to select only this module. [These tests](tests/test_plain_slow.py) build plain-only, guarded, stock and real scalar Vec1 combinations. Each checks the generated sections, CLI, DEF and DLL exports and calls the plain function through the import and static libraries. Each linked client runs SQL on two connections. |
| Native Vec1 command | Run `pytest -q -rs test_vec1_slow.py` in initialized x86 and x64 prompts. |
| Native Vec1 prerequisites | [test_vec1_slow.py](tests/test_vec1_slow.py) checks for `cl`, `nmake` and `dumpbin` on `PATH`. Each configuration uses the cached SQLite ZIP and an isolated copy of the harness in a fresh build base. |
| Native Vec1 coverage | Cases cover dual Vec1 with `alpha`, scalar Vec1 alone, disabled Vec1, and `alpha` with the Vec1 hook and fragment removed. Tests check the selected object files, CLI queries, archive symbols, the generated `sqlite3.def`, and two connections per static or import-library client. Both `alpha` cases also check that the archive retains an object inherited through `TLIBS`. Each case also checks the [packaged DLL](#verify-vec1) with `dumpbin /exports`. The test matches the exported names for `sqlite3_open`, Vec1 and `alpha` and rejects an exported AVX2 bridge. |
| Native export smoke test | `pytest -q -rs test_exports.py -k native` compiles a small C fixture, runs the actual batch export stage, checks stale-file and failure handling, builds a fixture DLL and import library, inspects that DLL with `dumpbin /exports`, and runs a client. Run separately in initialized x86 and x64 MSVC prompts. The fixture is not a full SQLite build. The test skips when the required tools are unavailable. |
| Per-connection SQL registration | Run the [post-build checks](#post-build-registration-checks) in the packaged shell or through the target Python interpreter. Use the target library for `ext/misc` absence checks. |
| DLL interface for a target architecture | Compile a client that calls `sqlite3_open()` with `out\include\sqlite3.h`, link against `out\lib\import\sqlite3.lib`, and run it with the matching `out\bin\sqlite3.dll` and runtime dependencies. |
