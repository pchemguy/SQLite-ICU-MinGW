# Custom SQLite builds for Windows and Linux

This repository contains build harnesses for compiling extensions into SQLite itself and distributing the resulting shell, headers and libraries. It also contains separate Windows workflows for MSYS2/MinGW, SQLCipher and SQLiteODBC.

## Current SQLite build harnesses

| Platform and build guide | Build from the guide’s directory | What it produces |
|---|---|---|
| [Windows: MSVC](Current/MSVC/README.md) | `sqlite_msbuild.bat` in CMD with Visual Studio C++ Build Tools and a matching Conda ICU environment for the default build | `sqlite3.exe`, `sqlite3.dll`, its import library, a static library and headers. ICU comes from Conda; the default SQLite DLL links ZLIB statically. |
| [Linux: GCC](Current/GCC/README.md) | `./sqlite_build.sh` in Bash; the default build uses system ICU and zlib development packages | `sqlite3`, shared and static libraries, headers and a relocatable `sqlite3.pc`. |

Both harnesses can build upstream SQLite with or without ICU, stock `ext/misc` modules and project extensions. The default enables all three groups. Each harness ships five project hooks that the driver discovers beside the build script. Four add their C sources to the SQLite amalgamation. The Vec1 hook compiles SQLite’s own vector extension separately and links it into the shell and libraries. A common dispatcher registers all selected extensions on each new connection without `.load`.

| Project extension | SQL interface |
|---|---|
| [ICUex](https://github.com/pchemguy/SQLiteICUex) | Unicode case folding, normalization and collations. |
| [InfoSchema](https://github.com/pchemguy/SQLiteInfoSchema) | SQL views of SQLite metadata and the build's extension list (`information_schema.autoexts`). |
| [PBLOB](https://github.com/pchemguy/SQLitePackedBlob) | Pack numeric JSON arrays as floating-point BLOBs and unpack them. |
| [RegexpMatches](https://github.com/pchemguy/SQLiteRegexpMatches) | Return successive regular-expression matches as a JSON array. |
| [Vec1](https://sqlite.org/vec1.html) | Vector search and distance functions. See the scalar and AVX2 modes for [MSVC](Current/MSVC/README.md#choose-a-vec1-mode) and [GCC](Current/GCC/README.md#choose-a-vec1-mode). |

The [full MSVC launcher](Current/MSVC/sqlite_msbuild_bare_icu_ext_extra.bat) also enables `information_schema.environ` and `infoschema_sqlite_path()`. Stored SQL can read process environment variables, including credentials. See the [MSVC switches](Current/MSVC/README.md#switches) for a build without that access. The [GCC presets](Current/GCC/README.md#project-extension-hooks) leave both features off by default. Set `SQLITE_ENABLE_ENVIRON=1` to opt in when InfoSchema is enabled.

For a smaller build, see the [MSVC launchers](Current/MSVC/README.md#presets) or [GCC presets and switches](Current/GCC/README.md#presets-and-switches). To use the library with Python’s `sqlite3`, see [Windows Conda DLL replacement](Current/MSVC/README.md#use-sqlite-from-python-in-a-windows-conda-environment) or the [Linux Conda wrapper](Current/GCC/README.md#use-the-build-from-conda-python).

Custom hooks can also add plain C code and local headers without requesting a dispatcher. See the [MSVC staging helper](Current/MSVC/README.md#source-preparation-tools) and [GCC hook example](Current/GCC/README.md#add-plain-c-and-local-headers). For regression checks, follow the [Windows test guide](Current/MSVC/README.md#harness-tests) or [Linux test guide](Current/GCC/README.md#run-the-harness-tests).

## Windows features

The following workflows have their own targets and switches; they are not presets of either harness above.

- [SQLite with MSYS2/MinGW](Current/SQLiteMinGW/): Build the DLL or shell, select additional SQLite modules and optionally include LibShell. The script collects the enabled ICU and zlib runtime DLLs from the MinGW environment.
- [SQLiteODBC](Current/SQLiteODBC/): Build the Windows ODBC driver with a replacement SQLite amalgamation in an x86 or x64 MinGW shell. This workflow builds the driver, not the standalone SQLite DLL and shell.
- [SQLCipher](Current/SQLCipher/): MSVC build scripts for the OpenSSL-backed SQLCipher library.
- [MSVC development examples](MSVC/) and [MinGW development examples](MinGW/): Toolchain-specific experiments, including an [MSVC x86 STDCALL build](MSVC/sqlite_MSVC_Cpp_Build_Tools.bat) for callers such as 32-bit VBA. An x86 build of the current MSVC harness is not a request for the STDCALL calling convention.

## Windows usage

For the MSVC shell and libraries, start with the [MSVC build instructions](Current/MSVC/README.md#quick-start). For **MSYS2/MinGW**, run the following from [`Current/SQLiteMinGW`](Current/SQLiteMinGW/) in the MinGW shell for the desired architecture. Choose the command for your build:

```bash
# DLL and CLI without the extra modules
WITH_EXTRA_EXT=0 bash sqlite3.ref.MinGW.Proxy.ext.sh dll sqlite3.exe

# DLL with LibShell
USE_LIBSHELL=1 bash sqlite3.ref.MinGW.Proxy.ext.sh dll
```

For the ODBC driver, run `bash mingw-build.sh` from its [Build Scripts directory](Current/SQLiteODBC/Build%20Scripts/) in the matching MinGW shell.

See the [development-environment scripts](DevEnvScripts/README.md) for Windows toolchain setup and the [project site](https://pchemguy.github.io/SQLite-ICU-MinGW/) for background on the Windows builds.
