@echo off
:: ============================================================================
:: SCRIPT:  sqlite_ext_vec1.bat
:: PURPOSE: Stage Vec1 and register its initializer with the shared dispatcher.
:: USAGE:   Called by :EXTRA_SRC_THIRD in the driver's environment.
:: INPUT:   SQLITE_ENABLE_VEC1 defaults to 1. If unset, VEC1_AVX2 defaults
::          to 1 on x86 and x64 and to 0 on other targets.
:: OUTPUT:  Set STATIC_EXTRA=1 for the dispatcher. Select VEC1_OBJS once for
::          both TLIBS and the prerequisites in tool\vec1.msc. Append the
::          verified initializer guard to OPT_XTRA and the fragment to STATIC_RULES.
::          On a Tcl failure, report and return the original signed exit code.
:: ============================================================================

if not defined SQLITE_ENABLE_VEC1 set "SQLITE_ENABLE_VEC1=1"
if "%SQLITE_ENABLE_VEC1%"=="0" exit /b 0
if not "%SQLITE_ENABLE_VEC1%"=="1" (
    echo %ERROR% SQLITE_ENABLE_VEC1 must be 0 or 1.
    exit /b 1
)

if not defined VEC1_AVX2 (
    set "VEC1_AVX2=0"
    if /i "%VSCMD_ARG_TGT_ARCH%"=="x86" set "VEC1_AVX2=1"
    if /i "%VSCMD_ARG_TGT_ARCH%"=="x64" set "VEC1_AVX2=1"
)
if not "%VEC1_AVX2%"=="0" if not "%VEC1_AVX2%"=="1" (
    echo %ERROR% VEC1_AVX2 must be 0 or 1.
    exit /b 1
)
if "%VEC1_AVX2%"=="1" if /i not "%VSCMD_ARG_TGT_ARCH%"=="x86" if /i not "%VSCMD_ARG_TGT_ARCH%"=="x64" (
    echo %ERROR% VEC1_AVX2=1 requires an x86 or x64 target.
    exit /b 1
)

echo %INFO% Staging static Vec1 with VEC1_AVX2=%VEC1_AVX2%.
cd /d "%TSRC%" || (
    echo %ERROR% "%~nx0" cannot enter "%TSRC%" to stage Vec1. 1>&2
    exit /b 1
)
"%TCLSH_CMD%" "%TOOLDIR%\patch_sqlite_vec1.tcl" "%SQLITEDIR%\ext\vec1\vec1.c" "%TSRC%\vec1.c" --owner "%~nx0"
if not "%ERRORLEVEL%"=="0" (
    echo %ERROR% Stage Vec1 failed. "%~nx0" ran "%TCLSH_CMD%" "%TOOLDIR%\patch_sqlite_vec1.tcl" with exit code %ERRORLEVEL%. 1>&2
    exit /b %ERRORLEVEL%
)
set "VEC1_GUARD=VEC1"
"%TCLSH_CMD%" "%TOOLDIR%\patch_sqlite_misc_autoext.tcl" --expect-guards %VEC1_GUARD% vec1.c
if not "%ERRORLEVEL%"=="0" (
    echo %ERROR% Register Vec1 failed. "%~nx0" ran "%TCLSH_CMD%" "%TOOLDIR%\patch_sqlite_misc_autoext.tcl" with exit code %ERRORLEVEL%. 1>&2
    exit /b %ERRORLEVEL%
)

rem Only the dispatcher belongs in EXTRA_SRC. vec1.msc compiles vec1.c.

set "OPT_XTRA=%OPT_XTRA% -DSQLITE_ENABLE_%VEC1_GUARD%"
set "VEC1_GUARD="
set "STATIC_EXTRA=1"
if "%VEC1_AVX2%"=="1" (
    set "VEC1_OBJS=vec1-dispatch.lo vec1-avx2.lo"
) else (
    set "VEC1_OBJS=vec1-only.lo"
)
set "TLIBS=%TLIBS% %VEC1_OBJS%"
set STATIC_RULES=%STATIC_RULES% /f "%TOOLDIR%\vec1.msc"
exit /b 0
