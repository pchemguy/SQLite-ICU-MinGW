---
urls:
  - https://chatgpt.com/c/6a9e37b0-95bc-83eb-9a9d-5cc7db64b388
  - https://chatgpt.com/c/6a786079-f408-83eb-87b1-e0d35b2804a5
---

# Building SQLite with MSVC on Windows

## Overview

[sqlite_msbuild.bat](sqlite_msbuild.bat) builds a customized SQLite distribution for x86 or x64 Windows using MSVC and SQLite’s `Makefile.msc`. Smaller [presets](#presets) use the same harness. The default build:

- Builds or reuses ZLIB and stages ICU from the active Conda environment.
- Compiles the selected stock SQLite `ext/misc` modules and project extensions into the amalgamation (`sqlite3.c`). The shipped hooks integrate [ICUex](https://github.com/pchemguy/SQLiteICUex), [InfoSchema](https://github.com/pchemguy/SQLiteInfoSchema), [PBLOB](https://github.com/pchemguy/SQLitePackedBlob), and [RegexpMatches](https://github.com/pchemguy/SQLiteRegexpMatches).
- Links [Vec1](#static-vec1-integration) as separate objects with runtime scalar/AVX2 selection.
- Registers the extensions’ SQL functions, collations, and virtual tables through a generated dispatcher when each connection opens. Applications do not need to load separate extension DLLs.
- Packages the shell, runtime DLLs, SQLite headers, static library, and import library for `sqlite3.dll` under `out\`.

**One base directory is for one build.** Use a separate copy of the harness and tools for each architecture, configuration or dependency installation. The script anchors its output paths to its own directory, not the caller’s working directory.

## Run a build

**Use a build base whose full path contains no spaces, even for the bare preset.** SQLite’s NMake file (`Makefile.msc`) does not handle paths with spaces reliably: its [`.target_source` rule](https://github.com/sqlite/sqlite/blob/915d9c4acea4a9036d1df7dcf9e8bd747ba726c4/Makefile.msc#L1957-L1965) uses `$(TOP)` without quotes. Quoting paths in the batch harness does not change those recipes. Also avoid `!` in paths that pass through CMD’s delayed expansion.

1. Use Windows CMD with the MSVC C/C++ tools and Windows SDK installed (available with [Visual Studio or Build Tools](https://visualstudio.microsoft.com/downloads/)). An x64 toolchain can be discovered automatically; for x86, start from an initialized x86 Native Tools Command Prompt.
2. For the default build, activate a Conda environment containing ICU for that same architecture. For a build without ICU or Conda, use the [bare preset](#presets). For a custom selection, turn off both ICU and ICUex, or turn off ICU and all project hooks.
3. From the build base, run:

   ```cmd
   sqlite_msbuild.bat
   ```

After a default build, check `out\bin` for `sqlite3.exe`, `sqlite3.dll` and the versioned ICU DLLs. SQLite links ZLIB **statically** by default: `zlib1.dll` may also be collected, but SQLite does not need it at runtime. Run `out\bin\sqlite3.exe :memory: "SELECT sqlite_version();"` to exercise the shell. A shell query does not test the packaged DLL/import-library pair; see [Packaged artifacts](#packaged-artifacts).

### Switches

Use `0` or `1`. Defaults apply when the variables are unset.

| Variable       | Default | Effect                                                                                                                                                                      |
| -------------- | ------: | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `USE_ICU`      |     `1` | Stage Conda ICU, set the ICU include/library paths, add `SQLITE_ENABLE_ICU_COLLATIONS` and collect ICU runtime DLLs.                                                        |
| `USE_ZLIB`     |     `1` | Obtain and build ZLIB, or reuse it from this build. SQLite links ZLIB statically by default; collect `zlib1.dll` only if present. |
| `SQLITE_EXTRA` |     `1` | Integrate the stock `ext\misc` modules. Any value other than `0` forces `USE_ZLIB=1`; only `1` runs the extension stage.                                                    |
| `USE_EXTRAS`   |     `1` | Run the [project extension hooks](#project-extension-hooks) beside the driver. Setting it to `0` skips the hooks and their downloads without changing `SQLITE_EXTRA` or `USE_ZLIB`. |
| `SQLITE_ENABLE_VEC1` | `1` | Include [static Vec1](#static-vec1-integration) when project hooks run. |
| `VEC1_AVX2` | `1` on x86/x64 | Build the dual implementation. Use `0` for scalar only. |
| `SQLITE_ENABLE_ENVIRON` | Unset | The [InfoSchema hook](sqlite_ext_infoschema.bat) adds `-DSQLITE_ENABLE_ENVIRON` only for the exact value `1` and only when InfoSchema is selected. |

Stock and project extensions have separate switches but use the same [dispatcher](#how-extensions-enter-the-amalgamation). Each shipped project hook defaults on when `USE_EXTRAS=1`. For a custom build, explicitly disable any hook whose prerequisite you turn off; see the [switch and dependency table](#project-extension-hooks).

### Presets

Run one launcher from its own build base:

| Launcher                                                                       | Conda ICU | ZLIB | Stock `ext/misc` | Project extensions |
| ------------------------------------------------------------------------------ | --------- | ---- | ---------------- | ------------------ |
| [sqlite_msbuild_bare.bat](sqlite_msbuild_bare.bat)                             | No        | No   | No               | None               |
| [sqlite_msbuild_bare_icu.bat](sqlite_msbuild_bare_icu.bat)                     | Yes       | No   | No               | None               |
| [sqlite_msbuild_bare_icu_ext.bat](sqlite_msbuild_bare_icu_ext.bat)             | Yes       | Yes  | Yes              | None               |
| [sqlite_msbuild_bare_icu_ext_extra.bat](sqlite_msbuild_bare_icu_ext_extra.bat) | Yes       | Yes  | Yes              | All bundled hooks  |

Each launcher sets the group switches shown above. The full preset also sets every bundled project extension switch to `1`, overriding any inherited `0`. Use `sqlite_msbuild.bat` directly for a custom combination or an NMake target; the launchers do not forward arguments.

> [!WARNING]
> The full launcher also sets `SQLITE_ENABLE_ENVIRON=1`, overriding an inherited `0`. This exposes process variables, which may contain credentials, to stored SQL even with `trusted_schema=OFF`. It also enables SQLite binary path reporting. To omit both, set `SQLITE_ENABLE_ENVIRON=0` and call `sqlite_msbuild.bat` directly.

The launchers set these variables in the calling CMD session. After running the bare launcher, for example, changing to a different build base does not turn the four group switches back on. Run a launcher in a child process (e.g. `cmd /c sqlite_msbuild_bare.bat`) to keep the current prompt unchanged, or explicitly set the switches before the next build.

For example, to build project extensions without the stock modules, start in a fresh base, leave `USE_EXTRAS=1`, and disable both the stock set and the hook that requires its regex engine:

```cmd
set "SQLITE_EXTRA=0"
set "SQLITE_ENABLE_REGEXPMATCHES=0"
sqlite_msbuild.bat
```

To select just one project extension, set the other hook switches to `0` and keep the selected hook’s prerequisites enabled. To skip all project hooks and their downloads, set `USE_EXTRAS=0`.

### NMake targets and diagnostics

Invocation: `sqlite_msbuild.bat [NMAKE_TARGET_OR_OPTION ...]`. Ordinary arguments go to the **final** NMake invocation. Naming a target does not bypass environment checks, source preparation, initial `sqlite3.def` generation, or the later import-library and collection steps.

| Invocation | What happens |
|---|---|
| `sqlite_msbuild.bat sqlite3.dll` | Requests the DLL target from `Makefile.msc`. |
| `sqlite_msbuild.bat clean` | Forwards `clean` to NMake; it does not reset `out\`. Later steps can fail if the clean target removes their inputs. |
| `sqlite_msbuild.bat env` | Runs a diagnostic after preflight and option setup, before downloads or extraction. `tcl-env` and `tcl-test` follow the same path. |

A diagnostic is recognized only as the **first** argument and requires an existing `out\sqlite\Makefile.msc`. Once dispatched, it stops the normal build and returns `100` regardless of NMake's status. A preflight failure is a different exit path.

## Harness

[`sqlite_msbuild.bat`](sqlite_msbuild.bat) controls the build; NMake runs SQLite’s `Makefile.msc` to generate and compile the sources. The [preset launchers](#presets) set switches and call that same driver. Use the driver directly for a custom configuration or NMake target.

### Core driver and build dispatcher

The entry point forwards its arguments with `call :MAIN %*` and returns that subroutine’s exit status. `:MAIN` is the build dispatcher: it calls labeled procedures in the same file (for example, `call :CORE_ENV`), selects optional stages by their switches, and stops when a checked stage fails. The core stages share paths and build settings in the driver’s local CMD environment:

| Responsibility | What the driver does |
|---|---|
| Configuration and preflight | `:CORE_ENV` sets defaults, locates the Tcl tool directory and creates the output directories. After the MSVC environment check, `:BUILD_OPTIONS` initializes the Makefile settings, source list (`EXTRA_SRC`), compiler definitions (`OPT_XTRA`), object list (`STATIC_EXTRA`) and compilation fragments (`STATIC_RULES`). `:MAKE_DEBUG` handles diagnostic targets before any downloads. |
| Input preparation | The SQLite and ZLIB stages specify what to download and where to extract it. `:ZLIB_BUILD` uses the `zlib` target in SQLite’s `Makefile.msc`; `:ICU_CONDA` stages ICU from the active Conda environment. |
| Extension integration | `:SQLITE_BUILD_INIT` runs `.target_source` to prepare `out\build\tsrc`. The driver then runs `:EXTRA_SRC_STOCK` for stock modules and `:EXTRA_SRC_THIRD` for project hooks, in that order when both are enabled. |
| Build and packaging | `:SQLITE_BUILD` passes `EXTRA_SRC` to NMake with `OPT_XTRA` in the environment, derives the DLL exports from the static library and regenerates the import library. `:COLLECT_BINARIES` copies the available [artifacts](#packaged-artifacts) on a best-effort basis. |

### Shared batch helpers

- [`msbuild.bat`](msbuild.bat) runs once, before the driver selects architecture-specific settings. It [verifies the MSVC environment](#msvc-activation-and-environment-verification), attempting x64 activation first if none is active; it does not compile SQLite.
- [`download_file.bat`](download_file.bat) takes the URL and cache filename chosen by a driver stage or hook. It reuses the cached file or downloads and validates the response before renaming the file into place; see the [download walkthrough](#download_filebat-walkthrough).
- [`extract_archive.bat`](extract_archive.bat) is the default Windows tar helper. Its caller supplies the cached archive, destination and expected on-disk member. It reuses or extracts the tree and renames a versioned top-level directory when needed. See the [extraction walkthrough](#extract_archivebat-walkthrough).
- [`extract_archive_7z.bat`](extract_archive_7z.bat) provides the same four-argument interface using [7-Zip](#switching-to-7-zip).

### Stock modules and project hooks

The stock source list lives in the driver: `SQLITE_EXTRA=1` selects modules from SQLite’s `ext/misc`. Project extensions are separate: with `USE_EXTRAS=1`, `:EXTRA_SRC_THIRD` discovers `sqlite_ext_*` beside the driver and calls each hook without arguments. Each hook checks its own switch. Enabled hooks stage their inputs and extend `OPT_XTRA` in the caller’s environment. Amalgamated sources enter `EXTRA_SRC`. [Static extension hooks](#static-extension-hooks) register object files and compilation rules. To integrate another extension, [add a hook](#adding-a-hook); the dispatch loop stays unchanged.

| Bundled hook | Inputs it stages | What it adds to SQLite |
|---|---|---|
| [`sqlite_ext_icuex.bat`](sqlite_ext_icuex.bat) | `icuex.c` | [ICUex](https://github.com/pchemguy/SQLiteICUex): Unicode string functions and collations. |
| [`sqlite_ext_infoschema.bat`](sqlite_ext_infoschema.bat) | `infoschema.c` | [InfoSchema](https://github.com/pchemguy/SQLiteInfoSchema): read-only views of connection metadata and objects in `main`. |
| [`sqlite_ext_pblob.bat`](sqlite_ext_pblob.bat) | `pblob.c` and FP16 headers | [PBLOB](https://github.com/pchemguy/SQLitePackedBlob): functions that pack and unpack numeric arrays. |
| [`sqlite_ext_regexpmatches.bat`](sqlite_ext_regexpmatches.bat) | `regexpmatches.c` | [RegexpMatches](https://github.com/pchemguy/SQLiteRegexpMatches): functions that return successive regular-expression matches. |
| [`sqlite_ext_vec1.bat`](sqlite_ext_vec1.bat) | SQLite's `ext/vec1/vec1.c` | [Vec1](#static-vec1-integration) vector search and distance functions. |

### Source-preparation tools

The stock stage and ordinary project hooks use SQLite's `tool\cp.tcl` to copy sources into `tsrc`. SQLite's `jimsh0.exe` runs the following [harness Tcl tools](tool/) as needed.

- [`patch_sqlite_vec1.tcl`](tool/patch_sqlite_vec1.tcl) stages a fresh copy from SQLite's source tree for [static dispatch](#tcl-adapter-and-per-connection-dispatch) before generic registration.
- [`patch_sqlite_misc_autoext.tcl`](tool/patch_sqlite_misc_autoext.tcl) adapts or recognizes extension initializers and updates `misc_ext_init.c`. Its generated C dispatcher, `sqlite3ExtraAutoExtInit`, initializes extensions when SQLite opens a connection. The batch dispatcher `:MAIN` runs only at build time.
- [`bundle_extra_src.tcl`](tool/bundle_extra_src.tcl) expands local C and header includes in the staged sources before SQLite’s [amalgamation step](#how-extensions-enter-the-amalgamation).

All three scripts source [`file_utils.tcl`](tool/file_utils.tcl) from their own directory. **Keep the helper beside the scripts** when copying tools into a custom `TOOLDIR`. The scripts convert backslashes in `[info script]` before asking Jim for the directory. They can run from `tsrc` or another working directory without changing Tcl's search path.

#### File staging and recovery

1. If the Vec1 output exists, the adapter compares both complete normalized paths, folding Windows case and slash differences. It rejects an alias of the upstream file before opening an output. A clean build can create a new destination without asking Jim to normalize a missing file.
2. `with_staged_file` reserves a numbered sibling such as `vec1.c.0.tmp` with exclusive creation. It skips occupied names and needs no `pid` command. The writer must finish, flush and close the channel before installation. A failed write leaves the previous file in place.
3. A fresh file needs one rename. For an existing file, Windows Jim removes the target of a forced rename before attempting the move. The helper therefore reserves a backup such as `vec1.c.0.tmp.orig`, moves the original there and installs the staged file without forcing the rename. Success removes the backup. Failure restores it. If restoration also fails, the error names the retained backup. Recover that file before retrying.

Recovery applies to each file individually. An interrupted process or concurrent writers can still require manual recovery. Outside the build, [`replace.tcl`](tool/replace.tcl) uses the same writer. [`copy_here.tcl`](tool/copy_here.tcl) stages a complete file or directory before moving an existing destination aside and uses the same rollback procedure. [`generate_exports.tcl`](tool/generate_exports.tcl) reads and writes streams and has no file replacement step.

The optional [Conda environment scripts](pyenv/), [harness tests](#harness-tests) and [Python DLL-path diagnostic](tool/sqlite3_dll_path.py) run separately from the build.

## MSVC activation and environment verification

[msbuild.bat](msbuild.bat) runs **once** near the start of the SQLite harness, before architecture-specific dependency paths are selected. Despite its name, it does not build SQLite with MSBuild and does not install Visual Studio or Build Tools. Its job is to establish or validate the MSVC command-line environment required by the NMake build.

If `VSINSTALLDIR` is already defined, the helper skips activation and verifies the active x86 or x64 environment. Otherwise it looks for `vcvars64.bat` in this order:

1. The explicit `VCVARS` setting or, if unset, `vcvars64.bat` on `PATH`.
2. The `Microsoft Visual Studio` directories under `%ProgramFiles%` and `%ProgramFiles(x86)%`, then `\dev\Microsoft Visual Studio` on the batch file’s drive.
3. Local or sibling Build Tools directories, then the directories named by `MSBUILDTOOLS`, `BUILDTOOLS` and `MSBUILD`.

Automatic activation selects **x64**. For x86, start from an already initialized x86 Native Tools Command Prompt.

The same checks run after activation or reuse, including on a fully cached build. The required executables (`cl.exe`, `nmake.exe`, `link.exe`, `lib.exe`, `dumpbin.exe`, and `curl.exe`) must resolve on `PATH`.

| Check | Requirement and purpose |
|---|---|
| MSVC environment | `VisualStudioVersion` must be set and `VCINSTALLDIR` must name an existing location. `VSCMD_ARG_TGT_ARCH` must be `x86` or `x64` (case-insensitive). The host architecture is not used to select the target. |
| `cl.exe` and `nmake.exe` | `cl.exe` compiles the generated C source. `nmake.exe` drives SQLite's `Makefile.msc`; `msbuild.exe` is not used. |
| `lib.exe` | Generates the DLL import library from the export definition file. |
| `dumpbin.exe` | Reads ICU DLL machine types during verification and lists static-library symbols during export generation. |
| `curl.exe` | Downloads sources on a cache miss. |
| `link.exe` | Links the DLL and shell. The resolved executable must identify as the Microsoft Incremental Linker. The helper compares its location with the active `cl.exe` toolset and detects common MSYS/Git/Conda linker collisions. |
| Linker collision recovery | For the supported local Conda/MSYS layout, the helper may rename the conflicting `Library\usr\bin\link.exe` to `link_.exe`, resolve `link.exe` again, and require the recovered linker to be the Microsoft linker from the compiler directory. Unsupported collisions fail with guidance for manual resolution. |
| Windows tar | Extraction uses `%windir%\System32\tar.exe`. That file must exist; another `tar.exe` on `PATH` does not satisfy the check. |
| External Tcl | `tclsh.exe` on `PATH` is reported if present. Its absence is a **warning**, not an error. The harness sets `TCLSH_CMD` to `out\build\jimsh0.exe` to run its Tcl source-preparation tools; it does not search `TCL_HOME` or modify `PATH` to locate Tcl. |
| Conda ICU (`USE_ICU=1`) | `CONDA_PREFIX` must be set and `Library\bin` must contain a versioned `icuuc<digits>.dll`. `dumpbin /headers` checks each matching DLL's PE machine: `14C` for x86, `8664` for x64. A missing, unreadable or mismatched DLL fails verification; a match is printed with its path, machine and target. This check also runs when the staged ICU tree already exists. |

The optional [pyenv bootstrap](pyenv/Anaconda.bat) downloads the `win-64` Micromamba executable; [conda_far.bat](pyenv/conda_far.bat) is the environment launcher. That launcher calls its sibling `pyenv\msbuild.bat` before Conda activation so the MSVC toolchain and resolved linker are verified first; on success it sets `DISTUTILS_USE_SDK=1` for setuptools. The SQLite harness itself does not install Conda, ICU, Visual Studio or Build Tools.

An x86 ICU build needs **both** an already activated x86 MSVC environment and a separately prepared x86 Conda environment with ICU. An x86 compiler paired with x64 ICU is not sufficient. The same target determines the staged [ICU library and binary directories](#conda-icu-staging) (`lib`/`bin` for x86, `lib64`/`bin64` for x64) and the `/machine:` argument used to generate [SQLite's import library](#exports-and-import-library). To suppress console colors, set `NO_COLOR=1` or `NOCOLOR=1`.

## Build sequence and paths

### Directory layout

The main script's directory is `PROJDIR`. It searches `tool\`, `tools\` and `extra\` in order for `patch_sqlite_misc_autoext.tcl`; the first matching directory becomes `TOOLDIR`. Paths below are relative to `PROJDIR`.

| Location | What belongs there |
|---|---|
| `tool\` (in the shipped layout) | Harness tools, including the extension patcher and include bundler. This is distinct from SQLite's own `out\sqlite\tool\`. |
| `out\cache\` | Downloaded SQLite and ZLIB archives, the enabled extension C sources, and the FP16 archive if PBLOB is enabled. |
| `out\sqlite\` | Extracted SQLite source tree, including `Makefile.msc`, `ext\misc\` and SQLite's own build tools. |
| `out\sqlite\compat\` | Dependencies prepared for this build: `zlib\`, `icu\`, and `FP16-master\` when enabled. |
| `out\build\` | NMake working directory: generated sources, `jimsh0.exe`, intermediate libraries and build products before packaging. |
| `out\build\tsrc\` | Generated target-source workspace. The harness patches and bundles copies here, not the maintained source files. |
| `out\bin\` | Packaged shell and runtime DLLs. |
| `out\include\`, `out\lib\import\`, `out\lib\static\` | Packaged headers, DLL link artifacts, and static library, respectively. See [Packaged artifacts](#packaged-artifacts) for filenames. |

### Build workflow

| Order | Stage | Main location or result |
|---:|---|---|
| 1 | Create output directories, run preflight, set dependency and SQLite options; dispatch a diagnostic if requested | `out\`, `out\build`, `out\build\tsrc` |
| 2 | Obtain and extract the SQLite snapshot | `out\cache\sqlite.zip` → `out\sqlite` |
| 3 | If ZLIB is enabled, obtain, stage and build it | `out\cache\zlib.tar.gz` → `out\sqlite\compat\zlib` |
| 4 | If ICU is enabled, stage or validate the Conda files | `%CONDA_PREFIX%\Library` → `out\sqlite\compat\icu` |
| 5 | Run `.target_source`, then prepare stock extensions (`SQLITE_EXTRA=1`), then call project hooks (`USE_EXTRAS=1`) | `out\build\tsrc` |
| 6 | Generate exports, run the requested SQLite build, regenerate the import library, then collect available artifacts | `out\build` → `out\bin`, `out\include`, `out\lib` |

### Downloads and cache

| Component | On a cache miss | Cache target |
|---|---|---|
| SQLite | Fetch `https://sqlite.org/src/zip/sqlite.zip` (a source snapshot, not a pinned release). | `out\cache\sqlite.zip` |
| ZLIB | Fetch the current source archive from `https://zlib.net/current/zlib.tar.gz`. | `out\cache\zlib.tar.gz` |
| Project extension sources | The four external hooks fetch their sources from the respective `main` branches. Vec1 comes with SQLite. | `out\cache\<repository>\src\<name>.c` |
| FP16 (PBLOB only) | Fetch the [FP16](https://github.com/Maratyszcza/FP16) `master` archive. | `out\cache\fp16_master.zip` |

#### `download_file.bat` walkthrough

The driver and project hooks call [`download_file.bat`](download_file.bat) with three required arguments: `"NAME" "TARGET" "URL"`. `NAME` labels console messages. The helper resolves `TARGET` to a full path; its parent directory must already exist.

1. **Check the cache.** If `TARGET` is a file, reuse it as-is without contacting the server. A directory at `TARGET` is an error. A leftover `<target>.part` is not a cache hit.
2. **Fetch on a miss.** Remove the old `<target>.log` if present, then issue a GET with `curl.exe` (no separate HEAD request). Curl follows redirects and retries transient failures up to three times. It writes the body to `<target>.part` and the response headers to `<target>.log`.
3. **Check the final response.** After curl succeeds, `:PARSE_HEADERS` reads the log. Each HTTP status line resets the saved content type, so an earlier redirect cannot supply it. The final response must have status `200` and a nonempty `Content-Type` other than `text/html` (case-insensitive, ignoring parameters). The helper does not inspect the payload or any archive members.
4. **Publish or fail.** Only after validation does the helper rename `<target>.part` to `TARGET`. A failed transfer or rejected response leaves the cache target unpublished. On exit, the helper attempts to remove any leftover partial file. It returns `0` for a cache hit or completed download, and `1` on error, including a failed rename or cleanup.

There is no automatic refresh, checksum verification, ETag check or version comparison. To fetch a file again, move its cache entry aside. See [Reproducing a build](#reproducing-a-build) for what to retain.

#### Network access

A cold build uses `sqlite.org` for SQLite, `zlib.net` for ZLIB if selected, `raw.githubusercontent.com` for the selected project sources, and GitHub and its archive redirect host for FP16 when needed. ICU is staged from the active Conda prefix. Fully cached source downloads need no network requests; the same local tool and ICU preflight checks still run.

#### Download validation and logs

To diagnose a rejected response, inspect the header log beside the target (for example, `out\cache\sqlite.zip.log` or `out\cache\zlib.tar.gz.log`). It contains the redirect chain and final response headers. Curl progress and errors go to the console, along with the helper’s validation result.

The harness removes old `out\stdout.log` and `out\stderr.log` during setup; neither is a general build transcript.

### `extract_archive.bat` walkthrough

[`extract_archive.bat`](extract_archive.bat) takes `"NAME" "FLAG" "SRC" "DST"`. `NAME` labels console messages. `FLAG` is the expected on-disk path under `DST` of a file or directory from the archive, not the interruption marker. When a distribution ships inside a version-suffixed top-level directory, the caller supplies the unversioned directory name in `FLAG` without having to know the release version.

1. **Check for reuse.** The archive file (`SRC`) and destination directory (`DST`) must exist, even on a rerun. If `FLAG` exists and `DST\<archive-name>.part` does not, return success without invoking tar. If the marker exists, retry even if `FLAG` is already present.
2. **Find the container name.** Take the path of `FLAG` relative to `DST`, append `*` to its first component only, and pass that glob to Windows `tar -tf`. The helper creates or reuses the interruption marker to hold the listing. The matched path reveals the actual top-level directory name, including any version suffix. No match is an error. Use an archive with one matching root: the glob neither validates a version nor rejects ambiguous matches.
3. **Extract, then strip the suffix.** Extract the whole archive into `DST` and check that the listed member exists on disk. If the container name differs from the one in `FLAG`, rename the extracted directory to the expected name. If the names already match, no rename is needed. Keep the destination clear of conflicting entries.
4. **Finish or retry.** Verify that `FLAG` exists at its final path, then remove the marker. A failed probe or extraction returns a nonzero status and leaves the marker for the next run; files already extracted are not rolled back. Unlike the downloader’s `.part` file, the extraction marker does not hold archive data.

**ZLIB example.** Here `DST` is `out\sqlite\compat`, and the tar command is shown from the build base.

| Step | Path or operation |
|---|---|
| On-disk flag supplied by the caller | `out\sqlite\compat\zlib\win32\Makefile.msc` |
| List the archive using the derived glob | `"%windir%\System32\tar.exe" -tf "out\cache\zlib.tar.gz" "zlib*/win32/Makefile.msc"` |
| Example member reported by tar | `zlib-1.3.1/win32/Makefile.msc` |
| Rename after extraction | Rename `zlib-1.3.1` to `zlib` under `DST`. The makefile is now at the supplied flag path. |

#### Switching to 7-Zip

[`sqlite_msbuild.bat`](sqlite_msbuild.bat) calls `extract_archive.bat` by default. To use 7-Zip, put `7z.exe` on `PATH` and replace `extract_archive.bat` with `extract_archive_7z.bat` in `:SQLITE_EXTRACT` and `:ZLIB_EXTRACT`. Both helpers take `"NAME" "FLAG" "SRC" "DST"` in that order. The [PBLOB hook](sqlite_ext_pblob.bat) extracts FP16 separately. To switch it as well, make the same replacement in `:FP16_EXTRACT`.

With `USE_ICU=1`, the build already requires an active Conda environment containing ICU. If `7z.exe` is unavailable system-wide, the simplest option on x64 is to install the [`7zip` package](https://anaconda.org/conda-forge/7zip) in that environment.

7-Zip supports a broader range of compression algorithms than Windows tar. It handles ZIP files directly, but compressed tar archives (`.tar.*`) require two steps. For `out\cache\zlib.tar.gz`, [`extract_archive_7z.bat`](extract_archive_7z.bat) first decompresses the gzip layer, leaving the `.tar` file beside the download. It then probes the `.tar` with `7z l -ba` and extracts it into `DST` with `7z x`.

### SQLite extraction

For `out\cache\sqlite.zip`, the [extractor](#extract_archivebat-walkthrough) uses `out\sqlite\Makefile.msc` as the flag and `out\sqlite.zip.part` as the interruption marker.

### ZLIB staging and build

When ZLIB is enabled:

1. **Extract if needed.** The driver passes `out\sqlite\compat` to the [extractor](#extract_archivebat-walkthrough) as the destination and `zlib\win32\Makefile.msc` beneath it as the flag.
2. **Normalize the top-level name.** The extractor probes for `zlib*/win32/Makefile.msc`; for an archive rooted at `zlib-<version>` it renames the extracted root to `zlib`.
3. **Build ZLIB.** If `compat\zlib\zlib1.dll` is absent, the driver runs SQLite's `zlib` target with `ZLIBLIB=all` to build the static library and DLL. An existing DLL skips this explicit invocation only.
4. **Link and collect.** The default SQLite build links `zlib.lib` statically. Building the shell can invoke the upstream [ZLIB recipe](https://github.com/sqlite/sqlite/blob/915d9c4acea4a9036d1df7dcf9e8bd747ba726c4/Makefile.msc#L2383-L2384) again; it cleans the ZLIB outputs before rebuilding the selected library. The collector copies `zlib1.dll` if it remains. Its absence is not evidence that SQLite lacks ZLIB support.

### Conda ICU staging

Conda supplies the ICU headers, import libraries, and runtime DLLs, including the data DLL needed for locale-sensitive operations. Staging one installation prevents a build from mixing files from different prefixes. The checks below establish file presence, nonzero size and matching runtime names; they do **not** exercise a data-dependent ICU operation.

On first use, `:ICU_CONDA` stages one installation:

1. Check for `%CONDA_PREFIX%\python.exe` and `%CONDA_PREFIX%\Library\bin\icuinfo.exe`. Neither executable is run.
2. Copy the headers, import libraries, DLLs and `icuinfo.exe` into a fresh `out\sqlite\compat\icu.stage`.
3. Remove unversioned `icu??.dll` and `icutest*.dll` from the staging directory, then validate the remaining set.
4. After validation succeeds, write `.icu-staged` and rename `icu.stage` to `icu`.

Compilation, linking and packaging use the following paths:

| Source under `%CONDA_PREFIX%\Library` | Destination under `out\sqlite\compat\icu` for x86 | Destination for x64 |
| ------------------------------------- | ------------------------------------------------- | ------------------- |
| `include\unicode\` (header tree)      | `include\unicode\`                                | `include\unicode\`  |
| `lib\icu??.lib`                       | `lib\`                                            | `lib64\`            |
| `bin\icu*.dll` and `bin\icuinfo.exe`  | `bin\`                                            | `bin64\`            |

A valid set contains exactly one versioned common DLL (`icuuc<digits>.dll`) and these nonempty files:

- Headers: `unicode\utypes.h`, `unicode\ucol.h`, `unicode\uregex.h` and `unicode\ustring.h`.
- Import libraries: `icudt.lib`, `icuuc.lib` and `icuin.lib`.
- Runtime: `icuinfo.exe`, the common DLL, and `icuin<digits>.dll` and `icudt<digits>.dll` with the **same suffix** as the common DLL.

On later runs, the harness requires `.icu-staged` and revalidates the files already staged. It does not fill missing components from the active prefix or refresh them when Conda changes. Only runtime DLLs are collected into `out\bin`; the staged ICU headers, import libraries and `icuinfo.exe` stay in the compatibility tree.

#### Verify upstream ICU

Run these statements on the **same connection** in any ICU-enabled build, including the bare ICU preset with no project extensions. The first query exercises SQLite's upstream ICU casing; the last compares the same two characters using two locales' collation data. Neither check uses ICUex or the extension dispatcher.

```sql
SELECT hex(lower('I', 'tr_TR')) AS turkish_lower_i;  -- C4B1
SELECT icu_load_collation('sv_SE', 'probe_sv');
SELECT icu_load_collation('de_DE', 'probe_de');
SELECT (char(228) COLLATE probe_sv > 'z') AS swedish_after_z,
       (char(228) COLLATE probe_de < 'z') AS german_before_z;
```

The last query should return `1 | 1`: Swedish sorts `ä` after `z`; German sorts it before `z`. This checks those locale data, not the completeness of the entire ICU installation.

### FP16 headers for PBLOB

The [PBLOB hook](sqlite_ext_pblob.bat) uses `out\cache\fp16_master.zip`. Its extraction flag is `out\sqlite\compat\FP16-master\`; the same [interruption-marker rule](#extract_archivebat-walkthrough) applies. It copies `FP16-master\include\` into `out\build\tsrc\` even when extraction is skipped. Disabling the hook skips both the ZIP and the header copy.

## SQLite build settings and stock extensions

### Makefile settings

`:BUILD_OPTIONS` sets the following `Makefile.msc` variables:

| Setting | Role |
|---|---|
| `SESSION=1` | Enable the SQLite session extension. |
| `RBU=1` | Enable resumable bulk updates. |
| `API_ARMOR=1` | Enable additional SQLite API misuse checks. |
| `SYMBOLS=0` | Do not request debug symbols through this setting. This is separate from generating DLL exports. |

The script does not set `NO_TCL` or `WITHOUT_JIMSH`. It initializes `EXTRA_SRC` to an empty list of source paths. Stock preparation and project hooks extend that list; it is separate from the compiler definitions below.

### SQLite compile-time options

The harness also clears inherited `OPT_XTRA` and builds its own compiler options. The base definitions, in script order, are:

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

With `SQLITE_TRUSTED_SCHEMA=1`, `PRAGMA trusted_schema` returns `1` on a fresh library connection. The SQLite CLI sets its own connection to `OFF` during normal startup.

`USE_ICU=1` also adds `SQLITE_ENABLE_ICU_COLLATIONS`. Each enabled extension stage appends its own definitions.

### Target-source initialization

Before staging any extension, `:SQLITE_BUILD_INIT` changes to `out\build` and runs:

```cmd
nmake /nologo "TOP=%SQLITEDIR%" /f "%SQLITE_MAKEFILE%" .target_source
```

Directory setup creates `out\build\tsrc`, but an empty directory is not a prepared source tree. When SQLite's [`.target_source` rule](https://github.com/sqlite/sqlite/blob/915d9c4acea4a9036d1df7dcf9e8bd747ba726c4/Makefile.msc#L1957-L1969) runs, it recreates and populates `tsrc` with the sources and generated files needed for the target. The extension steps work on those copies, after generation and before compilation. Do not maintain edits in `tsrc`.

### Stock SQLite extensions

With `SQLITE_EXTRA=1`, `:EXTRA_SRC_STOCK` selects the following modules from SQLite’s `ext\misc` and enables the corresponding compiler definitions:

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

### How extensions enter the amalgamation

There are two distinct jobs: put the extension's C code in `sqlite3.c`, and arrange for SQLite to call its initializer on each new connection. An entry in `EXTRA_SRC` does the first, not the second.

1. **Copy the inputs into `tsrc`.** The stock stage runs SQLite's `tool\cp.tcl` with `out\build\jimsh0.exe` to copy the selected `ext\misc` sources. Enabled project hooks later stage their own sources there. [Vec1](#static-vec1-integration) shares the registration step and has separate compilation rules.
2. **Adapt the initializers and update the dispatcher.** [patch_sqlite_misc_autoext.tcl](tool/patch_sqlite_misc_autoext.tcl) adapts loadable-extension entry points for a core build, or recognizes an existing `sqlite3<Name>Init(sqlite3*)` initializer. It writes `misc_ext_init.c`, preserving earlier registrations when a later hook runs. The generated `sqlite3ExtraAutoExtInit` calls only initializers whose `SQLITE_ENABLE_*` definitions are enabled and stops on the first error.
3. **Bundle local includes.** [bundle_extra_src.tcl](tool/bundle_extra_src.tcl) expands literal includes that resolve to local files in `tsrc`. Bare `sqlite3.h` and `sqlite3ext.h` are not embedded again; ordinary nonlocal includes are left to the compiler. This lets the prepared C files carry their local dependencies into the amalgamation.
4. **Assemble `EXTRA_SRC`.** The stock stage appends its modules and `misc_ext_init.c` and sets `SQLITE_EXTRA_AUTOEXT=sqlite3ExtraAutoExtInit`. In a project-only build the driver prepends the dispatcher when hooks supply amalgamated sources or enable Vec1. In both cases `misc_ext_init.c` precedes the project sources.
5. **Generate and compile `sqlite3.c`.** `Makefile.msc` passes the ordered `EXTRA_SRC` list to SQLite's amalgamation generator. The extension code becomes part of the same C translation unit as SQLite; for example, RegexpMatches follows and can use the stock `regexp.c` implementation. When an application opens a connection, SQLite invokes the selected dispatcher. No separate extension DLLs or `.load` commands are needed.

The dispatcher defines `SQLITE_AUTOEXT_LIST` for later sources in the amalgamation. Each defined initializer guard contributes a quoted lowercase name followed by a comma. Later patcher runs preserve the previous guard spellings. [InfoSchema](https://github.com/pchemguy/SQLiteInfoSchema#autoexts-optional) supplies the array brackets and the selected SQLite built-ins. Refresh an older `out\cache\SQLiteInfoSchema\src\infoschema.c` and regenerate the dispatcher together when changing formats.

For an example of adapting this workflow to another extension, see [SQLiteExtensionTemplate](https://github.com/pchemguy/SQLiteExtensionTemplate). The [SQLite MSVC Build / Amalgamation Integration field note](https://github.com/pchemguy/Field-Notes/tree/main/notes/11-sqlite-msvc-build) discusses the underlying SQLite build mechanisms.

#### Verify dispatcher integration

When the build includes at least one stock or project extension source, run this query on a fresh connection:

```sql
SELECT sqlite_compileoption_used('EXTRA_AUTOEXT') AS dispatcher;
```

Expect `1` when the dispatcher option was compiled in and `0` when no extension sources were selected. The compile option does not establish that a particular extension registered; use the [registration checks](#post-build-registration-checks) for that.

## Static extension hooks

Use a static hook for sources that need their own compiler flags or multiple compilations. The driver discovers `sqlite_ext_*.bat` hooks. Each enabled hook stages a C source, registers its initializer with the shared dispatcher, and appends its build inputs in the caller's environment. Disabled hooks contribute nothing.

| Variable | Contents after all hooks run | Consumer |
|---|---|---|
| `EXTRA_SRC` | Ordered amalgamated source paths, including `misc_ext_init.c` when needed | SQLite's amalgamation generator |
| `OPT_XTRA` | SQLite compiler definitions including each initializer guard | Upstream compiler settings |
| `STATIC_EXTRA` | Space-separated object names, e.g. `alpha.lo vec1-dispatch.lo vec1-avx2.lo` | [static_extra.msc](tool/static_extra.msc) through NMake's environment |
| `STATIC_RULES` | One `/f "path"` argument per static hook | Both final NMake invocations |

`:BUILD_OPTIONS` clears the accumulators. With stock extensions disabled, either a nonempty `EXTRA_SRC` or a nonempty `STATIC_EXTRA` requests `sqlite3ExtraAutoExtInit`. The same registration path therefore works with a single static extension, several static extensions, or a mix of static and amalgamated sources.

### Add an independently compiled extension

Suppose `alpha.c` sits beside the driver, includes `sqlite3.h` and defines `int sqlite3AlphaInit(sqlite3 *db)`. Add `sqlite_ext_alpha.bat` beside it and `tool\alpha.msc` under the tool directory. No central list or driver change is needed.

```bat
@echo off
if "%SQLITE_ENABLE_ALPHA%"=="0" exit /b 0
cd /d "%TSRC%" || exit /b 1
copy /y "%`dp0alpha.c" alpha.c >nul || exit /b 1
"%TCLSH_CMD%" "%TOOLDIR%\patch_sqlite_misc_autoext.tcl" alpha.c || exit /b 1
set "OPT_XTRA=%OPT_XTRA% -DSQLITE_ENABLE_ALPHA"
set "STATIC_EXTRA=%STATIC_EXTRA% alpha.lo"
set STATIC_RULES=%STATIC_RULES% /f "%TOOLDIR%\alpha.msc"
exit /b 0
```

The fragment defines the selected object recipe. Use unique object names and prefix any private NMake macros with the extension name. Start each recipe with a tab.

```makefile
alpha.lo: tsrc\alpha.c $(SQLITE3H)
	$(LTCOMPILE) $(CORE_CCONV_OPTS) -DSQLITE_CORE -c tsrc\alpha.c
```

The shared wrapper extends `TLIBS` and adds the corresponding target prerequisites once for all hooks. Each extension fragment can reuse the upstream compiler macros. Keep the staged implementation out of `EXTRA_SRC` to avoid compiling it a second time in `sqlite3.c`. [NMake supports repeated `/f` arguments](https://learn.microsoft.com/en-us/cpp/build/reference/running-nmake?view=msvc-170).

## Static Vec1 integration

[Vec1](https://sqlite.org/vec1.html) comes from the same SQLite source ZIP as the core. Its scalar and AVX2 implementations share one SQL interface. The [upstream Vec1 makefile](https://github.com/sqlite/sqlite/blob/master/ext/vec1/Makefile.msc) builds a loadable DLL. Here the SQLite binaries contain the implementation, and the existing dispatcher registers it for each connection. No Python, separate Vec1 download, extension DLL or application registration call is required.

### Select a build

With `USE_EXTRAS=1`, `SQLITE_ENABLE_VEC1` defaults to `1`. The full launcher explicitly enables it and preserves your `VEC1_AVX2` choice. For a custom selection run the driver directly. Each x86 or x64 build targets one Windows architecture. The two implementations are instruction-set choices within that binary.

| Hook selection | `VEC1_AVX2` | Objects linked into each target | Runtime choice |
|---|---|---|---|
| `USE_EXTRAS=0` or `SQLITE_ENABLE_VEC1=0` | Ignored by the hook | None | No Vec1 registration |
| Vec1 enabled | `0` | `vec1-only.lo` | Scalar |
| Vec1 enabled | `1` (x86/x64 default) | `vec1-dispatch.lo`, `vec1-avx2.lo` | AVX2 with FMA when usable, otherwise scalar |

For an isolated build, run these commands from `Current\MSVC` in a fresh developer prompt. This configuration exercises the dispatcher even with every amalgamated extension disabled.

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

Use `set "VEC1_AVX2=0"` before the driver for a scalar-only comparison. Keep `CL`, `_CL_` and global compiler options at your deployment baseline. Global `/arch:AVX2` could introduce unsupported instructions before CPU detection. The staged source rejects a baseline build that defines `__AVX2__`.

### Build pipeline

| Step | Owner | Input and output |
|---|---|---|
| 1. Generate the target tree | [sqlite_msbuild.bat](sqlite_msbuild.bat) | `:SQLITE_BUILD_INIT` uses the original `Makefile.msc` for `.target_source` and SQLite's Jim interpreter. |
| 2. Select the mode | [sqlite_ext_vec1.bat](sqlite_ext_vec1.bat) | `:EXTRA_SRC_THIRD` discovers the hook. It validates the switches and runs steps 3 and 4. After both succeed the hook appends `-DSQLITE_ENABLE_VEC1` to `OPT_XTRA`, its selected objects to `STATIC_EXTRA` and the `/f` argument for `vec1.msc` to `STATIC_RULES`. |
| 3. Adapt the entry points | [patch_sqlite_vec1.tcl](tool/patch_sqlite_vec1.tcl) | The hook's staging command reads `ext\vec1\vec1.c`, checks the upstream initialization block and writes `out\build\tsrc\vec1.c`. The generic patcher can then recognize `sqlite3Vec1Init(sqlite3*)`. |
| 4. Generate the caller | [patch_sqlite_misc_autoext.tcl](tool/patch_sqlite_misc_autoext.tcl) | The shared `misc_ext_init.c` gains the guarded declaration, call and `SQLITE_AUTOEXT_LIST` item. With stock modules off, the driver requests the dispatcher even when Vec1 is the only hook. |
| 5. Build the objects | [static_extra.msc](tool/static_extra.msc) and [vec1.msc](tool/vec1.msc) | Both NMake invocations use the same wrapper and fragments. The wrapper includes `$(TOP)\Makefile.msc` and integrates the selected objects. The Vec1 fragment defines all three recipes. Only selected objects are built. |
| 6. Export and package | [sqlite_msbuild.bat](sqlite_msbuild.bat) | The first call builds `sqlite3.def` through `libsqlite3.lib`. The harness scans that archive and replaces the export list. The second call builds the requested targets. The driver recreates the import library and collects the usual artifacts. |

### 7. Resulting build pipeline

```mermaid
flowchart TD
    A["sqlite_msbuild.bat"] --> B["Discover extension hooks"]
    B --> C["Amalgamated sources"]
    B --> D["Static extension hooks"]
    C --> E["EXTRA_SRC"]
    C --> H["Generated dispatcher"]
    D --> H
    H --> E
    D --> F["STATIC_EXTRA"]
    D --> G["STATIC_RULES"]
    F --> J["static_extra.msc"]
    J -->|"Includes"| I["Upstream Makefile.msc"]
    E --> I
    I --> L["Compile SQLite"]
    G --> K["Extension makefiles"]
    F -->|"Selects targets"| K
    K --> M["Extension objects"]
    L --> N["Static library, DLL and shell"]
    M --> N
    J -->|"Adds link inputs"| N
```

The arrows show dependencies. `STATIC_EXTRA` contains **object names**. `STATIC_RULES` supplies **makefiles**. NMake reads the wrapper first, then the extension fragments. The upstream default target stays first. When no static hook registers objects, the driver uses SQLite's original makefile directly.

Only `misc_ext_init.c` and any ordinary extension sources go into `EXTRA_SRC`. SQLite's `mksqlite3c.tcl` therefore emits a call to an external `sqlite3Vec1Init` in `sqlite3.c`. **An enabled amalgamation by itself is incomplete.** Use the packaged static library or link the matching Vec1 objects when compiling the generated source yourself. Putting `vec1.c` in `EXTRA_SRC` as well would duplicate the implementation and lose per-object control over code generation.

### Tcl adapter and per-connection dispatch

The hook runs these commands from `%TSRC%` using the driver's variables. The first command reads the original source on every invocation. The second updates the dispatcher shared by all selected extensions.

```cmd
"%TCLSH_CMD%" "%TOOLDIR%\patch_sqlite_vec1.tcl" "%SQLITEDIR%\ext\vec1\vec1.c" "%TSRC%\vec1.c"
"%TCLSH_CMD%" "%TOOLDIR%\patch_sqlite_misc_autoext.tcl" vec1.c
```

The adapter replaces the final block containing `sqlite3_extension_init` and `sqlite3_vec1_extra_init`. Appending a wrapper alone would retain the loadable entry point and a second registration mechanism. It preserves the upstream AVX2 bridge and the macro that redirects `initExtension` to `initMultiExtension` in the scalar half of the dual build. The following wrapper must appear **after** that redirection.

```c
#if !defined(VEC1SIMD) || VEC1SIMD==SCALAR
int sqlite3Vec1Init(sqlite3 *db){
  return initExtension(db, 0, 0);
}
#endif
```

On each open, `SQLITE_EXTRA_AUTOEXT=sqlite3ExtraAutoExtInit` invokes the existing dispatcher. In dual mode its Vec1 call reaches `initMultiExtension`. The MSVC branch checks CPU features and Windows support for saving XMM/YMM state. The adapter adds the FMA check needed by the optimized code. A usable AVX2 path calls the other object's `sqlite3Vec1InitAVX2`, otherwise the local scalar initializer runs. Both return their SQLite status through the same dispatcher. InfoSchema lists `vec1` once regardless of the selected implementation.

### NMake dependencies and link inputs

The [Vec1 compilation fragment](tool/vec1.msc) reuses `$(LTCOMPILE)` and `$(CORE_CCONV_OPTS)` for compatible CRT, debug, optimization and calling-convention settings. Each object depends on `tsrc\vec1.c` and `$(SQLITE3H)`. `SQLITE_CORE` keeps the generic patcher's standalone alias inactive. `VEC1_STATIC` selects direct SQLite API calls. Both defines are local to these recipes.

| Object | Additional compiler options | Symbol responsibility |
|---|---|---|
| `vec1-dispatch.lo` | `/DVEC1SIMD=SCALAR` | Defines `sqlite3Vec1Init` and references the optimized bridge |
| `vec1-avx2.lo` | `/DVEC1SIMD=AVX2 /arch:AVX2` | Defines `sqlite3Vec1InitAVX2` |
| `vec1-only.lo` | `/DVEC1_TEST_SCALAR` with `VEC1SIMD` undefined | Defines `sqlite3Vec1Init` with no bridge reference |

`TLIBS` supplies the selected objects to upstream's librarian, DLL linker and normal shell link. The wrapper also adds them as prerequisites of `libsqlite3.lib`, `$(SQLITE3DLL)` and `$(SQLITE3EXE)` so NMake builds them before use. The shell normally compiles its own copy of `sqlite3.c`. Updating only the static archive would leave that caller unresolved. The wrapper adds `tsrc\misc_ext_init.c` as a prerequisite of `sqlite3.c` and leaves SQLite's default target and build recipes intact. Use the normal amalgamation and shell settings. Upstream utility targets with independent link lines are outside this integration.

### Verify and troubleshoot

```cmd
out\bin\sqlite3.exe :memory: "SELECT vec1_info(),vec1_cos_distance(vec1_from_json('[1,0]'),vec1_from_json('[0,1]'));"
dumpbin /linkermember:2 out\lib\static\libsqlite3.lib | findstr /i Vec1Init
dumpbin /exports out\bin\sqlite3.dll | findstr /i Vec1Init
```

Expect a version string containing `Scalar` or `AVX2` and a distance of `1.0`. The dual archive contains both initializer symbols even on a scalar host. The DLL export filter selects `sqlite3Vec1Init` and excludes the internal AVX2 bridge. A scalar-only archive contains only the first initializer.

If the adapter rejects a snapshot, compare its initialization and CPU detection code with the expected fragments in the Tcl tool before updating it. An older cached ZIP may lack `ext\vec1\vec1.c`. Refresh both the ZIP and the extracted tree in that case. Use separate build bases for each configuration, including a change of Vec1 mode. The driver does not invalidate previous generated sources when a hook is removed.

## Project extension hooks

When `USE_EXTRAS=1`, the driver discovers and calls each project hook beside it. Each shipped hook enables its extension by default. Set an individual switch to `0` before calling `sqlite_msbuild.bat` to skip that extension and its downloads. The enabled extensions are compiled into SQLite.

| Project extension | Hook switch | SQL interface | Build dependency |
|---|---|---|---|
| [ICUex](https://github.com/pchemguy/SQLiteICUex) | [`SQLITE_ENABLE_ICUEX`](sqlite_ext_icuex.bat) | `UTF_CI` and `UTF_CI_AI` collations; `str_casefold()` and `str_normalize()`. | `USE_ICU=1` supplies ICU. |
| [InfoSchema](https://github.com/pchemguy/SQLiteInfoSchema) | [`SQLITE_ENABLE_INFOSCHEMA`](sqlite_ext_infoschema.bat) | Read-only views in the `information_schema` attachment by default. The `autoexts` view reads the compiled extension list directly. | SQLite’s virtual-table and metadata interfaces; no external library. |
| [PBLOB](https://github.com/pchemguy/SQLitePackedBlob) | [`SQLITE_ENABLE_PBLOB`](sqlite_ext_pblob.bat) | `pblob_pack()` and `pblob_unpack()` convert between numeric JSON arrays and binary16/binary32 BLOBs. | SQLite’s private JSON code and [FP16 headers](#fp16-headers-for-pblob); no FP16 library. |
| [RegexpMatches](https://github.com/pchemguy/SQLiteRegexpMatches) | [`SQLITE_ENABLE_REGEXPMATCHES`](sqlite_ext_regexpmatches.bat) | `regexp_matches()` and `regexpi_matches()` return successive matches as a JSON array. | SQLite’s private JSON code and the stock `regexp.c` engine (`SQLITE_EXTRA=1`), which must precede this source in the amalgamation. |
| [Vec1](https://sqlite.org/vec1.html) | [`SQLITE_ENABLE_VEC1`](sqlite_ext_vec1.bat) | `vec1` virtual tables, `vec1_info()` and vector functions | [Static integration](#static-vec1-integration) using SQLite's Vec1 source. |

### Post-build registration checks

From the build base, open a fresh connection with `out\bin\sqlite3.exe -init NUL :memory:`. The registry queries below are safe for any preset: an omitted extension contributes no matching rows. Run a functional query only for an extension you enabled.

#### ICUex

```sql
SELECT name FROM pragma_collation_list
WHERE name IN ('UTF_CI', 'UTF_CI_AI') ORDER BY name;

SELECT name, builtin, type, enc, narg, flags FROM pragma_function_list
WHERE name IN ('str_casefold', 'str_normalize') ORDER BY name, narg;
```

Expected collations: `UTF_CI`, `UTF_CI_AI`.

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

This registration probe returns `infoschema_functions`, `infoschema_stats`, and `infoschema_tables` in order. The functional check below queries the public view with default activation settings.

With default activation, `SELECT name FROM information_schema.autoexts;` lists build selections, including `icuex`, `infoschema`, `pblob`, `regexpmatches` and `vec1` in the full preset. The list does not track runtime loads. To verify the full launcher's environment and path features without printing environment values, run the following query. Expect `1` and the path of the loaded SQLite binary on Windows.

```sql
SELECT EXISTS (SELECT 1 FROM pragma_module_list WHERE name='infoschema_environ'),
       infoschema_sqlite_path();
```

#### PBLOB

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

```sql
SELECT name, builtin, type, enc, narg, flags FROM pragma_function_list
WHERE name IN ('regexp_matches', 'regexpi_matches') ORDER BY name, narg;
```

| name | builtin | type | enc | narg | flags |
|---|---:|---|---|---:|---:|
| regexp_matches | 0 | s | utf8 | 2 | 2099200 |
| regexpi_matches | 0 | s | utf8 | 2 | 2099200 |

### Functional SQL checks

Run the query for each enabled project extension on a fresh connection:

| Extension | Query | Expected value |
|---|---|---|
| ICUex | `SELECT str_casefold('ABC');` | `abc` |
| InfoSchema | `SELECT name FROM information_schema.functions WHERE builtin = 1 AND name = 'abs' AND narg = 1;` | `abs` |
| PBLOB | `SELECT typeof(pblob_pack('[1,2]'));` | `blob` |
| RegexpMatches | `SELECT regexp_matches('[0-9]+', 'a12b3');` | `["12","3"]` |
| Vec1 | `SELECT vec1_cos_distance(vec1_from_json('[1,0]'),vec1_from_json('[0,1]'));` | `1.0` |

### Adding a hook

With `USE_EXTRAS=1` (the default), `:EXTRA_SRC_THIRD` calls each hook with no arguments after `out\build\tsrc` is ready and before SQLite is built. Hooks still run when `SQLITE_EXTRA=0`.

1. **Name and locate the hook.** Place `sqlite_ext_<name>.bat` beside `sqlite_msbuild.bat`. Discovery matches every file named `sqlite_ext_*`, not just `.bat` files, so keep notes and source files outside that prefix. The dispatcher quotes the hook path; SQLite’s `Makefile.msc` still requires a space-free build base.
2. **Stage the sources.** Use `%PROJDIR%` for project inputs and `%TSRC%` for prepared sources; do not rely on the caller's current working directory.
3. **Extend the build settings.** Append compiler definitions to `OPT_XTRA`. For amalgamated code append paths to `EXTRA_SRC`. For [static extensions](#static-extension-hooks) append objects to `STATIC_EXTRA` and makefile arguments to `STATIC_RULES`. Preserve entries from the stock stage and earlier hooks, and leave the updated variables in the caller's environment when the hook returns.
4. **Arrange registration.** Update the generated dispatcher for the extension’s initializer. `:EXTRA_SRC_STOCK` adds `misc_ext_init.c` and the `SQLITE_EXTRA_AUTOEXT` definition for a stock build. Otherwise `:EXTRA_SRC_THIRD` adds them after the hooks when `EXTRA_SRC` is nonempty or `STATIC_EXTRA` is set.

A nonzero exit code from a hook stops the build before NMake compiles SQLite.

## Exports and import library

`:SQLITE_BUILD` works in `out\build`. The definition file and the two `.lib` files have different roles in its four steps:

1. **Build the initial definition target.** The `sqlite3.def` NMake target depends on `libsqlite3.lib`. Passing the configured source list here makes the static library available for symbol inspection:

   ```cmd
   nmake /nologo "EXTRA_SRC=%EXTRA_SRC%" "TOP=%SQLITEDIR%" /f "%SQLITE_MAKEFILE%" %STATIC_RULES% sqlite3.def
   ```

2. **Replace `sqlite3.def`.** `:SQLITE_EXPORTS` captures `dumpbin /linkermember:2 libsqlite3.lib` output in `exports.txt` and passes it to [generate_exports.tcl](tool/generate_exports.tcl) using the existing `jimsh0.exe`. The parser retains the harness's broad alphanumeric-prefix-and-underscore naming policy (including custom extension symbols) and additionally accepts `sqlite3[0-9A-Za-z]+Init` (case-sensitive), removes an optional leading underscore and numeric `@N` suffix, and sorts and deduplicates the normalized names case-sensitively. It writes a complete definition with an `EXPORTS` header to `sqlite3.def.tmp`, then the harness replaces `sqlite3.def`.
3. **Run the requested build.** The final NMake invocation uses the same prepared sources. Here `%*` is the target or options passed to the main batch file; with no arguments NMake uses its default target:

   ```cmd
   nmake /nologo "EXTRA_SRC=%EXTRA_SRC%" "TOP=%SQLITEDIR%" /f "%SQLITE_MAKEFILE%" %STATIC_RULES% %*
   ```

4. **Regenerate the import library.** `lib.exe` uses the replacement definition file and the active MSVC target (`x86` or `x64`). Its output is `sqlite3.lib`, not the static `libsqlite3.lib` inspected in step 2:

   ```cmd
   lib /def:"%BUILDDIR%\sqlite3.def" /out:"%BUILDDIR%\sqlite3.lib" /machine:%VSCMD_ARG_TGT_ARCH%
   ```

Both temporary files are opened for overwrite, not append. A failed `dumpbin`, a missing `sqlite3_open` in the parsed list, or a failed definition replacement aborts the build before the final NMake and import-library steps. Temporary files left by an interrupted run are not reused. The required core symbol is a sanity check, not a complete ABI validation.

**x86 and x64:** `_sqlite3_open` and `sqlite3_open` both normalize to `sqlite3_open`, following the decoration handling of [SQLite's own export rule](https://github.com/sqlite/sqlite/blob/915d9c4acea4a9036d1df7dcf9e8bd747ba726c4/Makefile.msc#L1872-L1876) without restricting exports to SQLite's built-in API prefixes. This is a symbol-list transformation, not proof that the DLL links or exports the intended ABI. Before distributing either architecture, use `dumpbin /exports out\bin\sqlite3.dll` to check for `sqlite3_open` and the expected custom exports, then link and run a matching-architecture client using the packaged import library and DLL. See [Harness tests](#harness-tests).

## Packaged artifacts

| Files collected | Destination | Use |
|---|---|---|
| `sqlite3.exe`, `sqlite3.dll` | `out\bin` | Command-line shell and SQLite runtime |
| `zlib1.dll` | `out\bin` | Collected when ZLIB is enabled and the file is present; the default `sqlite3.dll` links ZLIB statically. |
| `icu*.dll` | `out\bin` | ICU runtime libraries when ICU is enabled. |
| `sqlite3*.h` from `out\build` | `out\include` | Generated SQLite headers |
| `sqlite3.def`, `sqlite3.lib` | `out\lib\import` | Export definition and import library for linking against `sqlite3.dll` |
| `libsqlite3.lib` | `out\lib\static` | Static SQLite library, not the DLL import library |

**Collection is best effort.** `:COLLECT_BINARIES` clears files directly under `out\bin` before copying available products. It does not clear the include or library directories, so older files can remain there. The collector returns success even if an expected artifact is absent or a copy fails. Exit `0` is **not** a guarantee of a complete or current distribution; check the files required by your consumer. Do not keep unrelated files in `out\bin`.

### Static library vs. import library

| How the client uses SQLite | Link-time input | Runtime consequence |
|---|---|---|
| Static linking | `out\lib\static\libsqlite3.lib` plus the link inputs for the enabled dependencies (below) | SQLite's object code is part of the client. ICU remains a runtime dependency when enabled. |
| DLL linking | `out\lib\import\sqlite3.lib` | The client needs the matching `sqlite3.dll` and its enabled runtime dependencies. The import library itself is not needed at runtime. |

For a static client using the default build, also link `out\sqlite\compat\zlib\zlib.lib` and the ICU import libraries `icuuc.lib` and `icuin.lib` from `out\sqlite\compat\icu\lib64` (x64) or `out\sqlite\compat\icu\lib` (x86). These files are not copied to `out\lib\static`. Deploy the matching ICU runtime DLLs; there is no ZLIB DLL to deploy for default static ZLIB linkage. Omit the inputs for dependencies disabled in your build.

## Use and test custom SQLite from Conda Python

Conda Python’s standard-library `sqlite3` module normally loads the SQLite shared library shipped in the environment. Replace that library with a compatible custom build, and a fresh Python process will use it through the same `sqlite3` API. Rebuilding Python from source is normally unnecessary.

| Platform | SQLite runtime, relative to the Conda environment root | Usual build toolchain |
|---|---|---|
| Windows | `Library\bin\sqlite3.dll` | MSVC (Visual Studio C++ Build Tools) |
| Linux | `lib/libsqlite3.so.0` (usually a symlink to a versioned file) | GCC |

- **Match the architecture.** The custom SQLite library **must** target the same architecture as the Conda Python interpreter. An x86 Python needs an x86 DLL even on 64-bit Windows.
- **Match the binary interface.** Use a compatible toolchain and build configuration. The library must export the SQLite C API functions that Python’s `_sqlite3` extension was built to call.
- **Supply missing shared dependencies.** If the environment or target system does not already provide a library that SQLite links dynamically, copy the matching DLL or `.so` next to the SQLite library. On Linux, make sure the dynamic loader searches that directory for those dependencies; placing the files side by side is not sufficient on its own.

### Use SQLite from Python in a Windows Conda environment

On Windows, replace the DLL manually; the harness does not install it into Conda. For the default build, activate the environment that supplied ICU. Run `dumpbin /dependents out\bin\sqlite3.dll` and check that the named ICU DLLs and their matching data DLL are still in `%CONDA_PREFIX%\Library\bin`. A Conda update can change the ICU version without refreshing the [staged copy](#conda-icu-staging). If they match, copy only `sqlite3.dll`; ZLIB is linked statically.

1. From the harness directory, run `python tool\sqlite3_dll_path.py` to see which DLL Python’s `sqlite3` module loads. Continue only if it reports `%CONDA_PREFIX%\Library\bin\sqlite3.dll`.
2. Close processes using that DLL. Rename the original to an unused backup name before copying the build, so the copy cannot overwrite a file hard-linked to Conda’s package cache:

   ```cmd
   ren "%CONDA_PREFIX%\Library\bin\sqlite3.dll" sqlite3.dll.conda && copy "out\bin\sqlite3.dll" "%CONDA_PREFIX%\Library\bin\sqlite3.dll"
   ```

3. Start a fresh Python process and check the loaded DLL again. If at least one extension source was selected, the dispatcher query should print `1`. Then run the SQL checks for the interfaces you need.

   ```cmd
   python tool\sqlite3_dll_path.py
   python -c "import sqlite3; db = sqlite3.connect(':memory:'); print(db.execute('SELECT sqlite_compileoption_used(?)', ('EXTRA_AUTOEXT',)).fetchone()[0]); db.close()"
   ```

If the rename succeeded but the copy or Python import failed, close processes using the DLL. Move any failed replacement aside, then restore the original with `ren "%CONDA_PREFIX%\Library\bin\sqlite3.dll.conda" sqlite3.dll` (use the backup name you chose). Start a fresh Python process and recheck the loaded DLL.

### Linux: install a preset with the GCC harness

From the [Linux GCC harness](../GCC/README.md#use-the-build-from-conda-python) directory, run [sqlite_build_conda.sh](../GCC/sqlite_build_conda.sh) with the preset you want. Use `full` for the shipped project extensions.

```bash
./sqlite_build_conda.sh --preset full
```

The wrapper creates or reuses `./out/conda` (or `$OUT_DIR/conda` if overridden). It builds the selected preset, replaces the real file behind that environment’s `lib/libsqlite3.so.0`, and verifies with its own Python that the built library was loaded. It does not require prior Conda activation or use the caller’s `$CONDA_PREFIX` to choose its target.

With the default output directory, run `./out/conda/bin/python` directly. If bootstrap created the activation script, you can instead run `source ./out/conda_activate.sh` in Bash. For a different existing Conda environment, see [manual Linux installation](../GCC/README.md#use-a-different-existing-conda-environment).

### Test the SQL surface from Python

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
])
def test_sqlite_surface(sql, params, expected):
    with closing(sqlite3.connect(":memory:")) as db:
        assert db.execute(sql, params).fetchone() == (expected,)
```

A matching `sqlite3.sqlite_version` cannot distinguish two builds of the same release. The [registration queries](#post-build-registration-checks) also work through `db.execute()`.

For further details, refer to [SQLiteExtensionTemplate](https://github.com/pchemguy/SQLiteExtensionTemplate/blob/main/README.md)

## Recovery and reproducibility

### What is reused?

Downloads, archive extraction and ICU staging use different reuse rules:

| Existing item (relative to the build base) | What it skips | What still happens |
|---|---|---|
| Target file under `out\cache\` | Its download | Preflight still runs. A cache hit does not verify the file or invalidate existing build products. |
| `out\sqlite\Makefile.msc` | SQLite extraction unless `out\sqlite.zip.part` exists | The source ZIP and destination are still required. |
| `out\sqlite\compat\zlib\win32\Makefile.msc` | ZLIB extraction unless `out\sqlite\compat\zlib.tar.gz.part` exists | The source archive is still required. |
| `out\sqlite\compat\zlib\zlib1.dll` | The driver’s explicit `ZLIBLIB=all` invocation | The upstream shell build can rebuild ZLIB; the collector copies the DLL only if it remains. |
| `out\sqlite\compat\FP16-master\` | FP16 extraction unless `out\sqlite\compat\fp16_master.zip.part` exists | With PBLOB enabled, the ZIP is required and headers are copied into `tsrc`. |
| `out\sqlite\compat\icu\.icu-staged` | Copying ICU from the active prefix | Preflight checks the prefix; staging revalidates the files already in the build tree. |

### Cleaning and rebuilding

`sqlite_msbuild.bat clean` forwards `clean` to the final NMake invocation. It is not a project reset: the download cache, extracted source and staged dependencies are separate from NMake's outputs. Replacing just a cached file does not force regeneration of `tsrc`, `sqlite3.c` or its binaries.

| Situation | Action |
|---|---|
| You need to download a cached file again | Move the existing target file out of the cache, then rerun the build. |
| An archive extraction was interrupted | Leave the destination’s `<archive-name>.part` marker in place and rerun with the cached archive. Extraction is in place; if partial or conflicting trees prevent a retry, move the affected tree aside. For SQLite, `out\sqlite` also contains the staged dependencies. |
| A staged ICU tree fails validation | Move `out\sqlite\compat\icu` aside, then rerun from the matching Conda prefix. Do not mix individual files from different installations. |
| ICU staging stopped and left `icu.stage` | Inspect the staging directory and move it aside before retrying. Fresh ICU staging requires a new directory. |
| You need a different architecture, feature configuration, dependency version or clean source snapshot | Start in a separate clean base. Replacing a cached archive alone does not invalidate an already completed extraction or rebuild its dependent artifacts. |

To reset the **same** build completely, move aside that base's generated `out` directory after retaining any artifacts you need. For a **different** architecture, configuration, or dependency installation, use a separate base.

### Reproducing a build

The default inputs are not pinned: a fresh cache can select a different SQLite snapshot, ZLIB release, revision of any project extension (`main`), or FP16 revision (`master`). To reconstruct a build, retain:

- The exact archives and extension C sources with their hashes; record the SQLite check-in, ZLIB release, and extension and FP16 commits.
- The Conda ICU package version, build identifier and target architecture. ICU comes from the active prefix, not the download cache.
- The MSVC toolset, target architecture and build switches, including any individual extension overrides.
- The harness commit and any local changes to the driver, hooks or Tcl tools: those files determine how the cached inputs become the amalgamation.

Reusing a cache avoids downloading different source bytes; it does not reproduce the toolchain or Conda environment.

### Exit status

Most stages stop on a nonzero status. A dispatched diagnostic returns `100` and ends the build before downloads. Normal completion returns `0`, but [artifact collection](#packaged-artifacts) is best effort: a missing output or failed copy does not necessarily change that status.

## Harness tests

From this `README.md`'s directory in a Windows MSVC developer prompt with Python and pytest available:

```cmd
python -m pytest tests
```

| What you want to verify | How to check it |
|---|---|
| Harness behavior | The pytest suite exercises download caching with a loopback HTTP server, archive staging with local fixtures, environment checks and project-hook selection. No test in this suite substitutes for building and loading your target DLL. |
| Tcl staging and recovery | `python -m pytest -q tests/test_file_utils.py tests/test_vec1.py -k "not native"` uses `out\build\jimsh0.exe` when available, otherwise `tclsh`. It covers backslash aliases, missing `pid`, occupied siblings, failed writes and renames, retained backups and standalone copy and replacement tools. |
| Export parsing | `python -m pytest -q tests/test_exports.py -k "not native"` exercises synthetic x86/x64 symbol lists using the built `out\build\jimsh0.exe` or `tclsh` on `PATH`. It requires neither MSVC nor a built SQLite DLL. |
| Native Vec1 integration | [test_vec1.py](tests/test_vec1.py) uses the cached `out\cache\sqlite.zip` and an isolated copy of the harness. Run `python -m pytest -q tests/test_vec1.py` in initialized x86 and x64 prompts with a space-free temporary directory. Each configuration has a fresh build base. Cases cover two static hooks together, scalar Vec1 alone, disabled Vec1 and a separate hook with the Vec1 hook and fragment removed. Checks include CLI queries, archive and DLL symbols, and two connections per linked client. Native cases skip without the toolchain or ZIP. |
| Native export smoke test | `python -m pytest -q tests/test_exports.py -k native` compiles a small C fixture, runs the actual batch export stage, checks stale-file and failure handling, builds a DLL/import library and runs a client. Run separately in initialized x86 and x64 MSVC prompts; the fixture is not a full SQLite build. The test skips when the required tools are unavailable. |
| Per-connection SQL registration | Run the [post-build checks](#post-build-registration-checks) in the packaged shell or through the target Python interpreter. |
| DLL interface for a target architecture | Compile a client that calls `sqlite3_open()` with `out\include\sqlite3.h`, link against `out\lib\import\sqlite3.lib`, and run it with the matching `out\bin\sqlite3.dll` and runtime dependencies. |

## Summary

Use the packaged build according to how your application consumes SQLite:

- **Shell:** Start `out\bin\sqlite3.exe` and run the [registration checks](#post-build-registration-checks) for the extensions you selected.
- **DLL client:** Compile with the headers in `out\include`, link against `out\lib\import\sqlite3.lib`, and deploy the matching `sqlite3.dll` and its runtime dependencies.
- **Static client:** Link `out\lib\static\libsqlite3.lib` and the [link inputs for its enabled dependencies](#static-library-vs-import-library).
- **Before distribution:** Check that the [required artifacts](#packaged-artifacts) were collected and test the interface the consumer will actually use.
