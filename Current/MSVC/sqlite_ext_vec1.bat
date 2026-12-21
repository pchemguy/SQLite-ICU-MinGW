@echo off


rem Called by :EXTRA_SRC_THIRD. Publish flags to the driver's environment.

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
cd /d "%TSRC%" || exit /b 1
"%TCLSH_CMD%" "%TOOLDIR%\patch_sqlite_vec1.tcl" "%SQLITEDIR%\ext\vec1\vec1.c" "%TSRC%\vec1.c" || exit /b 1
"%TCLSH_CMD%" "%TOOLDIR%\patch_sqlite_misc_autoext.tcl" vec1.c || exit /b 1

rem Only the dispatcher belongs in EXTRA_SRC. vec1.msc compiles vec1.c.

set "OPT_XTRA=%OPT_XTRA% -DSQLITE_ENABLE_VEC1"
if "%VEC1_AVX2%"=="1" (
    set "STATIC_EXTRA=%STATIC_EXTRA% vec1-dispatch.lo vec1-avx2.lo"
) else (
    set "STATIC_EXTRA=%STATIC_EXTRA% vec1-only.lo"
)
set STATIC_RULES=%STATIC_RULES% /f "%TOOLDIR%\vec1.msc"
exit /b 0
