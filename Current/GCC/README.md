# Building SQLite with GCC on Linux

This project provides a customizable SQLite build harness for Linux. [sqlite_build.sh](./sqlite_build.sh) uses Bash, GCC, GNU Make, and SQLite’s unmodified build system to produce a distribution comprising the command-line shell, shared and static libraries, public headers, and a relocatable pkg-config file.

**Feature highlights**

- **[Extended SQLite configuration](#presets-and-switches).** All presets include FTS5 full-text search, STAT4 query planner statistics, session support, and resumable bulk updates. The default configuration also enables ICU-based Unicode processing.
- **[Stock extension integration](#project-and-stock-extension-checks).** The harness incorporates 15 modules from SQLite’s `ext/misc` directory directly into the amalgamation (`sqlite3.c`). They include CSV, decimal arithmetic, regular expressions, and `generate_series`.
- **[Custom extension integration](#project-extension-hooks).** Four project hooks integrate ICUex, InfoSchema, PBLOB, and RegexpMatches into the amalgamation using the same source preparation and registration machinery. A fifth hook handles SQLite’s Vec1 extension separately. [Plain C hooks](#add-plain-c-and-local-headers) can also add a C API without registering a SQLite extension.
- **[Automatic extension initialization](#source-preparation-and-registration).** The harness adapts loadable extension entry points where necessary and generates a common dispatcher that initializes the selected extensions on every new database connection. Applications require no separate extension shared objects or explicit loading calls.
- **[Built-in vector search](#static-vec1-integration).** SQLite’s Vec1 extension is compiled separately and linked statically into the SQLite targets. On x86 and x86-64, the default build includes both scalar and AVX2 implementations, with runtime selection based on processor capabilities. Other targets default to scalar compilation.

[Build](#quick-start) · [Select extensions](#presets-and-extensions) · [Verify and deploy](#artifacts-and-verification) · [Recover a build](#recovery-and-reproducibility) · [Trace the build](#build-internals) · [Add a hook or run tests](#extending-and-testing-the-harness)

## Quick start

Provide Bash, GCC, GNU Make, binutils, `flock`, and standard GNU utilities. Downloads and extraction use `curl` and `unzip`. The native build requires no Python. The optional [Conda wrapper](#use-the-build-from-conda-python) installs and verifies the library in its own prefix.

For the harness’s extension tools, the driver uses system `tclsh` when available or builds SQLite’s bundled Jim. SQLite selects the interpreter for its own code generators independently, so its Makefile can use Jim even when `tclsh` is installed.

Choose a **dedicated, writable output root without spaces**. By default, it is `out/` beside the script, regardless of the caller’s directory. A relative `OUT_DIR` is resolved from the **caller’s** working directory.

> [!IMPORTANT]
> The driver automatically installs missing [development dependencies](#system-dependencies) on supported APT and DNF systems. For ordinary users, it runs package operations under `sudo`. APT refreshes its index before installation. The driver does not install the compiler toolchain.

Run these commands from the directory containing `sqlite_build.sh`. The default `full` preset enables ICU, the 15 `ext/misc` modules, and the five project hooks.

The examples pass `root` to `OUT_DIR` and reuse it for subsequent checks. If the harness path contains spaces, set `root` to an absolute path without spaces, such as `root=/work/sqlite/out`.

```bash
root=./out
OUT_DIR="$root" ./sqlite_build.sh
"$root/bin/sqlite3" -batch -init /dev/null :memory: "SELECT sqlite_compileoption_used('EXTRA_AUTOEXT') AS dispatcher;"
```

Expect `1`. This checks the dispatcher option. [Test individual registrations](#verification) separately.

### System dependencies

When ICU is selected, the harness probes `icu-i18n` and `icu-uc` with `pkg-config` and passes their flags directly to configure. SQLite and ICUex call both APIs. Specifying them explicitly also works on Fedora, where `icu-io` alone contributes only `-licuio`. When the `ext/misc` modules are selected, the harness probes `zlib` and checks that configure found its headers and library.

| Package manager | ICU | zlib | Provider of `pkg-config` if missing |
|---|---|---|---|
| APT | `libicu-dev` | `zlib1g-dev` | `pkg-config` |
| DNF | `libicu-devel` | `pkgconfig(zlib)` | `pkgconf-pkg-config` |

The helper installs only the missing packages from this table for the selected features, then probes again. Only package installation and the APT index refresh use `sudo` when the caller is an ordinary user. Other distributions can build with the required modules already installed. The `bare` and `bare-icu` presets leave optional zlib support to SQLite’s own detection. ICU and zlib runtime libraries are resolved by the system loader.

## Presets and extensions

Use `--preset` to select one of the four [build presets](#presets-and-switches). See [Project extension hooks](#project-extension-hooks) for the five hook scripts and [Static Vec1 integration](#static-vec1-integration) for the Vec1 adapter and GNU Make rules.

| Harness component | Files and roles |
|---|---|
| Core | [`sqlite_build.sh`](./sqlite_build.sh) configures and builds SQLite, runs smoke checks, and publishes the package. [`tool/build_root.sh`](./tool/build_root.sh) locks the output directory and checks for conflicting paths before claiming it. |
| [System dependencies](#system-dependencies) | [`tool/dependencies.sh`](./tool/dependencies.sh) checks for ICU and zlib when required and installs missing packages through APT or DNF. |
| [Downloads and extraction](#source-cache) | [`tool/sources.sh`](./tool/sources.sh) caches downloads, unpacks ZIP archives, and registers extension sources and Make fragments. |
| [Source preparation](#source-preparation-and-registration) | [`tool/patch_sqlite_misc_autoext.tcl`](./tool/patch_sqlite_misc_autoext.tcl) adapts initializers and generates the dispatcher. [`tool/bundle_staged.tcl`](./tool/bundle_staged.tcl) inlines local headers into the selected C sources. Both use [`tool/file_utils.tcl`](./tool/file_utils.tcl) for path checks and staged writes. |
| [Optional Conda wrapper](#use-the-build-from-conda-python) | [`sqlite_build_conda.sh`](./sqlite_build_conda.sh) runs the native build, installs the shared library in a local Conda prefix, and verifies it from Python. Bootstrap files are in [`tool/conda_env/`](./tool/conda_env/). |

### Presets and switches

| `--preset` | Upstream ICU | `ext/misc` modules | Project hooks | Required development packages beyond the toolchain |
|---|---|---|---|---|
| `bare` | Off | Off | Off | None |
| `bare-icu` | On | Off | Off | ICU |
| `bare-icu-ext` | On | On | Off | ICU, zlib |
| `full` (default) | On | On | On | ICU, zlib |

`./sqlite_build.sh --check-preset NAME` validates the name without starting a build. Environment switches accept `0` or `1` and override preset defaults.

| Variable | Effect |
|---|---|
| `USE_ICU` | Enable upstream SQLite ICU functions and ICU collations. |
| `SQLITE_EXTRA` | Integrate the 15 `ext/misc` modules. The compression and SQL archive modules require zlib. |
| `USE_EXTRAS` | Run the project hooks. Setting it to `0` skips all project downloads without disabling `ext/misc` modules. |
| `SQLITE_ENABLE_ENVIRON` | Enable [InfoSchema’s environment and binary path features](#project-extension-hooks). Defaults to `0` even in `full`. Only the enabled InfoSchema hook reads this switch. |

`bare` selects dependencies and extensions. It does not reset SQLite to upstream compile defaults. All presets enable session support, FTS3/4/5, RTree, GeoPoly, column metadata, DBPAGE, DBSTAT, and carray. The [base compile flags](./sqlite_build.sh) also enable RBU, API armor, and STAT4, disable double-quoted string literals (`SQLITE_DQS=0`), and enable foreign keys by default.

With `SQLITE_TRUSTED_SCHEMA=1`, `PRAGMA trusted_schema` returns `1` on a fresh library connection. The SQLite CLI sets its own connection to `OFF` during normal startup.

`CC` selects the compiler (default `gcc`), `CFLAGS` defaults to `-O2`, and `JOBS` sets Make parallelism. `CPPFLAGS` and `LDFLAGS` are passed through to configure.

### Project extension hooks

With all five hooks and the 15 `ext/misc` modules enabled, the dispatcher registers 16 SQLite-supplied extensions (including Vec1) and four external extensions.

Each shipped project hook defaults on when `USE_EXTRAS=1`. Set its individual switch to `0` to omit it. If you turn off a prerequisite, explicitly turn off the hook that requires it. The driver does not silently change your selection.

| Extension | Switch and staging hook | Source and compilation | Prerequisites |
|---|---|---|---|
| [ICUex](https://github.com/pchemguy/SQLiteICUex) | `SQLITE_ENABLE_ICUEX` via [`sqlite_ext_icuex.sh`](sqlite_ext_icuex.sh) | `icuex.c`, amalgamated | `USE_ICU=1`. |
| [InfoSchema](https://github.com/pchemguy/SQLiteInfoSchema) | `SQLITE_ENABLE_INFOSCHEMA` via [`sqlite_ext_infoschema.sh`](sqlite_ext_infoschema.sh) | `infoschema.c`, amalgamated | SQLite virtual tables and metadata APIs. No external library. |
| [PBLOB](https://github.com/pchemguy/SQLitePackedBlob) | `SQLITE_ENABLE_PBLOB` via [`sqlite_ext_pblob.sh`](sqlite_ext_pblob.sh) | `pblob.c` with FP16 headers, amalgamated | SQLite’s private JSON code and FP16 headers staged into `tsrc`. No FP16 library. |
| [RegexpMatches](https://github.com/pchemguy/SQLiteRegexpMatches) | `SQLITE_ENABLE_REGEXPMATCHES` via [`sqlite_ext_regexpmatches.sh`](sqlite_ext_regexpmatches.sh) | `regexpmatches.c`, amalgamated | SQLite’s private JSON code and stock `regexp.c` (`SQLITE_EXTRA=1`), earlier in the amalgamation. |
| [Vec1](https://sqlite.org/vec1.html) | `SQLITE_ENABLE_VEC1` via [`sqlite_ext_vec1.sh`](sqlite_ext_vec1.sh). If [`VEC1_AVX2`](#choose-a-vec1-mode) is undefined, the hook automatically sets it to `1` for x86 and x86-64 targets and `0` otherwise. | SQLite’s `ext/vec1/vec1.c`, [separate objects](#static-vec1-integration) | SQLite source ZIP containing Vec1. |

> [!WARNING]
> With `SQLITE_ENABLE_ENVIRON=1`, InfoSchema registers `infoschema_environ` as an innocuous virtual table. Stored views and triggers can read process environment variables even when `trusted_schema=OFF`. Those variables can contain credentials. Enable this feature only for workloads where that access is appropriate.

To enable both features explicitly and verify them without printing environment values, run the following commands. The query returns `1|1`. With the switch off, both interfaces are absent. The switch adds a compile definition to InfoSchema and leaves the dispatcher and extension inventory unchanged.

```bash
SQLITE_ENABLE_ENVIRON=1 ./sqlite_build.sh --preset full
./out/bin/sqlite3 -batch -init /dev/null :memory: \
    "SELECT EXISTS(SELECT 1 FROM pragma_module_list WHERE name='infoschema_environ'), length(infoschema_sqlite_path())>0"
```

See [project and stock extension checks](#project-and-stock-extension-checks) for the interfaces. Use separate output roots to keep variants available at the same time.

```bash
# Keep a bare distribution alongside the default one.
root=./out-bare
OUT_DIR="$root" ./sqlite_build.sh --preset bare

# Keep ICUex, InfoSchema, PBLOB and Vec1. Omit ext/misc and its dependent RegexpMatches hook.
root=./out-project
SQLITE_EXTRA=0 SQLITE_ENABLE_REGEXPMATCHES=0 OUT_DIR="$root" ./sqlite_build.sh --preset full
```

### Choose a Vec1 mode

The `full` preset enables the hook. `SQLITE_ENABLE_VEC1=0` disables just Vec1. `USE_EXTRAS=0` skips the entire project hook group. Set `VEC1_AVX2=1` to compile both scalar and AVX2 implementations or `VEC1_AVX2=0` to compile only the scalar implementation. With Vec1 enabled, `VEC1_AVX2` defaults to `1` for x86 and x86-64 compiler targets and `0` elsewhere. Both switches accept `0` or `1`. Selecting AVX2 explicitly on a non-x86 target fails during hook selection.

Choose one example. Each sets `root` in the current shell. If the harness path contains spaces, use a separate absolute path without spaces for each build. An inline `OUT_DIR` assignment by itself lasts only for the build command.

```bash
# Full distribution, dual implementation on x86 by default.
root=./out
OUT_DIR="$root" ./sqlite_build.sh --preset full

# Full distribution with scalar Vec1 only.
root=./out-scalar
VEC1_AVX2=0 OUT_DIR="$root" ./sqlite_build.sh --preset full

# Isolated Vec1 without ICU, ext/misc modules or external extensions.
root=./out-vec1
USE_EXTRAS=1 SQLITE_ENABLE_ICUEX=0 SQLITE_ENABLE_INFOSCHEMA=0 \
    SQLITE_ENABLE_PBLOB=0 SQLITE_ENABLE_REGEXPMATCHES=0 \
    OUT_DIR="$root" ./sqlite_build.sh --preset bare
```

Use baseline-safe `CFLAGS` for redistributable builds. Global `-march=native`, `-mavx2`, or `-mfma` may introduce instructions before runtime dispatch. The adapter rejects a baseline that already defines `__AVX2__`.

#### Verify Vec1

Keep `root` from the selected build. In a fresh shell, set it explicitly, for example, `root=./out-scalar`. These checks all inspect the same directory.

```bash
: "${root:?Set root to the distribution you built}"
"$root/bin/sqlite3" -batch -init /dev/null :memory: "SELECT vec1_info(),vec1_cos_distance(vec1_from_json('[1,0]'),vec1_from_json('[0,1]'));"
ar t "$root/lib/libsqlite3.a" | grep '^vec1-'
nm -g --defined-only "$root/lib/libsqlite3.a" | grep sqlite3Vec1Init
```

Expect distance `1.0` in either mode. The archive shows what was compiled. The CLI reports the implementation selected for this host.

| Mode | Vec1 archive members | Global initializers | Runtime |
|---|---|---|---|
| Dual | `vec1-dispatch.o`, `vec1-avx2.o` | `sqlite3Vec1Init` and `sqlite3Vec1InitAVX2` | AVX2 with FMA when usable, otherwise Scalar |
| Scalar only | `vec1-only.o` | `sqlite3Vec1Init` | Scalar |

The [native tests](#run-the-harness-tests) exercise a virtual table, inserted vector, and distance query on the CLI and separate static and shared clients. They also check disabled builds, archive members, and the InfoSchema inventory.

## Artifacts and verification

### Local outputs

The paths below are relative to the build harness when `OUT_DIR` is unset.

| Default path | Contents |
|---|---|
| `./out/bin/sqlite3` | Native SQLite CLI |
| `./out/lib/libsqlite3.so`, `./out/lib/libsqlite3.so.0` | Linker and runtime symlinks to `./out/lib/libsqlite3.so.<version>` |
| `./out/lib/libsqlite3.a` | Static SQLite library |
| `./out/include/sqlite3.h`, `./out/include/sqlite3ext.h`, `./out/include/sqlite3session.h` | SQLite public, extension, and session headers |
| `./out/lib/pkgconfig/sqlite3.pc` | Relocatable compiler and linker flags, including dependencies for static linking |
| `./out/cache/` | SQLite source ZIP, selected project C files, and the FP16 ZIP for PBLOB |
| `./out/sqlite/` | Extracted SQLite source tree |
| `./out/build/` | Configured build, staged sources in `./out/build/tsrc/`, and generated `./out/build/sqlite3.c` |
| `./out/build/build-inputs.txt` | Source digests, effective flags, compiler, and dependency information |

`./out/bin`, `./out/include`, and `./out/lib` point into `./out/package/`. To distribute a copy with the relative library symlinks intact, use a **new, empty directory** and the selected `root`. Copying over a previous distribution can leave obsolete files behind.

```bash
: "${root:?Set root to the distribution you built}"
mkdir ./dist && cp -a "$root/package/." ./dist/
```

### Link a C client

The CLI embeds the amalgamation. Use the small [C client](./tests/client.c) to exercise the packaged libraries. Keep the same `root` as in [mode selection](#choose-a-vec1-mode) or set it in a fresh shell, for example, `root=./out`. Run the following blocks in the same Bash session. The helper gives the selected `sqlite3.pc` priority for each pkg-config call without changing the shell’s search path.

```bash
prefix=$(realpath -- "${root:?Set root to the distribution you built}")
client_dir=$(mktemp -d)
sqlite_pc() {
    PKG_CONFIG_PATH="$prefix/lib/pkgconfig${PKG_CONFIG_PATH:+:$PKG_CONFIG_PATH}" pkg-config "$@" sqlite3
}
sqlite_pc --variable=pcfiledir
sqlite_pc --cflags > "$client_dir/cflags.rsp"
probe="SELECT sqlite_source_id(),sqlite_compileoption_used('EXTRA_AUTOEXT');"
```

Confirm that the printed pkg-config directory belongs to this distribution. GCC response files preserve the local compiler and linker flags.

#### Shared SQLite

The link-time search path and the runtime loader can select different SQLite installations. Keep the runtime paths needed by private dependencies such as ICU. If a path also exposes another SQLite, use a directory containing only the required dependencies. Inspect the **entire** `ldd` output, check for unresolved libraries, and verify that `libsqlite3.so.0` resolves to the selected file.

```bash
sqlite_pc --libs > "$client_dir/shared.rsp"
gcc @"$client_dir/cflags.rsp" ./tests/client.c -o "$client_dir/shared" \
    @"$client_dir/shared.rsp" "-Wl,-rpath,$prefix/lib"
check_shared_sqlite() {
    local deps loaded
    deps=$(ldd "$client_dir/shared") || return 1
    printf '%s\n' "$deps"
    loaded=$(awk '$1=="libsqlite3.so.0" {print $3}' <<< "$deps")
    if [[ $deps == *"not found"* || ! $loaded -ef "$prefix/lib/libsqlite3.so.0" ]]; then
        printf 'Check the shared dependencies and SQLite path (%s)\n' "$loaded" >&2
        return 1
    fi
    "$client_dir/shared" "$probe"
}
check_shared_sqlite
```

A missing dependency or unexpected SQLite path makes `check_shared_sqlite` return a nonzero status before the SQL probe. For an optional deployment check on a system where **all** dependencies are available without an override, run `env -u LD_LIBRARY_PATH ldd "$client_dir/shared"` and `env -u LD_LIBRARY_PATH "$client_dir/shared" "$probe"`. A missing ICU dependency at this step can prevent startup even when SQLite itself resolves correctly.

#### Static SQLite

`pkg-config --static` adds private dependencies but still lets the linker choose a shared SQLite library. Pass the archive explicitly and remove only the redundant `-lsqlite3` token. Keep the same runtime environment and SQL as for the shared client.

```bash
sqlite_pc --static --libs | sed -E 's/(^|[[:space:]])-lsqlite3([[:space:]]|$)/\1\2/' > "$client_dir/private.rsp"
gcc @"$client_dir/cflags.rsp" ./tests/client.c -o "$client_dir/static" \
    "$prefix/lib/libsqlite3.a" @"$client_dir/private.rsp"
readelf -d "$client_dir/static" | grep NEEDED
"$client_dir/static" "$probe"
```

Expect no `NEEDED` entry for `libsqlite3.so.0`. ICU, zlib, and other dependencies can still be shared. Compare the source ID and dispatcher flag from both clients, then run the [functional probes](#project-and-stock-extension-checks) for the features you use. If compiling `sqlite3.c` directly, keep the [matching definitions and objects](#recompiling-the-amalgamation).

### Verification

Successful publication means the staged CLI reported the expected SQLite version and passed the selected hooks’ smoke queries. The CLI embeds the amalgamation, so it does not by itself verify how a separate application links or which shared library Python loaded.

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

#### Project and stock extension checks

Run the functional probe for each enabled extension. In the table, `name/n` denotes a function with `n` arguments. Both InfoSchema queries assume automatic activation, the default `information_schema` attachment name, and the default view suffix.

| Extension | Registration on a fresh connection | Functional SQL probe | Expected value |
|---|---|---|---|
| ICUex | `UTF_CI`, `UTF_CI_AI`, `str_casefold/1`, `str_normalize/2` | `SELECT str_casefold('ABC');` | `abc` |
| InfoSchema | Helper modules include `infoschema_functions`, `infoschema_stats`, and `infoschema_tables` | `SELECT name FROM information_schema.functions WHERE builtin = 1 AND name = 'abs' AND narg = 1;` | `abs` |
| PBLOB | `pblob_pack/1`, `pblob_pack/2`, `pblob_unpack/1` | `SELECT typeof(pblob_pack('[1,2]'));` | `blob` |
| RegexpMatches | `regexp_matches/2`, `regexpi_matches/2` | `SELECT regexp_matches('[0-9]+', 'a12b3');` | `["12","3"]` |
| [Vec1](#verify-vec1) | `vec1` module and `vec1_info/0` | `SELECT vec1_cos_distance(vec1_from_json('[1,0]'),vec1_from_json('[0,1]'));` | `1.0` |

Use `sqlite_compileoption_used('EXTRA_AUTOEXT')` to check the dispatcher option. With InfoSchema enabled, `SELECT name FROM information_schema.autoexts;` lists the configured extensions and selected SQLite built-ins. The full preset includes `icuex`, `infoschema`, `pblob`, `regexpmatches`, and `vec1` alongside the 15 `ext/misc` entries. Use the functional probes above to verify registration on the connection. GCC presets leave process environment access and binary path reporting disabled.

For absence checks, query the matching registry (`pragma_function_list`, `pragma_collation_list`, or `pragma_module_list`) with exact names. An omitted registration returns no rows. Use a [library connection](#link-a-c-client) for the `ext/misc` checks below. The shell registers some modules itself, including Series and Decimal, even in a bare build.

| `ext/misc` source(s) | Availability checked on a fresh library connection |
|---|---|
| `compress`, `decimal`, `noop`, `regexp`, `remember`, `rot13`, `sha1`, `shathree`, `sqlar`, `uuid` | `compress`, `decimal`, `noop`, `regexpi`, `remember`, `rot13`, `sha1`, `sha3`, `sqlar_compress`, `uuid` |
| `csv`, `fuzzer`, `prefixes`, `series` | Virtual-table modules `csv`, `fuzzer`, `prefixes`, `generate_series` |
| `uint` | Collation `uint` |

### Use the build from Conda Python

Run the wrapper from Bash with a dedicated, writable, whitespace-free output path. The bundled bootstrap supports glibc-based x86-64 and AArch64 Linux. No prior activation is required. The wrapper targets `$OUT_DIR/conda` (default `./out/conda`) regardless of the active Conda prefix. To use another prefix, follow the [manual replacement procedure](#use-a-different-existing-conda-environment).

The native driver does not install into Conda. The [wrapper](./sqlite_build_conda.sh) rebuilds the chosen preset and installs the resulting shared library into its local Conda prefix. These examples use the same root for both the build and its Python.

```bash
root=./out
OUT_DIR="$root" ./sqlite_build_conda.sh --preset full
```

On first setup, the wrapper stages the [bootstrap script](./tool/conda_env/Anaconda.sh) and the [base](./tool/conda_env/Anaconda_bootstrap.yml) and [project](./tool/conda_env/Anaconda.yml) manifests beside the target prefix. The bootstrap uses Micromamba to create the environment and writes `./out/conda_activate.sh`. Later runs reuse the prefix when its Python is executable and no interrupted setup is pending.

On a rebuild, the wrapper removes the managed `out/bin` link and `out/build` directory, retaining sources and downloads. It refuses to claim an unmarked output root containing any of its managed build or package paths. The native driver uses the compiler and pkg-config search paths of the **calling shell**. The wrapper does not activate the target prefix to select ICU or zlib. It installs **only SQLite**. Its shared dependencies must be available to the loader used by the target Python.

After the native package is published, the wrapper replaces the real file behind `out/conda/lib/libsqlite3.so.0` by rename, preserving the prefix symlinks and Conda package-cache hardlinks. The installed filename can still carry Conda’s version. It starts the prefix’s Python in isolated mode, opens a connection, checks `/proc/self/maps`, and compares the loaded library byte for byte with `out/lib/libsqlite3.so.0`. It prints the interpreter, loaded path, SQLite version, and source ID. If verification fails, it restores the **previous library in the Conda prefix**. `out/package` still points to the newly built distribution.

#### Run Python and check the extensions

Run the following with the interpreter from the selected prefix. The example assumes the full build. For a build without Vec1, omit the distance query.

```bash
"$root/conda/bin/python" -I - <<'PY'
import sqlite3
from contextlib import closing

with closing(sqlite3.connect(":memory:")) as db:
    print(db.execute("SELECT sqlite_compileoption_used('EXTRA_AUTOEXT')").fetchone()[0])
    print(db.execute("SELECT vec1_cos_distance(vec1_from_json(?),vec1_from_json(?))",
                     ("[1,0]", "[0,1]")).fetchone()[0])
PY
```

Expect `1` for the dispatcher and `1.0` for the [Vec1 distance probe](#project-and-stock-extension-checks) on a full build. The dispatcher flag alone cannot establish that Vec1 registered. An unmodified `bare` build reports `0` for the dispatcher. The other functional probes also work with `db.execute()`.

For interactive use, source the activation script if bootstrap created it.

```bash
source "$root/conda_activate.sh"
python -c 'import sqlite3, sys; print(sys.executable, sqlite3.sqlite_version)'
conda deactivate
```

When the wrapper reuses a prefix with an executable Python, it does not regenerate a missing activation script. Invoke `$root/conda/bin/python` directly in that case.

#### Switch presets or keep separate environments

Rerun the wrapper with another `--preset` to replace SQLite in that prefix, then start a fresh Python process. If a Conda package update reinstalls its own library, rerun the wrapper. To keep two environments, use distinct output roots.

```bash
root=./out-bare
OUT_DIR="$root" ./sqlite_build_conda.sh --preset bare
"$root/conda/bin/python" -c 'import sqlite3; print(sqlite3.sqlite_version)'
```

#### Use a different existing Conda environment

The wrapper installs only into its own prefix. For a manual installation, match the target Python’s architecture and SQLite ABI. Use `ldd "$root/lib/libsqlite3.so.0"` to identify shared dependencies. Place any missing `.so` files in a directory the target loader searches. Copying them beside SQLite works only if the loader searches that directory.

In the active environment, `lib/libsqlite3.so.0` usually points to a versioned file. Locate it with `realpath "$CONDA_PREFIX/lib/libsqlite3.so.0"` and confirm the resolved path is inside that environment’s `lib` directory.

With processes using the environment closed, rename the real file to an unused backup name and install the contents of `"$root/lib/libsqlite3.so.0"` at the original real path. Leave the symlinks in place and do not overwrite a package-cache hardlink in place. Start the target prefix’s Python, import `sqlite3`, and run a [functional check](#verification) for the selected build. If the replacement fails, move it aside and restore the backup. Rebuilding Python is normally unnecessary.

## Recovery and reproducibility

### Source cache

The [source helpers](./tool/sources.sh) reuse a nonempty regular file in `out/cache/` without a network request. On a miss, the download must complete with final HTTP status `200`, a declared media type other than `text/html`, and a nonempty payload. This checks headers and transfer success, not the payload’s contents. ZIP extraction separately checks for one source root with the expected files.

| Input | Cached location under `out/cache/` | Source |
|---|---|---|
| SQLite | `sqlite.zip` | SQLite source snapshot |
| Project C sources | `<repository>/src/<name>.c` | Selected extension repositories’ `main` branches |
| FP16 headers | `fp16_master.zip` | FP16’s `master` branch, when required by a hook |

To refresh an input, move its cached file aside and rebuild. The manifest in `out/build/build-inputs.txt` records input roles, owners, ordered source paths, compiler definitions and digests of registered source files and local headers. A change confined to one header or a hook definition triggers reconfiguration. It provides neither a trusted upstream checksum nor a version pin. To reproduce a configuration, retain the input files and manifest together with the toolchain and dependency versions.

### Recover or switch builds

The [build-root helper](./tool/build_root.sh) locks the output root so only one build can use it at a time. It refuses to claim a directory that contains managed output paths but lacks the `.sqlite-gcc-root` marker.

| Situation | What happens and what to do |
|---|---|
| A recorded input changes | A different SQLite ZIP digest triggers re-extraction. The driver compares the new [manifest](#source-cache) with `build/build-inputs.txt`. If the recorded sources, hooks, flags, compiler, or dependency information differ, it recreates the build directory and runs configure. |
| Source preparation fails | The driver clears `tsrc/.extensions-ready` before copying inputs. It removes the old `misc_ext_init.c` before generating a new dispatcher. Individual [Tcl writes](#shared-tcl-file-handling) protect files still present when the write starts. The working tree can be incomplete. Fix the cause and rerun the same build. |
| Staged sources are missing or out of date | The driver restages selected extensions if the `tsrc/.extensions-ready` stamp is missing, `.target_source` is newer than the stamp, or an amalgamated or static input, declared header, required FP16 header or selected dispatcher is missing or empty. On a cache hit, it validates the [staged paths](#source-preparation-and-registration) before reusing the sources and skipping the callbacks. See [Adding a hook](#adding-a-hook) for tracking local headers and other inputs. |
| A staged path or ownership check fails | Inspect the named entry and `tsrc/.extension-sources`. Correct the hook or select a fresh, dedicated `OUT_DIR`. SQLite recreates the target tree when its `.target_source` rule runs. Never edit the ownership record to authorize overwriting an existing source. |
| Compilation, packaging, or a smoke check fails before publication | The previous `package` generation stays selected. Successful [publication](#build-workflow) prunes older generations. [Copy the distribution](#local-outputs) before rebuilding if you need it later. |
| Conda verification fails after publication | The wrapper restores the previous Conda library. The native package still points to the new build. See [Conda installation](#use-the-build-from-conda-python). |

Use distinct `OUT_DIR` values to keep multiple builds. To reset the selected root, run `OUT_DIR="${root:?Set root first}" ./sqlite_build.sh clean` after confirming `root`. This removes managed source, build, and package outputs while preserving the download cache and any Conda prefix. For the default root, the command is `./sqlite_build.sh clean`.

## Build internals

### Build workflow

The stages below follow the `main` function in [sqlite_build.sh](./sqlite_build.sh). The driver owns the `ext/misc` module list and build settings. Project-specific filenames and SQL checks belong to the hooks.

| Stage | Driver procedures and result |
|---|---|
| 1. [Configuration and workspace](#presets-and-switches) | `select_preset` sets the defaults for ICU, `ext/misc`, and project hooks. The driver resolves paths, locks the output root, applies the build settings, loads the helpers, and creates a private workspace. |
| 2. [Extension registration](#project-extension-hooks) | `collect_extensions` registers selected `ext/misc` modules first. Each project hook checks its switch before registering sources, macros, optional callbacks, and smoke queries. [Static hooks](#static-extension-hooks) also select objects and register Make fragments and arguments. The driver validates basenames and guards before downloads. |
| 3. [Dependencies](#system-dependencies) and [sources](#source-cache) | `ensure_dependencies` checks the required development packages. The driver reuses the cached SQLite ZIP or downloads it from `https://sqlite.org/src/zip/sqlite.zip`. It extracts SQLite if needed, then fetches the files queued by the hooks. |
| 4. Build configuration | The driver sets the compiler options, finalizes the extension list, and records the build inputs. `configure_sqlite_if_needed` runs configure for a new build or when [recorded inputs change](#recover-or-switch-builds). |
| 5. [Source preparation](#source-preparation-and-registration) | `prepare_target_sources` runs `make .target_source`. When the selected extensions need staging, the driver copies inputs, runs the registered callbacks, generates a dispatcher for registered extensions and expands local `#include` directives in guarded and plain C sources. |
| 6. [Compilation and linkage](#gnu-make-and-linkage) | `compile_sqlite` passes `EXTRA_SRC` and the registered fragments to GNU Make. Each fragment adds object prerequisites and link inputs to the static archive, shared library, and CLI. The [Vec1 fragment](#vec1-compilation-rules) defines three object recipes and builds only the selected objects. |
| 7. [Verification and publication](#verification) | `stage_package` assembles the distribution. If `verify_package` succeeds, `publish_package` makes the new build available under the output root. |

The driver stages the CLI, libraries, headers, and pkg-config file in a private directory. It verifies the CLI version and runs the registered smoke queries. Once these checks pass, it creates or validates the public `bin`, `include`, and `lib` links through `package`. It then moves the staged prefix into `.packages` and atomically switches all three paths by renaming the new `package` link into place. See [recovery](#recover-or-switch-builds) for what survives a failed build.

### Source preparation and registration

On every build, the driver checks that the staging root is not a symbolic link before running `make .target_source`. If no guarded, static or plain sources are selected, source preparation ends here.

In a freshly generated target tree, SQLite owns the existing names. The harness reserves the selected basenames, roles, owners, original input paths and guard suffixes in `tsrc/.extension-sources` before the first copy. Retries must match the record. This lets an interrupted stage resume without treating a core file as an extension.

The driver checks the [readiness stamp and staged files](#recover-or-switch-builds) to determine whether the selected extensions need staging. On a cache hit, the driver checks that all selected sources, declared headers and any required dispatcher are regular files with private inodes. It reuses them without running preparation callbacks or Tcl tools.

When restaging is required, the driver clears the readiness stamp and copies the amalgamated inputs to a fresh directory under `tsrc`. It moves each file into place only after all copies succeed. Replacing a file this way preserves the contents of any other hard links to the old inode. Static callbacks may write in place, so their destinations must already be private if present. The driver checks for source links and dispatcher aliases before copying and again after callbacks.

The driver then selects the Tcl interpreter and runs the registered preparation callbacks. If Vec1 is enabled, `stage_vec1` calls the [Vec1 adapter](#vec1-staging-and-dispatch) to stage its source. When registrations exist, the initializer patcher generates the dispatcher in one pass over guarded and separately compiled sources. Plain-only builds still copy and bundle their inputs, skipping dispatcher generation and guard checks. The driver verifies the [expected guards](#initializer-names-and-collisions) before [bundling local includes](#shared-tcl-file-handling) in any amalgamated sources. It publishes the readiness stamp only after all required steps succeed.

When PBLOB is enabled, the driver reserves `fp16.h` and the `fp16` directory together and records the hook and archive path in `tsrc/.extension-sources`. A conflicting `add_header` fails in either hook order. The [PBLOB callback](./sqlite_ext_pblob.sh) unpacks FP16 in a private workspace, rejects linked destinations and verifies the reservation again before installation.

The callback replaces both entries by rename, preserving the contents of other hard links. It keeps the previous directory until the public header is in place. If either install fails, it restores the previous directory or removes the newly installed tree on a first attempt. A failed restore reports the backup location. The same configuration can retry without a readiness stamp.

| Order | What determines it | Effect |
|---|---|---|
| Source order in `sqlite3.c` | `EXTRA_SRC` lists `ext/misc` sources, then `tsrc/misc_ext_init.c` when needed, guarded project sources and finally plain C sources. | Plain C alone needs no dispatcher. Local headers and separate implementations stay outside `EXTRA_SRC`. |
| Object order at link time | The [Make fragments](#gnu-make-and-linkage) append objects in hook registration order. | Each hook controls the order of its own objects. |
| Initialization order on each connection | The patcher sorts by initializer stem (`Alpha` in `sqlite3AlphaInit`). | `SQLITE_EXTRA_AUTOEXT=sqlite3ExtraAutoExtInit` makes SQLite call the dispatcher, which runs enabled initializers in that order and stops at the first error. Hook filenames do not determine this order. |

The generated dispatcher defines `SQLITE_AUTOEXT_LIST`. Each defined `SQLITE_ENABLE_*` guard contributes a quoted lowercase name and a trailing comma. [InfoSchema](https://github.com/pchemguy/SQLiteInfoSchema#autoexts-optional) adds its selected SQLite built-ins and the array brackets, then reads the list with `json_each()`.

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

Each source needs a unique initializer and guard. Only one source can export `sqlite3_extension_init`. Renaming the file leaves the C symbol unchanged. Give each loader a distinct entry point or supply a dedicated adapter such as [Vec1’s](./tool/patch_sqlite_vec1.tcl). The dispatcher reserves `sqlite3ExtraAutoExtInit`.

Register the matching suffix through `add_source` for an amalgamated source. For separately compiled sources, append the suffixes to `macros` and the basenames to `separate_names` in the same order. Each guard must be unique. The driver passes the expected pairs to the patcher with `--expect-guards GUARD FILE ...`. The patcher compares each guard with the one derived from that file’s initializer before installing any edits. For `sqlite3_demo_init`, pass `DEMO`. The driver adds `-DSQLITE_ENABLE_DEMO` and checks for the guard in the dispatcher. The patcher emits `#ifdef` tests. Defining a guard to `0` still includes the call. Disabling a hook through its switch omits the definition.

A retry is valid only when the staged path, symbol and guard all match. The patcher checks the current group against itself and any existing registrations. The driver [regenerates the dispatcher](#recover-or-switch-builds) in one pass when staging is required. Correct any conflicting names or guards in the sources and hooks, then rerun the driver. A change to recorded inputs triggers reconfiguration automatically.

### Shared Tcl file handling

The Vec1 adapter, initializer patcher, and include bundler load [`file_utils.tcl`](./tool/file_utils.tcl) from their own script directory. Keep these scripts and the [staging entry point](./tool/bundle_staged.tcl) together. The adapter takes explicit input and output paths. Run the other two tools from `tsrc`. The patcher writes `misc_ext_init.c` in its working directory, and the bundler expects bare target filenames.

Run the patcher on regular files staged in `tsrc`. Quote an existing filename containing spaces. In filename-only mode, an argument that does not identify an existing file can hold a space-separated list of simple filenames. In paired mode, each filename is literal. For example, `--expect-guards DEMO demo.c` checks that the initializer in `demo.c` requires `SQLITE_ENABLE_DEMO`. Supply the suffix `DEMO` without the prefix. The patcher identifies an input by its staged path, so identical registrations at the same path count as retries.

The patcher rejects an empty input list, missing files, symbolic links in the final path component, unsupported or ambiguous definitions, and conflicting registrations before installing any replacement in that invocation. Earlier copies, preparation callbacks and the driver’s removal of the previous dispatcher are outside that guarantee.

Before importing earlier registrations, the patcher rejects a linked or nonregular `misc_ext_init.c`. It checks the entire generated dispatcher against its declarations, including the guarded calls and `SQLITE_AUTOEXT_LIST`. It also accepts a file consisting solely of complete untagged guarded declarations. An untagged declaration has no known owner and cannot establish a safe retry. If validation fails, regenerate the dispatcher from the selected sources.

The bundler resolves quoted and angle-bracket includes from `tsrc` at every depth. It checks the whole graph for cycles before changing files. Both graph walks use Tcl arrays to keep deep include chains off Jim’s call stack. The harness expands dependencies in memory and rewrites only the selected C roots. Declared headers, SQLite headers and other hooks’ files keep their original bytes. Calling `bundle_extra_src.tcl` directly with bare filenames retains its standalone behavior of rewriting changed dependencies before their parents. Bare `sqlite3.h` and `sqlite3ext.h` become comments. Ordinary nonlocal includes remain for the compiler.

An embedded header with `#pragma once` gets a guard derived from its normalized path relative to `tsrc`. The definition appears at the pragma site. If the first include is inside `#if 0`, the next active include still supplies the definition. Independent source groups use the same guard for the same header. The header itself retains its pragma, and conventional include guards remain intact.

The scripts work with system Tcl 8.6 or SQLite’s bootstrap Jim and require no native `pid` command. The GCC manifest hashes `tool/*.tcl`, so changing the helper invalidates a cached configuration.

The adapter compares complete normalized paths when the destination exists. On Linux, it preserves case and rejects a symlink back to the upstream file. The normalized-path comparison alone cannot identify distinct hard links. The [driver](#source-preparation-and-registration) separately checks the link count before invoking a static callback. A clean build skips normalization of a missing output because Unix Jim requires the path to exist.

Each Tcl writer reserves a numbered sibling such as `vec1.c.0.tmp` with exclusive creation, skips occupied names, and flushes and closes the staged output before installation. Linux uses a same-directory rename. Recovery applies to each file individually. A failed write preserves the previous file and leaves earlier replacements in place. The identical [MSVC helper](../MSVC/tool/file_utils.tcl) retains a backup during Windows Jim replacements to handle deletion before rename. The [driver’s staging and publication steps](#recover-or-switch-builds) have separate recovery rules.

### Static extension hooks

A static hook selects separately compiled objects for the SQLite archive, shared library, and CLI. Use one when a source needs its own compiler flags or several implementations. Its Make fragment supplies the object recipes, prerequisites, and link inputs. The driver needs no extension-specific logic.

| Hook input | Role |
|---|---|
| `macros` | Register the initializer guard suffix. For `VEC1`, the driver passes `-DSQLITE_ENABLE_VEC1` and checks for `#ifdef SQLITE_ENABLE_VEC1` in the dispatcher. |
| `separate_names` | List staged C basenames for the initializer scan and readiness check. The driver omits these sources from `EXTRA_SRC`. |
| `prepare_steps` | Register callbacks to run after `.target_source` when the extensions need staging. |
| `hook_inputs` | List additional input files for the driver to hash in the build manifest. |
| `add_static_rules FRAGMENT [NAME=value ...]` | Append `-f FRAGMENT` and any Make variable assignments to `make_extensions`. Record the fragment in `hook_inputs` for hashing. |

The [registration helper](./tool/sources.sh) preserves hook order and argument boundaries. Quote each assignment so the shell passes a list such as `"ALPHA_OBJS=alpha.o extra.o"` as one argument. The driver records the ordered arguments and the fragment digests in `build-inputs.txt`. Changing the selection or a registered fragment triggers [reconfiguration](#recover-or-switch-builds).

A nonempty `macros` array tells the driver to include the dispatcher. With only static hooks, `EXTRA_SRC` contains only `tsrc/misc_ext_init.c`. If a plain C hook is also enabled, its source follows the dispatcher. With no static hooks enabled, the final Make invocation reads only SQLite’s configured Makefile and the files it includes.

#### Resulting build pipeline

```mermaid
flowchart TD
    A["sqlite_build.sh"] --> B["Discover project hooks"]
    A -->|"ext/misc modules"| C["Guarded sources"]
    B --> C
    B -->|"Plain C"| R["plain_names"]
    R -->|"Append last"| E
    B --> D["Static extension hooks"]
    C --> E["EXTRA_SRC"]
    C -->|"Initializer guards"| H["Generate dispatcher"]
    D -->|"Initializer guards"| H
    H --> E
    D -->|"Fragments and assignments"| G["make_extensions"]
    G --> K["Extension Make fragments"]
    I["Configured SQLite Makefile"] -->|"Target names and flags"| K
    I --> L["Generate sqlite3.c"]
    E --> L
    K -->|"Prerequisites and recipes"| M["Compile selected objects"]
    L --> N["Compile sqlite3.o"]
    N --> P["Static and shared libraries"]
    M -->|"LIBOBJ"| P
    L --> Q["CLI with shell.c"]
    M -->|"T.link"| Q
```

GNU Make reads the configured `Makefile` first, then the registered fragments in hook order. Each fragment can therefore use SQLite’s target names and compiler settings.

#### GNU Make and linkage

GNU Make has already expanded SQLite’s prerequisite lists by the time it reads an extension fragment. Each fragment must therefore list its objects as prerequisites of `libsqlite3.a`, `libsqlite3.so`, and `sqlite3`. This lets `make -j` compile the objects before running any recipe that consumes them.

SQLite’s recipes expand their variables later, when Make runs the commands. Each fragment appends its objects to two [target-specific variables](https://www.gnu.org/software/make/manual/html_node/Target_002dspecific.html).

| Targets | Assignment | Effect |
|---|---|---|
| `$(libsqlite3.LIB)` and `$(libsqlite3.DLL)` | `private LIBOBJ += ...` | Append the extension objects after `sqlite3.o` in the archive and shared library. |
| `sqlite3$(T.exe)` | `private T.link += ...` | Supply the objects to the CLI link command. The shell compiles `shell.c` and `sqlite3.c` directly. |

The [`private` modifier](https://www.gnu.org/software/make/manual/html_node/Suppressing-Inheritance.html) keeps these additions out of prerequisite recipes. Using `+=` preserves earlier hooks’ inputs in registration order. For example, enabling [`alpha`](#add-an-independently-compiled-extension) alongside dual Vec1 adds `alpha.o vec1-dispatch.o vec1-avx2.o` to each target.

#### Recompiling the amalgamation

The packaged CLI, shared library, and static archive already contain the selected implementations. Prefer the [packaged libraries](#link-a-c-client). For a custom build from `sqlite3.c`, reproduce the effective compiler flags in the build log and `"$root/build/build-inputs.txt"`. Preserve `SQLITE_EXTRA_AUTOEXT=sqlite3ExtraAutoExtInit` and every selected initializer guard, including `SQLITE_ENABLE_VEC1` for Vec1. Link the matching separate objects and dependencies. Omitting a definition can leave a successfully linked library without registration. Run a [functional query](#project-and-stock-extension-checks) on a fresh connection.

## Extending and testing the harness

### Adding a hook

To add a hook, place `sqlite_ext_<name>.sh` beside the driver. With `USE_EXTRAS=1`, the driver **sources every matching file** in filename order after registering the `ext/misc` modules. Each hook owns its switch, defaults, and prerequisites. No driver edit is needed. Use a conditional or `return 0` to skip a disabled hook. Avoid `exit 0` because the hook runs in the driver’s shell.

Choose a unique basename for each C source and local header. For registered extensions, check the [initializer and guard](#initializer-names-and-collisions). All staged files share `tsrc`. Avoid names already used by SQLite, such as `main.c`. The driver rejects duplicate extension names and reserves `misc_ext_init.c`, `.extension-sources` and `.extensions-ready`. PBLOB also reserves `fp16.h` and the `fp16` subtree when selected. The [staging checks](#source-preparation-and-registration) also protect SQLite-owned names. Spaces in a source basename survive the handoff to Make. The output root must still be space-free.

Use the following registrations as needed.

- Register extra downloads with `register_download URL CACHE_PATH`. Include header archives in `header_archives` to track changes. Downloads start after all hooks have registered.
- Register preparation callbacks in `prepare_steps` alongside a source registration. The driver rejects a callback with no source in its hook. Use `add_header` for local headers to stage and hash. Use `hook_inputs` to hash additional files such as inputs to a custom adapter.
- Append compiler definitions such as `hook_defines+=(-DDEMO_TEST)` during registration. The driver applies them after setting defaults. Reserve `macros` for initializer guards.
- Append a SQL query returning `1` to `smoke_tests` to verify the extension before publication.

#### Add an amalgamated extension

Use `project_source REPOSITORY BASENAME MACRO` to fetch `src/BASENAME.c` from the `main` branch of `pchemguy/REPOSITORY`. Use `add_source PATH MACRO` for a local source.

For a local `demo.c` defining `int sqlite3DemoInit(sqlite3 *db)`, put this line in `sqlite_ext_demo.sh`.

```bash
add_source "$base/demo.c" DEMO
```

Pass the initializer guard suffix `DEMO` as the second argument. The patcher derives `SQLITE_ENABLE_DEMO` from `sqlite3DemoInit`, and the driver checks for that guard in the generated dispatcher.

#### Add plain C and local headers

For a module that exports only a C API, use `add_plain_source PATH`. Supply each local dependency with `add_header PATH` in the same hook. Guarded and plain sources must have a `.c` suffix. Include fragments may use `.h`, `.inc` or another non-C suffix.

For example, put these declarations in `sqlite_ext_helper.sh` if `src/helper.c` includes `"helper.h"` and that header includes `"constants.inc"`.

```bash
add_plain_source "$base/src/helper.c"
add_header "$base/src/helper.h"
add_header "$base/src/constants.inc"
hook_defines+=(-DHELPER_TEST)
```

Use the staged basenames in literal quoted or angle-bracket includes, even when the inputs live in a subdirectory. The driver copies all inputs before bundling. [The header check](./tool/bundle_staged.tcl) verifies that every declared header is reachable from an amalgamated C root before the bundler writes any source. Keep compiler-supplied headers undeclared. A header does not need a separate entry in `hook_inputs`.

With only this hook, `EXTRA_SRC` is `tsrc/helper.c`. No guard, dispatcher or inventory entry is generated. For a mixed group, add `add_source "$base/src/demo.c" DEMO` to the example. The final order is `tsrc/misc_ext_init.c`, `tsrc/demo.c`, `tsrc/helper.c`, even when `helper.c` was declared first. Include a declaration in `demo.c` before calling a function defined later in `helper.c`.

Test the plain function through a C client linked to each packaged library. A CLI query checks SQL registration only. The installed include directory still contains SQLite’s public headers. Supply your own public C headers to downstream clients separately.

#### Add an independently compiled extension

For a local `alpha.c` that includes `sqlite3.h` and defines `int sqlite3AlphaInit(sqlite3 *db)`, put this hook in `sqlite_ext_alpha.sh` beside the driver. It registers the [static hook inputs](#static-extension-hooks) during discovery. When staging is needed, `stage_alpha` copies the source into `tsrc`.

```bash
stage_alpha() {
    cp -- "$base/alpha.c" "$tsrc/"
}

: "${SQLITE_ENABLE_ALPHA=1}"
validate_switches SQLITE_ENABLE_ALPHA
if (( SQLITE_ENABLE_ALPHA )); then
    macros+=(ALPHA)
    separate_names+=(alpha.c)
    prepare_steps+=(stage_alpha)
    hook_inputs+=("$base/alpha.c")
    add_static_rules "$base/tool/alpha.mk" "ALPHA_OBJS=alpha.o"
fi
```

Create `tool/alpha.mk` with the [prerequisites and link inputs](#gnu-make-and-linkage) for all three targets, followed by the object recipe. Use unique object names and extension-specific Make variables so hooks can coexist. Start the recipe with a tab.

```makefile
$(libsqlite3.LIB) $(libsqlite3.DLL) sqlite3$(T.exe): $(ALPHA_OBJS)
$(libsqlite3.LIB) $(libsqlite3.DLL): private LIBOBJ += $(ALPHA_OBJS)
sqlite3$(T.exe): private T.link += $(ALPHA_OBJS)

alpha.o: tsrc/alpha.c sqlite3.h
	$(T.compile) -I. -fPIC -DSQLITE_CORE -c $< -o $@
```

### Static Vec1 integration

#### Implementation and MSVC comparison

The GCC and [MSVC](../MSVC/README.md#static-vec1-integration) harnesses build [Vec1](https://sqlite.org/vec1.html) from `ext/vec1/vec1.c` in SQLite’s source ZIP. A single x86 binary can contain both scalar and AVX2 implementations. Vec1 requires no separate download, loadable module, Python build step, or additional service.

| Decision | GCC | MSVC |
|---|---|---|
| Select objects | [sqlite_build.sh](./sqlite_build.sh) sources [sqlite_ext_vec1.sh](./sqlite_ext_vec1.sh), which passes `VEC1_OBJS` as a Make assignment. | `sqlite_msbuild.bat` calls [sqlite_ext_vec1.bat](../MSVC/sqlite_ext_vec1.bat), which sets `VEC1_OBJS` in the environment. |
| Adapt the source | [patch_sqlite_vec1.tcl](./tool/patch_sqlite_vec1.tcl) runs under system Tcl or SQLite’s Jim. | The same adapter runs under `jimsh0.exe`. |
| Load the fragment | `add_static_rules` registers `-f` and the assignment. GNU Make reads [vec1.mk](./tool/vec1.mk) after the configured `Makefile`. | `STATIC_RULES` supplies `/f` for [vec1.msc](../MSVC/tool/vec1.msc) after `Makefile.msc`. |
| Declare prerequisites | `vec1.mk` adds `$(VEC1_OBJS)` to the archive, shared library, and CLI prerequisites. | `vec1.msc` adds `$(VEC1_OBJS)` to the archive, DLL, and shell prerequisites. |
| Supply link inputs | The fragment appends the objects to `LIBOBJ` for the libraries and `T.link` for the CLI. | The hook appends `%VEC1_OBJS%` to the inherited `TLIBS`. |
| Select the optimized path | GCC’s CPU feature checks must report both AVX2 and FMA. | CPUID must report AVX2 and FMA. The baseline also checks AVX, OSXSAVE, and Windows support for saving XMM/YMM state. |

#### Vec1 staging and dispatch

The hook resolves the [mode](#choose-a-vec1-mode) before Make runs. It adds `VEC1` to `macros`, `vec1.c` to `separate_names`, and `stage_vec1` to `prepare_steps`. The manifest tracks the original C file, hook, Tcl tools, Make fragment, and ordered object list.

When the extensions [need staging](#recover-or-switch-builds), `stage_vec1` runs the adapter on the original `ext/vec1/vec1.c` after `make .target_source`. The adapter checks the expected initializer and CPU detection code before replacing `build/tsrc/vec1.c`. An unsupported snapshot stops preparation before publication.

The adapter replaces the loadable and global registration block with one baseline `sqlite3Vec1Init(sqlite3*)`. The [generic patcher](#source-preparation-and-registration) emits one guarded call to that initializer and one `SQLITE_AUTOEXT_LIST` entry. The driver passes `-DSQLITE_ENABLE_VEC1` and `-DSQLITE_EXTRA_AUTOEXT=sqlite3ExtraAutoExtInit`. In the isolated example, `EXTRA_SRC` contains only `tsrc/misc_ext_init.c`.

On each connection, `sqlite3ExtraAutoExtInit` calls `sqlite3Vec1Init` in the baseline object. In a dual build, the upstream macro redirects `initExtension(db, 0, 0)` to `initMultiExtension`. The adapter adds the FMA check to the AVX2 test. If GCC reports both features, `initMultiExtension` calls `sqlite3Vec1InitAVX2` in the optimized object. Otherwise, it calls the local scalar initializer. A scalar-only build leaves `VEC1SIMD` undefined and makes no bridge call.

Before publication, the driver tests cosine distance with the staged CLI. In the [finished build](#verify-vec1), `vec1_info()` reports the selected implementation. When InfoSchema is enabled, its `autoexts` view lists `vec1` once.

#### Inspect the adapter

Run the following commands from the harness directory with `root` set to the [selected Vec1 build](#choose-a-vec1-mode). The example writes only to a scratch directory. Like the driver’s extension tools, it uses `tclsh` if available and falls back to the local `jimsh` from the build.

```bash
: "${root:?Set root to the distribution you built}"
if command -v tclsh >/dev/null; then
    tcl=tclsh
else
    tcl="$root/build/jimsh"
fi
scratch=$(mktemp -d)
"$tcl" tool/patch_sqlite_vec1.tcl "$root/sqlite/ext/vec1/vec1.c" "$scratch/vec1.c"
```

#### Vec1 compilation rules

With Vec1 as the only static hook, the dual build passes `-f Makefile -f "$base/tool/vec1.mk" "VEC1_OBJS=vec1-dispatch.o vec1-avx2.o"` to the final Make invocation. A scalar-only build uses `"VEC1_OBJS=vec1-only.o"`. The [fragment](./tool/vec1.mk) uses the same selection for [prerequisites and link inputs](#gnu-make-and-linkage). SQLite’s source Makefiles and configured Makefile stay untouched.

Every object depends on `tsrc/vec1.c` and `sqlite3.h`. The recipes use SQLite’s `$(T.compile)` plus `-I. -fPIC -DSQLITE_CORE -DVEC1_STATIC`. These options select the generated header, position-independent code, the core initializer name, and direct SQLite API calls.

| Mode | Object | Additional flags |
|---|---|---|
| Dual, baseline and runtime selection | `vec1-dispatch.o` | `-DVEC1SIMD=SCALAR` |
| Dual, optimized implementation | `vec1-avx2.o` | `-DVEC1SIMD=AVX2 -mavx2 -mfma` |
| Scalar only | `vec1-only.o` | `-DVEC1_TEST_SCALAR` |

### Run the harness tests

Run these commands from the [tests directory](./tests) with Python and pytest available. The [pytest configuration](./tests/pytest.ini) sets the asynchronous fixture loop scope to `function`. [The test options](./tests/conftest.py) also work without pytest-asyncio.

The [helper tests](./tests/test_harness.py) use local fixtures and require no SQLite download. Run the entire file or select the focused checks.

```bash
pytest -q -rs test_harness.py
pytest -q -rs test_harness.py -k "static_rules or file_helpers or vec1_symlink or staged_writes or bundle or dispatcher"
```

To check staged header ownership without building SQLite, run the following selection. It exercises the driver with and without declared headers, compares staged and standalone expansion, and checks both PBLOB hook orders, failed FP16 installs and retries.

```bash
pytest -q -rs test_harness.py -k "driver_only_rewrites or bundle or fp16 or pblob or plain_staging"
```

The static hook tests check argument boundaries and fragment order. They load `vec1.mk` into a small GNU Make fixture to check the prerequisites and link inputs of each target, including the order of objects supplied by two hooks. They also verify that the link settings stay local to the target.

The helper suite also covers parity with MSVC, source aliases, interrupted writes, occupied temporary names, linked destinations, warm reuse, SQLite-owned names, preservation of shared headers, cycle detection before rewriting and dispatcher generation. The `#pragma once` cases compile the expanded C with GCC, including an inactive first include and two independent roots. The dispatcher checks cover definition matching, multiline comments in macros, wrapper arguments, packed filename lists, reserved paths, failed retries, missing or exchanged guards and conflicts within and across invocations. The alias, staging, and dispatcher tests look for `tclsh` or `jimsh` on `PATH`. The parity test requires the sibling MSVC tree. Use `-rs` to see why a test skipped.

#### Helper and native preset tests

> [!IMPORTANT]
> Including `test_presets.py` runs native builds. A cold run downloads sources. Missing packages can trigger automatic APT or DNF installation, including `sudo` for ordinary users and an APT index refresh. Provide the native toolchain, `pkg-config`, `ldd`, and `readelf`.

Run the helpers and native presets in your existing interpreter without creating a child Python environment. Use `--build-root ../out-tests` to retain the cache and last build between runs. Choose a **dedicated** root separate from your working `out`. The tests publish several presets and leave the last hook selection in place.

If the checkout path contains spaces, replace `../out-tests` with a dedicated absolute path without spaces, such as `/work/sqlite/out-tests`.

```bash
pytest -v -rs test_harness.py test_presets.py --build-root ../out-tests
```

To exercise plain C, nested includes and changes to the hook selection in isolation, run `pytest -v -rs test_presets.py::test_plain_hook --build-root ../out-tests`. Use the same dedicated build root for this native test.

For an optional [deployment check](#shared-sqlite), append `--check-deployment` to either native pytest command. The tests repeat `ldd` and the shared client’s SQL probe with `LD_LIBRARY_PATH` unset for both commands. All dependencies must resolve without the override. The client must still load the packaged SQLite library and report the same source ID and `EXTRA_AUTOEXT` flag.

- [Helper tests](./tests/test_harness.py) also exercise cache, downloads, archive layout, and dependency handling with local fixtures.
- [Native preset tests](./tests/test_presets.py) perform real builds, including custom hook selections. The tests relocate the package, run the CLI, and link and execute separate shared and static C clients. They verify registration, SQL results, warm offline reuse, and that a packaging failure leaves the published generation intact.
  - `test_drop_in_hook` checks a registration call following `(void)pzErrMsg;` on the same line and another following an unbraced conditional. Both `dropin_probe()` and `conditional_probe()` must return `42` through the CLI and both library clients. A failing initializer also checks diagnostic delivery to the loader and cleanup in the core path.
  - `test_plain_hook` calls a plain function from both library types, then changes a header and a compiler definition, adds and removes a guarded source, and checks recovery after a missing header and an invalid include. The InfoSchema cases verify the default and opt-in interfaces without reading environment values.
  - `test_static_hooks` removes all Vec1 tools from a private harness and registers independent `alpha` and `beta` hooks. It checks both functions on all three products, the exact archive members, and the order, assignments, and digests of both Make fragments in the manifest.

#### Full suite including the Conda wrapper

> [!WARNING]
> The [native build prerequisites and package installation warning](#helper-and-native-preset-tests) also apply.
>
> The [Conda wrapper tests](./tests/test_conda_wrapper.py) create temporary Python environments with `"$TEST_PYTHON" -m venv --without-pip "$prefix"`. They simulate the Conda bootstrap and compilation without downloading Conda. Use the [helper and native preset command](#helper-and-native-preset-tests) to skip this fixture.

The full suite also checks output ownership, library replacement, loaded paths, and rollback with the fixture interpreter. Without `--build-root`, pytest uses a temporary directory for native builds.

```bash
pytest -v -rs
```
