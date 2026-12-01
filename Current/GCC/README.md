# Building SQLite with GCC on Linux

## Overview

- [`sqlite_build.sh`](./sqlite_build.sh) builds the Linux CLI, shared and static libraries, headers and pkg-config file with Bash, GCC and SQLite’s build system. Python is not required for this build.
- The default `full` preset includes upstream ICU, the stock SQLite modules and all enabled [project extension hooks](#project-extension-hooks). Selected extensions are built into the amalgamation and registered on each new connection; applications do not need to load them separately.
- [`sqlite_build_conda.sh`](./sqlite_build_conda.sh) builds a preset, installs the resulting shared library in a local Conda prefix and verifies it from that prefix’s Python.

## Build

The driver requires Bash, GCC, GNU Make, binutils, `flock`, and standard GNU utilities. Downloads and extraction use `curl` and `unzip`. Source preparation uses system `tclsh` when available or builds SQLite’s bundled Jim interpreter. The default build needs ICU and zlib development packages; on APT or DNF systems the driver attempts to [install missing dependencies](#system-dependencies).

Run the following from the directory containing the driver. The commands use the default output path.

```bash
./sqlite_build.sh
./out/bin/sqlite3 -batch -init /dev/null :memory: "SELECT sqlite_compileoption_used('EXTRA_AUTOEXT') AS dispatcher;"
```

The default build prints `1`. The query checks the compile option, not individual registrations; see [Verification](#verification) for those.

Choose a **dedicated, writable output root without spaces**. By default it is `out/` beside the script, regardless of the caller’s directory. A relative `OUT_DIR` is resolved from the **caller’s** working directory. When the harness itself is in a directory with spaces, use an absolute, space-free `OUT_DIR`.

### Presets and switches

| `--preset` | Upstream ICU | Stock modules | Project hooks | Required development packages beyond the toolchain |
|---|---|---|---|---|
| `bare` | Off | Off | Off | None |
| `bare-icu` | On | Off | Off | ICU |
| `bare-icu-ext` | On | On | Off | ICU, zlib |
| `full` (default) | On | On | On | ICU, zlib |

`./sqlite_build.sh --check-preset NAME` validates the name without starting a build. Environment switches accept `0` or `1` and override preset defaults.

| Variable | Effect |
|---|---|
| `USE_ICU` | Enable upstream SQLite ICU functions and ICU collations. |
| `SQLITE_EXTRA` | Integrate the stock `ext/misc` modules. The compression and SQL archive modules require zlib. |
| `USE_EXTRAS` | Run the project hooks. Setting it to `0` skips all project downloads without disabling stock modules. |

Each shipped project hook defaults on when `USE_EXTRAS=1`. Set its individual switch to `0` to omit it. If you turn off a prerequisite, explicitly turn off the hook that requires it; the driver does not silently change your selection.

```bash
# Keep a bare distribution alongside the default one.
OUT_DIR=./out-bare ./sqlite_build.sh --preset bare

# Build project extensions without the stock modules or their regex engine.
SQLITE_EXTRA=0 SQLITE_ENABLE_REGEXPMATCHES=0 ./sqlite_build.sh --preset full
```

`bare` selects dependencies and extensions; it does not reset SQLite to upstream compile defaults. All presets enable session support, FTS3/4/5, RTree, GeoPoly, column metadata, DBPAGE, DBSTAT and carray. The [base compile flags](./sqlite_build.sh) also enable RBU, API armor and STAT4, disable double-quoted string literals (`SQLITE_DQS=0`), and enable foreign keys by default. `CC` selects the compiler (default `gcc`), `CFLAGS` defaults to `-O2`, and `JOBS` sets Make parallelism. `CPPFLAGS` and `LDFLAGS` are passed through to configure.

### System dependencies

When ICU is selected, the harness probes `icu-i18n` and `icu-uc` with `pkg-config` and passes their flags directly to configure. SQLite and ICUex call both APIs. Specifying them explicitly also works on Fedora, where `icu-io` alone contributes only `-licuio`. When the stock modules are selected, the harness probes `zlib` and checks that configure found its headers and library.

| Package manager | ICU | zlib | Provider of `pkg-config` if missing |
|---|---|---|---|
| APT | `libicu-dev` | `zlib1g-dev` | `pkg-config` |
| DNF | `libicu-devel` | `pkgconfig(zlib)` | `pkgconf-pkg-config` |

A missing requirement triggers installation through APT or DNF, followed by a second probe. Only package installation and the APT index refresh use `sudo` when the caller is an ordinary user. Other distributions can build with the required modules already installed. The `bare` and `bare-icu` presets leave optional zlib support to SQLite's own detection. ICU and zlib runtime libraries are resolved by the system loader.

## Local outputs

The paths below are relative to the build harness when `OUT_DIR` is unset.

| Default path | Contents |
|---|---|
| `./out/bin/sqlite3` | Native SQLite CLI |
| `./out/lib/libsqlite3.so`, `./out/lib/libsqlite3.so.0` | Linker and runtime symlinks to `./out/lib/libsqlite3.so.<version>` |
| `./out/lib/libsqlite3.a` | Static SQLite library |
| `./out/include/sqlite3.h`, `./out/include/sqlite3ext.h`, `./out/include/sqlite3session.h` | SQLite public, extension and session headers |
| `./out/lib/pkgconfig/sqlite3.pc` | Relocatable compiler and linker flags, including dependencies for static linking |
| `./out/cache/` | SQLite source ZIP, selected project C files, and the FP16 ZIP for PBLOB |
| `./out/sqlite/` | Extracted SQLite source tree |
| `./out/build/` | Configured build, staged sources in `./out/build/tsrc/`, and generated `./out/build/sqlite3.c` |
| `./out/build/build-inputs.txt` | Source digests, effective flags, compiler and dependency information |

`./out/bin`, `./out/include` and `./out/lib` point into `./out/package/`. The harness stages and verifies the distribution before switching the `./out/package` symlink. To make a copy that preserves the relative library symlinks, run

```bash
mkdir -p ./dist
cp -a ./out/package/. ./dist/
```

For a shared-library consumer, set `PKG_CONFIG_PATH=./out/lib/pkgconfig` and select the local library at runtime. For static linking, use `./out/lib/libsqlite3.a` and retain the private system link flags from `pkg-config --static --libs sqlite3`. The installed CLI embeds the customized amalgamation. The tests exercise the packaged libraries through separate C clients.

## Source preparation and reuse

The [build driver](./sqlite_build.sh) registers stock sources first, then sources the enabled project hooks. It obtains SQLite’s source ZIP from `https://sqlite.org/src/zip/sqlite.zip`, fetches the registered inputs, configures SQLite and runs `make .target_source`. The [initializer patcher](./tool/patch_sqlite_misc_autoext.tcl) adapts extension entry points and generates `tsrc/misc_ext_init.c`; the [include bundler](./tool/bundle_extra_src.tcl) expands local includes. If any sources were selected, the ordered `EXTRA_SRC` list and `SQLITE_EXTRA_AUTOEXT=sqlite3ExtraAutoExtInit` put the code and its per-connection dispatcher into the amalgamation.

The [source helpers](./tool/sources.sh) reuse a nonempty regular file in `out/cache/` without a network request. On a miss, the download must complete with final HTTP status `200`, a declared media type other than `text/html`, and a nonempty payload. This checks headers and transfer success, not the payload’s contents. ZIP extraction separately checks for one source root with the expected files.

| Input | Cached location under `out/cache/` | Source |
|---|---|---|
| SQLite | `sqlite.zip` | SQLite source snapshot |
| Project C sources | `<repository>/src/<name>.c` | Selected extension repositories’ `main` branches |
| FP16 headers | `fp16_master.zip` | FP16’s `master` branch, when required by a hook |

A different SQLite archive digest triggers re-extraction. Changes to the recorded sources, hooks, flags, compiler or dependency information trigger reconfiguration; builds sharing a root are serialized. The manifest in `out/build/build-inputs.txt` records what was used, not a trusted upstream checksum or version pin. To refresh an input, move its cached file aside and rebuild. To reproduce a configuration, retain the input files and manifest together with the toolchain and dependency versions.

`./sqlite_build.sh clean` removes managed source, build and package outputs, preserving the download cache and any Conda prefix. Use separate `OUT_DIR` values to keep multiple distributions available at once.

### Project extension hooks

| Project extension | Hook switch | SQL interface | Build dependency |
|---|---|---|---|
| [ICUex](https://github.com/pchemguy/SQLiteICUex) | [`SQLITE_ENABLE_ICUEX`](./sqlite_ext_icuex.sh) | Unicode case folding, normalization and collations. | `USE_ICU=1`. |
| [InfoSchema](https://github.com/pchemguy/SQLiteInfoSchema) | [`SQLITE_ENABLE_INFOSCHEMA`](./sqlite_ext_infoschema.sh) | Read-only virtual tables for SQLite metadata. | SQLite’s virtual-table and metadata interfaces; no external library. |
| [PBLOB](https://github.com/pchemguy/SQLitePackedBlob) | [`SQLITE_ENABLE_PBLOB`](./sqlite_ext_pblob.sh) | Convert between numeric JSON arrays and binary16/binary32 BLOBs. | SQLite’s private JSON code and FP16 headers staged into `tsrc`; no FP16 library. |
| [RegexpMatches](https://github.com/pchemguy/SQLiteRegexpMatches) | [`SQLITE_ENABLE_REGEXPMATCHES`](./sqlite_ext_regexpmatches.sh) | Return successive regular-expression matches as a JSON array. | SQLite’s private JSON code and stock `regexp.c` (`SQLITE_EXTRA=1`), earlier in the amalgamation. |

To add a hook, place `sqlite_ext_<name>.sh` beside the driver. With `USE_EXTRAS=1` it sources the matching files in filename order after stock registration. Each hook owns its switch, defaults and prerequisites; no driver edit is needed.

- Register a remote C source with `project_source REPOSITORY BASENAME MACRO` (for `pchemguy/REPOSITORY`, branch `main`, file `src/BASENAME.c`), or a local one with `add_source PATH MACRO`.
- Register extra downloads with `register_download URL CACHE_PATH`. Include header archives in `header_archives` to track changes. Downloads start after all hooks have registered.
- Add a preparation function to `prepare_steps` if files must be staged after `tsrc` exists. A hook can also append a SQL query returning `1` to `smoke_tests` for pre-publication verification.

## Use the build from Conda Python

Run the wrapper from Bash with a dedicated, writable, whitespace-free output path. The bundled bootstrap supports glibc-based x86-64 and AArch64 Linux. No prior activation is required: the target is `$OUT_DIR/conda` (default `./out/conda`), not the caller’s active Conda prefix.

```bash
./sqlite_build_conda.sh --preset full
```

On first setup, the wrapper stages the [bootstrap script](./tool/conda_env/Anaconda.sh) and the [base](./tool/conda_env/Anaconda_bootstrap.yml) and [project](./tool/conda_env/Anaconda.yml) manifests beside the target prefix. The bootstrap uses Micromamba to create the environment and writes `./out/conda_activate.sh`. Later runs reuse the prefix when its Python is executable and no interrupted setup is pending.

On a rebuild the wrapper removes the managed `out/bin` link and `out/build` directory, retaining sources and downloads. It refuses to claim an unmarked output root containing any of its managed paths. After building, it replaces the actual file behind the prefix’s `lib/libsqlite3.so.0` by rename, preserving the Conda symlinks and package-cache hardlinks. The installed filename can still carry Conda’s version.

The wrapper starts the prefix’s Python in isolated mode, opens a SQLite connection, checks the library path in `/proc/self/maps` and compares its bytes with `out/lib/libsqlite3.so.0`. It prints the interpreter, loaded path, SQLite version and source ID. If this check fails, it restores the previous library.

### Run Python and check the extensions

For scripts and tests, invoke the environment’s interpreter directly. For example, check the dispatcher on the same connection your Python application would use:

```bash
./out/conda/bin/python -I - <<'PY'
import sqlite3
from contextlib import closing

with closing(sqlite3.connect(":memory:")) as db:
    print(db.execute("SELECT sqlite_compileoption_used('EXTRA_AUTOEXT')").fetchone()[0])
PY
```

Expect `1` for a build containing selected extension sources, or `0` for an unmodified `bare` preset. The [per-extension SQL checks](#verification) run through the same `db.execute()` interface. A version match alone does not identify a custom build.

For interactive use:

```bash
source ./out/conda_activate.sh
python -c 'import sqlite3, sys; print(sys.executable, sqlite3.sqlite_version)'
conda deactivate
```

### Switch presets or keep separate environments

Rerun the wrapper with another `--preset` to replace SQLite in that prefix, then start a fresh Python process. If a Conda package update reinstalls its own library, rerun the wrapper. To keep two environments, use distinct output roots:

```bash
OUT_DIR=./out-bare ./sqlite_build_conda.sh --preset bare
./out-bare/conda/bin/python -c 'import sqlite3; print(sqlite3.sqlite_version)'
```

## Verification

Successful publication means the staged CLI reported the expected SQLite version and passed the selected hooks’ smoke queries. The CLI embeds the amalgamation, so it does not by itself verify how a separate application links or which shared library Python loaded.

| Extension | Registration on a fresh connection | Functional SQL probe | Expected value |
|---|---|---|---|
| ICUex | `UTF_CI`, `UTF_CI_AI`; `str_casefold/1`, `str_normalize/2` | `SELECT str_casefold('ABC');` | `abc` |
| InfoSchema | Virtual-table modules including `funcs`, `stats`, `tables` | `SELECT name FROM funcs WHERE builtin = 1 AND name = 'abs' AND narg = 1;` | `abs` |
| PBLOB | `pblob_pack/1`, `pblob_pack/2`, `pblob_unpack/1` | `SELECT typeof(pblob_pack('[1,2]'));` | `blob` |
| RegexpMatches | `regexp_matches/2`, `regexpi_matches/2` | `SELECT regexp_matches('[0-9]+', 'a12b3');` | `["12","3"]` |

Here `name/n` means a function with `n` arguments. Run a functional probe only for an enabled extension. For absence checks, query the matching registry (`pragma_function_list`, `pragma_collation_list` or `pragma_module_list`) with exact names; an omitted registration returns no rows. The shell can register some stock extensions itself: use a **library connection** to verify that stock modules are absent.

| Stock source(s) | Availability checked on a fresh library connection |
|---|---|
| `compress`, `decimal`, `noop`, `regexp`, `remember`, `rot13`, `sha1`, `shathree`, `sqlar`, `uuid` | `compress`, `decimal`, `noop`, `regexpi`, `remember`, `rot13`, `sha1`, `sha3`, `sqlar_compress`, `uuid` |
| `csv`, `fuzzer`, `prefixes`, `series` | Virtual-table modules `csv`, `fuzzer`, `prefixes`, `generate_series` |
| `uint` | Collation `uint` |

### Run the harness tests

From this directory, with Python and pytest available:

```bash
python3 -m pytest -v ./tests
```

- [Helper tests](./tests/test_harness.py) exercise cache, downloads, archive layout and dependency handling with local fixtures.
- [Conda wrapper tests](./tests/test_conda_wrapper.py) exercise output ownership, library replacement, loaded-path checks and rollback with a fixture interpreter and stand-ins for bootstrap and compilation. They do not download a Conda environment.
- [Native preset tests](./tests/test_presets.py) perform real builds, including custom hook selections. A cold run fetches source inputs; missing development packages can trigger [APT or DNF installation](#system-dependencies). It requires the native toolchain, `pkg-config`, `ldd` and `readelf`. The tests relocate the package, run the CLI, and link and execute separate shared and static C clients. They verify registration, SQL results, warm offline reuse, and that a packaging failure leaves the published generation intact.

Pass `--build-root ./out-tests` to retain the native test cache and last build between runs.

## Summary

- Run `./sqlite_build.sh` for the CLI and C development libraries. Copy `out/package/.` to distribute the verified prefix with its relative symlinks intact.
- Use `./sqlite_build_conda.sh` for a Conda Python environment linked to the selected build.
- Verify the interface you will use: the CLI, a separately linked C client, or the target Python interpreter.
