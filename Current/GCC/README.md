# Building SQLite with GCC on Linux

## Overview

- [`sqlite_build.sh`](./sqlite_build.sh) builds the Linux CLI, shared and static libraries, headers and pkg-config file with Bash, GCC and SQLite’s build system. Python is not required for this build.
- The default `full` preset includes upstream ICU, the stock SQLite modules and all enabled [project extension hooks](#project-extension-hooks). [Vec1](#static-vec1-integration) is compiled separately. All selected extensions register on each new connection without a separate load step.
- [`sqlite_build_conda.sh`](./sqlite_build_conda.sh) builds a preset, installs the resulting shared library in a local Conda prefix and verifies it from that prefix’s Python.

## Build

Provide Bash, GCC, GNU Make, binutils, `flock` and standard GNU utilities; downloads and extraction use `curl` and `unzip`. Source preparation uses system `tclsh` when available or builds SQLite’s bundled Jim interpreter. For the default build, the driver can [install missing ICU/zlib development packages and pkg-config](#system-dependencies) on APT or DNF systems. It does not install the build toolchain.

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
| `SQLITE_ENABLE_VEC1` | Enable [static Vec1](#static-vec1-integration) when project hooks run. |
| `VEC1_AVX2` | Compile scalar and AVX2 implementations (`1`) or only scalar (`0`). |

Each shipped project hook defaults on when `USE_EXTRAS=1`. Set its individual switch to `0` to omit it. If you turn off a prerequisite, explicitly turn off the hook that requires it; the driver does not silently change your selection.

```bash
# Keep a bare distribution alongside the default one.
OUT_DIR=./out-bare ./sqlite_build.sh --preset bare

# Build project extensions without the stock modules or their regex engine.
SQLITE_EXTRA=0 SQLITE_ENABLE_REGEXPMATCHES=0 ./sqlite_build.sh --preset full
```

`bare` selects dependencies and extensions; it does not reset SQLite to upstream compile defaults. All presets enable session support, FTS3/4/5, RTree, GeoPoly, column metadata, DBPAGE, DBSTAT and carray. The [base compile flags](./sqlite_build.sh) also enable RBU, API armor and STAT4, disable double-quoted string literals (`SQLITE_DQS=0`), and enable foreign keys by default.

With `SQLITE_TRUSTED_SCHEMA=1`, `PRAGMA trusted_schema` returns `1` on a fresh library connection. The SQLite CLI sets its own connection to `OFF` during normal startup.

`CC` selects the compiler (default `gcc`), `CFLAGS` defaults to `-O2`, and `JOBS` sets Make parallelism. `CPPFLAGS` and `LDFLAGS` are passed through to configure.

### System dependencies

When ICU is selected, the harness probes `icu-i18n` and `icu-uc` with `pkg-config` and passes their flags directly to configure. SQLite and ICUex call both APIs. Specifying them explicitly also works on Fedora, where `icu-io` alone contributes only `-licuio`. When the stock modules are selected, the harness probes `zlib` and checks that configure found its headers and library.

| Package manager | ICU | zlib | Provider of `pkg-config` if missing |
|---|---|---|---|
| APT | `libicu-dev` | `zlib1g-dev` | `pkg-config` |
| DNF | `libicu-devel` | `pkgconfig(zlib)` | `pkgconf-pkg-config` |

The helper installs only the missing packages from this table for the selected features, then probes again. Only package installation and the APT index refresh use `sudo` when the caller is an ordinary user. Other distributions can build with the required modules already installed. The `bare` and `bare-icu` presets leave optional zlib support to SQLite's own detection. ICU and zlib runtime libraries are resolved by the system loader.

## Harness

The `main` function in [sqlite_build.sh](./sqlite_build.sh) dispatches the build stages. The driver owns the stock module list and build settings; project-specific filenames and SQL checks belong to the hooks.

| Component | Responsibility |
|---|---|
| [Driver](./sqlite_build.sh) and [build-root helper](./tool/build_root.sh) | Select the preset and switches, resolve and lock the output root, then coordinate source preparation, compilation and publication. |
| [Dependency helper](./tool/dependencies.sh) and [source helpers](./tool/sources.sh) | Probe the selected development packages; queue and cache downloads, unpack archives, and record source names and feature macros for the driver. |
| [Project hooks](#project-extension-hooks) | Run after stock **registration**, before downloads. Each hook checks its own switch and registers its sources, optional preparation callbacks and smoke queries. A preparation callback runs later, after `make .target_source` creates `tsrc`. |
| [Initializer patcher](./tool/patch_sqlite_misc_autoext.tcl) and [include bundler](./tool/bundle_extra_src.tcl) | Work on the staged C files. The patcher generates the per-connection dispatcher; the bundler inlines local includes before Make builds the amalgamation. |
| [Static extension integration](./tool/static_extra.mk) | Add all selected objects to the archive, shared library and CLI. |
| [Vec1 adapter](./tool/patch_sqlite_vec1.tcl) and [Make rules](./tool/vec1.mk) | Stage the Vec1 implementation and define its three object recipes. |
| [Conda wrapper](./sqlite_build_conda.sh) | A separate entry point that calls the native driver and installs the published shared library into its target Python prefix. The native driver does not install into Conda. |

Once compiled, the driver stages the CLI, libraries, headers and pkg-config file in a private directory. It checks the CLI version and runs the registered smoke queries **before** switching the public `out/package` link to the new generation.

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

`./out/bin`, `./out/include` and `./out/lib` point into `./out/package/`. To distribute a copy with the relative library symlinks intact, use a **new, empty directory**. Copying over a previous distribution can leave obsolete files behind.

```bash
mkdir ./dist && cp -a ./out/package/. ./dist/
```

### Link a C client

The CLI embeds the amalgamation. To test the packaged libraries instead, build the small [C client](./tests/client.c) from this directory. The commands below use the default output root and GCC response files to pass the flags from the **local** `sqlite3.pc`.

```bash
prefix=$(realpath ./out)
export PKG_CONFIG_PATH="$prefix/lib/pkgconfig${PKG_CONFIG_PATH:+:$PKG_CONFIG_PATH}"
client_dir=$(mktemp -d)
pkg-config --cflags sqlite3 > "$client_dir/cflags.rsp"
```

**Shared SQLite.** pkg-config selects the library at link time; the runtime search path selects it when the client starts. Check that `ldd` resolves `libsqlite3.so.0` under the chosen prefix.

```bash
pkg-config --libs sqlite3 > "$client_dir/shared.rsp"
gcc @"$client_dir/cflags.rsp" ./tests/client.c -o "$client_dir/shared" \
    @"$client_dir/shared.rsp" "-Wl,-rpath,$prefix/lib"
env -u LD_LIBRARY_PATH ldd "$client_dir/shared" | grep 'libsqlite3\.so'
env -u LD_LIBRARY_PATH "$client_dir/shared" 'SELECT sqlite_source_id();'
```

**Static SQLite.** `pkg-config --static` adds private dependencies but does not force the linker to choose `libsqlite3.a`. Pass the archive explicitly and remove only the redundant `-lsqlite3` token from the remaining flags. `readelf` should show **no** `NEEDED` entry for `libsqlite3.so.0`; ICU, zlib or other system dependencies may still be shared.

```bash
pkg-config --static --libs sqlite3 | sed -E 's/(^|[[:space:]])-lsqlite3([[:space:]]|$)/\1\2/' > "$client_dir/private.rsp"
gcc @"$client_dir/cflags.rsp" ./tests/client.c -o "$client_dir/static" \
    "$prefix/lib/libsqlite3.a" @"$client_dir/private.rsp"
readelf -d "$client_dir/static" | grep NEEDED
"$client_dir/static" 'SELECT sqlite_source_id();'
```

## Source preparation and reuse

After the stock list and project hooks have registered their inputs, the [driver](./sqlite_build.sh) obtains SQLite’s source ZIP from `https://sqlite.org/src/zip/sqlite.zip`, fetches the registered files, configures SQLite and runs `make .target_source`. When extensions are selected, `EXTRA_SRC` places `tsrc/misc_ext_init.c` after the stock sources and before the project sources. In a project-only build the dispatcher comes first. `SQLITE_EXTRA_AUTOEXT=sqlite3ExtraAutoExtInit` makes SQLite call it on each new connection.

The [patcher](./tool/patch_sqlite_misc_autoext.tcl) defines `SQLITE_AUTOEXT_LIST` in the dispatcher so later sources can consume it. Each defined `SQLITE_ENABLE_*` guard contributes a quoted lowercase name and a trailing comma. [InfoSchema](https://github.com/pchemguy/SQLiteInfoSchema#autoexts-optional) adds its selected SQLite built-ins and the array brackets, then reads the list with `json_each()`. Refresh a cached `infoschema.c` that predates this format before rebuilding.

### Shared Tcl file handling

The Vec1 adapter, initializer patcher and include bundler source [`file_utils.tcl`](./tool/file_utils.tcl) beside the calling script, regardless of the working directory. Keep these four files together when copying the tools. The GCC input manifest hashes `tool/*.tcl`, so changing the helper invalidates a cached configuration. The scripts run under system Tcl 8.6 or SQLite's bootstrap Jim and require no native `pid` command.

The adapter compares complete normalized paths when the destination exists. On Linux it preserves case and rejects a symlink back to the upstream file. A clean build skips normalization of a missing output because Unix Jim requires the path to exist.

Each writer reserves a numbered sibling such as `vec1.c.0.tmp` with exclusive creation, skips occupied names and closes the staged output before installation. Linux uses a same-directory rename to replace an existing file. A failed write leaves the original in place. The identical [MSVC helper](../MSVC/tool/file_utils.tcl) also handles Windows Jim's delete-before-rename behavior by retaining a backup until installation succeeds. Recovery covers individual files. The build-root lock still protects the whole preparation sequence.

### Source cache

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
| [InfoSchema](https://github.com/pchemguy/SQLiteInfoSchema) | [`SQLITE_ENABLE_INFOSCHEMA`](./sqlite_ext_infoschema.sh) | Read-only SQL views of connection metadata and objects in `main`. | SQLite’s virtual-table and metadata interfaces; no external library. |
| [PBLOB](https://github.com/pchemguy/SQLitePackedBlob) | [`SQLITE_ENABLE_PBLOB`](./sqlite_ext_pblob.sh) | Convert between numeric JSON arrays and binary16/binary32 BLOBs. | SQLite’s private JSON code and FP16 headers staged into `tsrc`; no FP16 library. |
| [RegexpMatches](https://github.com/pchemguy/SQLiteRegexpMatches) | [`SQLITE_ENABLE_REGEXPMATCHES`](./sqlite_ext_regexpmatches.sh) | Return successive regular-expression matches as a JSON array. | SQLite’s private JSON code and stock `regexp.c` (`SQLITE_EXTRA=1`), earlier in the amalgamation. |
| [Vec1](https://sqlite.org/vec1.html) | [`SQLITE_ENABLE_VEC1`](./sqlite_ext_vec1.sh) | Vector search, virtual tables and distance functions. | SQLite's `ext/vec1/vec1.c` and the [separate object rules](#static-vec1-integration). |

To add a hook, place `sqlite_ext_<name>.sh` beside the driver. With `USE_EXTRAS=1` the driver **sources every matching file** in filename order after stock registration. Each hook owns its switch, defaults and prerequisites; no driver edit is needed. Use a conditional or `return 0` to skip a disabled hook. Do not use `exit 0`: the hook runs in the driver's shell.

- Register a remote C source with `project_source REPOSITORY BASENAME MACRO` (for `pchemguy/REPOSITORY`, branch `main`, file `src/BASENAME.c`), or a local one with `add_source PATH MACRO`.
- Register extra downloads with `register_download URL CACHE_PATH`. Include header archives in `header_archives` to track changes. Downloads start after all hooks have registered.
- Add a preparation function to `prepare_steps` if files must be staged after `tsrc` exists. A hook can also append a SQL query returning `1` to `smoke_tests` for pre-publication verification.

For example, a local `demo.c` defining `int sqlite3DemoInit(sqlite3 *db)` can be registered by a one-line `sqlite_ext_demo.sh`:

```bash
add_source "$base/demo.c" DEMO
```

`DEMO` is the suffix, not the full define or an arbitrary label: the patcher derives `SQLITE_ENABLE_DEMO` from the initializer, and the driver checks for that guard in the generated dispatcher. Choose a unique C basename: all sources are copied into one `tsrc` directory. The driver preserves spaces in a source filename when passing the list to Make; the output root itself must still be space-free.

## Static extension hooks

The driver accepts independently compiled objects from any number of hooks. Use this path when a source needs its own compiler flags or several implementations. The [MSVC harness](../MSVC/README.md#static-extension-hooks) uses the same separation between object selection, compilation and linkage.

| Hook input | Role |
|---|---|
| `macros`, `separate_names` | Register the initializer guard and staged C basename for dispatcher generation. The separate source stays outside `EXTRA_SRC`. |
| `prepare_steps`, `hook_inputs` | Stage the source after `.target_source` and include its inputs in the build manifest. |
| `add_static_objects RULES OBJECT...` | Append targets to `static_objects`, append the `-f` argument to `make_extensions`, and track the compilation fragment's digest. |

### Add an independently compiled extension

For a local `alpha.c` that includes `sqlite3.h` and defines `int sqlite3AlphaInit(sqlite3 *db)`, put this hook in `sqlite_ext_alpha.sh` beside the driver. The hook runs during registration. Its callback runs later when `tsrc` exists.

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
    add_static_objects "$base/tool/alpha.mk" alpha.o
fi
```

Add the object recipe in `tool/alpha.mk`. Each hook should use unique object names and extension-specific Make variable names. Start the recipe with a tab.

```makefile
alpha.o: tsrc/alpha.c sqlite3.h
	$(T.compile) -I. -fPIC -DSQLITE_CORE -c $< -o $@
```

The [registration helper](./tool/sources.sh) preserves the order of object names. For example, enabling this hook alongside dual Vec1 passes `STATIC_EXTRA=alpha.o vec1-dispatch.o vec1-avx2.o` as one Make argument. [static_extra.mk](./tool/static_extra.mk) integrates the entire list once. When no static objects are registered the driver omits the shared fragment and the `STATIC_EXTRA` argument.

## Static Vec1 integration

### Integration plan

Keep the same registration contract as the [MSVC harness](../MSVC/README.md#static-vec1-integration). SQLite generates one caller in the amalgamation. GCC compiles the implementation separately so a single x86 binary can use scalar or AVX2 code. The driver supplies the additional rules to GNU Make and publishes the same CLI, shared library and static archive as before. [Vec1](https://sqlite.org/vec1.html) comes from the SQLite source ZIP. It needs no separate download, loadable module, Python build step or additional service.

| Decision | GCC implementation | MSVC counterpart |
|---|---|---|
| Select and stage | [sqlite_ext_vec1.sh](./sqlite_ext_vec1.sh), sourced by [sqlite_build.sh](./sqlite_build.sh) | `sqlite_ext_vec1.bat` and `sqlite_msbuild.bat` |
| Adapt the source | [patch_sqlite_vec1.tcl](./tool/patch_sqlite_vec1.tcl) under Tcl or SQLite's Jim | Identical adapter under `jimsh0.exe` |
| Extend the build graph | [static_extra.mk](./tool/static_extra.mk) follows the configured Makefile | `static_extra.msc` includes `Makefile.msc` |
| Compile selected objects | [vec1.mk](./tool/vec1.mk) | `vec1.msc` |
| Select the optimized path | GCC CPU feature checks for AVX2 and FMA | MSVC CPUID and OS register-state checks |

### Choose a mode

The `full` preset enables the hook. `SQLITE_ENABLE_VEC1=0` disables just Vec1. `USE_EXTRAS=0` skips the entire project hook group. With Vec1 enabled, `VEC1_AVX2` defaults to `1` for x86 and x86-64 compiler targets and `0` elsewhere. Both switches accept `0` or `1`. Selecting AVX2 explicitly on a non-x86 target fails during hook selection.

```bash
# Dual implementation on x86, with the usual full preset.
./sqlite_build.sh --preset full

# Compare against a scalar-only distribution.
VEC1_AVX2=0 OUT_DIR=./out-scalar ./sqlite_build.sh --preset full

# Isolate Vec1 without ICU, stock modules or the external extensions.
USE_EXTRAS=1 SQLITE_ENABLE_ICUEX=0 SQLITE_ENABLE_INFOSCHEMA=0 \
  SQLITE_ENABLE_PBLOB=0 SQLITE_ENABLE_REGEXPMATCHES=0 \
  OUT_DIR=./out-vec1 ./sqlite_build.sh --preset bare
```

Use baseline-safe `CFLAGS` for redistributable builds. Global `-march=native`, `-mavx2` or `-mfma` may introduce instructions before runtime dispatch. The adapter rejects a baseline that already defines `__AVX2__`.

### Source preparation and registration

1. The hook adds `VEC1` to `macros`, `vec1.c` to `separate_names` and a staging callback to `prepare_steps`. It calls `add_static_objects` with the selected targets. The manifest tracks the original C file, hook, Tcl tools, shared and extension-specific makefiles, and the ordered object list. Changes trigger reconfiguration. A missing staged file triggers preparation even on an otherwise warm build.
2. After `make .target_source`, the driver selects Tcl or Jim and runs the callback. The adapter takes two paths, the original `ext/vec1/vec1.c` and the destination `build/tsrc/vec1.c`. It validates the expected upstream initializer and CPU detection code before replacing the staged copy. It preserves the dual implementation bridge and adds an FMA check. Unsupported layouts stop the build before publication.
3. The adapter replaces the loadable and global registration block with a single baseline `sqlite3Vec1Init(sqlite3*)`. Its call to `initExtension(db, 0, 0)` follows upstream's macro redirection to `initMultiExtension` in a dual build. The AVX2 object supplies `sqlite3Vec1InitAVX2`. A scalar-only build leaves `VEC1SIMD` undefined and calls the scalar initializer directly.
4. The generic patcher scans ordinary and separate sources together. It emits one guarded Vec1 call and one `SQLITE_AUTOEXT_LIST` entry. The driver passes `-DSQLITE_ENABLE_VEC1` and `-DSQLITE_EXTRA_AUTOEXT=sqlite3ExtraAutoExtInit` to SQLite. In the isolated example `EXTRA_SRC` contains only `tsrc/misc_ext_init.c`. The bundler skips the separate source.
5. The final Make invocation builds the selected objects and links all three targets. Before publication the driver checks a cosine-distance query against the packaged CLI.
6. On each connection the dispatcher calls `sqlite3Vec1Init`. A dual build selects AVX2 when GCC reports both AVX2 and FMA available. The scalar path handles all other hosts. `vec1_info()` reports the selected path. `information_schema.autoexts` lists the module once when InfoSchema is enabled.

To inspect just the staging transformation, use a scratch destination outside the build tree. Run from `Current/GCC` after source extraction.

```bash
scratch=$(mktemp -d)
tclsh tool/patch_sqlite_vec1.tcl out/sqlite/ext/vec1/vec1.c "$scratch/vec1.c"
```

### 7. Resulting build pipeline

```mermaid
flowchart TD
    A["sqlite_build.sh"] --> B["Discover extension hooks"]
    B --> C["Amalgamated sources"]
    B --> D["Static extension hooks"]
    C --> E["EXTRA_SRC"]
    C --> H["Generated dispatcher"]
    D --> H
    H --> E
    D --> F["static_objects"]
    D --> G["make_extensions"]
    F -->|"STATIC_EXTRA"| J["static_extra.mk"]
    E --> I["Configured SQLite Makefile"]
    I --> L["Compile SQLite"]
    G --> K["Extension makefiles"]
    J -->|"Selects prerequisites"| K
    K --> M["Extension objects"]
    L --> N["Static library, shared library and CLI"]
    M --> N
    J -->|"Adds link inputs"| N
```

The arrows show dependencies. GNU Make reads the configured Makefile first, then the shared linkage fragment and the registered compilation fragments. Each extension supplies only its own recipes.

### GNU Make and linkage

For dual Vec1 alone the final invocation includes `-f Makefile -f "$base/tool/static_extra.mk" -f "$base/tool/vec1.mk" "STATIC_EXTRA=vec1-dispatch.o vec1-avx2.o"`. The hook resolves `VEC1_AVX2` before invoking Make. The compilation fragment declares all three recipes and Make builds the selected prerequisites. SQLite's source Makefiles and configured Makefile stay untouched. Every object depends on the staged source and `sqlite3.h`. The recipes use SQLite's `$(T.compile)` plus `-I. -fPIC -DSQLITE_CORE -DVEC1_STATIC`. These options select the generated header, position-independent code, the core initializer name and direct SQLite API calls.

| Mode | Object | Additional flags |
|---|---|---|
| Dual, baseline and runtime selection | `vec1-dispatch.o` | `-DVEC1SIMD=SCALAR` |
| Dual, optimized implementation | `vec1-avx2.o` | `-DVEC1SIMD=AVX2 -mavx2 -mfma` |
| Scalar only | `vec1-only.o` | `-DVEC1_TEST_SCALAR` |

The shared `static_extra.mk` fragment extends `LIBOBJS1`, which SQLite's amalgamation-mode library recipes read through `LIBOBJ`. It also declares explicit prerequisites for `libsqlite3.a`, `libsqlite3.so` and `sqlite3` because GNU Make has already expanded the upstream target lists. That dependency ordering matters under `make -j`. The CLI compiles `shell.c` and `sqlite3.c` directly. A target-private addition to `LDFLAGS.libsqlite3` gives only that link the extra objects, ahead of the libraries.

The package embeds Vec1 in all three products. A consumer linking `libsqlite3.a` gets the required archive members automatically. A consumer compiling the generated `sqlite3.c` directly must also link the corresponding Vec1 objects. The driver keeps its usual package layout for both modes.

### Verify the distribution

```bash
out/bin/sqlite3 :memory: "SELECT vec1_info(),vec1_cos_distance(vec1_from_json('[1,0]'),vec1_from_json('[0,1]'));"
ar t out/lib/libsqlite3.a | grep '^vec1-'
nm -g --defined-only out/lib/libsqlite3.a | grep sqlite3Vec1Init
```

Expect distance `1.0`. A dual archive has both objects and both initializers, even if this host selects `Scalar`. A scalar-only archive has `vec1-only.o` and just `sqlite3Vec1Init`. The [native tests](./tests/test_presets.py) exercise the module on the CLI and on independently linked static and shared clients, with a virtual table, inserted vector and distance query. They also check the disabled case, archive members and InfoSchema inventory.

## Use the build from Conda Python

Run the wrapper from Bash with a dedicated, writable, whitespace-free output path. The bundled bootstrap supports glibc-based x86-64 and AArch64 Linux. No prior activation is required: the target is `$OUT_DIR/conda` (default `./out/conda`), not the caller’s active Conda prefix. To use another prefix, follow the [manual replacement procedure](#use-a-different-existing-conda-environment).

```bash
./sqlite_build_conda.sh --preset full
```

On first setup, the wrapper stages the [bootstrap script](./tool/conda_env/Anaconda.sh) and the [base](./tool/conda_env/Anaconda_bootstrap.yml) and [project](./tool/conda_env/Anaconda.yml) manifests beside the target prefix. The bootstrap uses Micromamba to create the environment and writes `./out/conda_activate.sh`. Later runs reuse the prefix when its Python is executable and no interrupted setup is pending.

On a rebuild the wrapper removes the managed `out/bin` link and `out/build` directory, retaining sources and downloads. It refuses to claim an unmarked output root containing any of its managed build or package paths. The native driver uses the compiler and pkg-config search paths of the **calling shell**; the wrapper does not activate the target prefix to select ICU or zlib. It installs **only SQLite**, not its shared dependencies. Those must be available to the loader used by the target Python.

After the native package is published, the wrapper replaces the real file behind `out/conda/lib/libsqlite3.so.0` by rename, preserving the prefix symlinks and Conda package-cache hardlinks. The installed filename can still carry Conda’s version. It starts the prefix’s Python in isolated mode, opens a connection, checks `/proc/self/maps` and compares the loaded library byte for byte with `out/lib/libsqlite3.so.0`. It prints the interpreter, loaded path, SQLite version and source ID. If verification fails, it restores the **previous library in the Conda prefix**; `out/package` still points to the newly built distribution.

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

For interactive use, if bootstrap created the activation script:

```bash
source ./out/conda_activate.sh
python -c 'import sqlite3, sys; print(sys.executable, sqlite3.sqlite_version)'
conda deactivate
```

When the wrapper reuses a prefix with an executable Python, it does not regenerate a missing activation script. Invoke `./out/conda/bin/python` directly in that case.

### Switch presets or keep separate environments

Rerun the wrapper with another `--preset` to replace SQLite in that prefix, then start a fresh Python process. If a Conda package update reinstalls its own library, rerun the wrapper. To keep two environments, use distinct output roots:

```bash
OUT_DIR=./out-bare ./sqlite_build_conda.sh --preset bare
./out-bare/conda/bin/python -c 'import sqlite3; print(sqlite3.sqlite_version)'
```

### Use a different existing Conda environment

The wrapper does not install into an arbitrary activated environment. For a manual installation, match the target Python’s architecture and SQLite ABI, and check `ldd ./out/lib/libsqlite3.so.0` for shared dependencies the target loader must be able to resolve. Locate the real file with `realpath "$CONDA_PREFIX/lib/libsqlite3.so.0"` and confirm it is inside that environment’s `lib` directory.

With processes using the environment closed, rename the real file to an unused backup name and install the contents of `./out/lib/libsqlite3.so.0` at the original real path. Leave the symlinks in place and do not overwrite a package-cache hardlink in place. Start the target prefix’s Python, import `sqlite3`, and run a [functional check](#verification) for the selected build. If the replacement fails, move it aside and restore the backup. Rebuilding Python is normally unnecessary.

## Verification

Successful publication means the staged CLI reported the expected SQLite version and passed the selected hooks’ smoke queries. The CLI embeds the amalgamation, so it does not by itself verify how a separate application links or which shared library Python loaded.

### Verify upstream ICU

Run these statements on the **same connection** in any ICU-enabled build, including the bare ICU preset with no project extensions. The first query exercises SQLite's upstream ICU casing; the last compares the same two characters using two locales' collation data. Neither check uses ICUex or the extension dispatcher.

```sql
SELECT hex(lower('I', 'tr_TR')) AS turkish_lower_i;  -- C4B1
SELECT icu_load_collation('sv_SE', 'probe_sv');
SELECT icu_load_collation('de_DE', 'probe_de');
SELECT (char(228) COLLATE probe_sv > 'z') AS swedish_after_z,
       (char(228) COLLATE probe_de < 'z') AS german_before_z;
```

The last query should return `1 | 1`: Swedish sorts `ä` after `z`; German sorts it before `z`. This checks those locale data, not the completeness of the entire ICU installation.

### Project and stock extension checks

| Extension | Registration on a fresh connection | Functional SQL probe | Expected value |
|---|---|---|---|
| ICUex | `UTF_CI`, `UTF_CI_AI`; `str_casefold/1`, `str_normalize/2` | `SELECT str_casefold('ABC');` | `abc` |
| InfoSchema | Helper modules include `infoschema_functions`, `infoschema_stats`, and `infoschema_tables` | `SELECT name FROM information_schema.functions WHERE builtin = 1 AND name = 'abs' AND narg = 1;` | `abs` |
| PBLOB | `pblob_pack/1`, `pblob_pack/2`, `pblob_unpack/1` | `SELECT typeof(pblob_pack('[1,2]'));` | `blob` |
| RegexpMatches | `regexp_matches/2`, `regexpi_matches/2` | `SELECT regexp_matches('[0-9]+', 'a12b3');` | `["12","3"]` |
| Vec1 | `vec1` module and `vec1_info/0` | `SELECT vec1_cos_distance(vec1_from_json('[1,0]'),vec1_from_json('[0,1]'));` | `1.0` |

With InfoSchema enabled and the default attachment active, run `SELECT name FROM information_schema.autoexts;`. The full preset includes `icuex`, `infoschema`, `pblob`, `regexpmatches` and `vec1` alongside stock and built-in names. The list records build selections. Use the functional probes above to check registration. GCC presets leave process environment access and binary path reporting disabled.

The InfoSchema probe assumes the default attachment name and view suffix with automatic activation enabled. Here `name/n` means a function with `n` arguments. Run a functional probe only for an enabled extension. For absence checks, query the matching registry (`pragma_function_list`, `pragma_collation_list` or `pragma_module_list`) with exact names; an omitted registration returns no rows. The shell can register some stock extensions itself: use a **library connection** to verify that stock modules are absent.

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

- [Helper tests](./tests/test_harness.py) exercise cache, downloads, archive layout and dependency handling with local fixtures. Run `python3 -m pytest -q tests/test_harness.py -k "file_helpers or vec1_symlink or staged_writes or dispatcher"` to check parity with MSVC, source aliases, interrupted writes, occupied temporary names, include bundling and dispatcher generation without downloading SQLite.
- [Conda wrapper tests](./tests/test_conda_wrapper.py) exercise output ownership, library replacement, loaded-path checks and rollback with a fixture interpreter and stand-ins for bootstrap and compilation. They do not download a Conda environment.
- [Native preset tests](./tests/test_presets.py) perform real builds, including custom hook selections. A cold run fetches source inputs; missing development packages can trigger [APT or DNF installation](#system-dependencies). It requires the native toolchain, `pkg-config`, `ldd` and `readelf`. The tests relocate the package, run the CLI, and link and execute separate shared and static C clients. They verify registration, SQL results, warm offline reuse, and that a packaging failure leaves the published generation intact. `test_static_hooks` removes all Vec1 tools from a private harness and registers two independent static hooks. It checks both functions on all three products, the exact archive members, and tracking of all three Make fragments.

Pass `--build-root ./out-tests` to retain the native test cache and last build between runs. Give the tests a **dedicated** root, not your working `out`: the suite publishes several presets there and finishes with a different hook selection. The published package is not restored to your previous build.

## Summary

- Run `./sqlite_build.sh` for the CLI and C development libraries. Copy `out/package/.` to distribute the verified prefix with its relative symlinks intact.
- Use `./sqlite_build_conda.sh` for a Conda Python environment linked to the selected build.
- Verify the interface you will use: the CLI, a separately linked C client, or the target Python interpreter.
