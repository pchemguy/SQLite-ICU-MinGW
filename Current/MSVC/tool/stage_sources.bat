@echo off
:: ============================================================================
:: SCRIPT:  stage_sources.bat
:: PURPOSE: Stage one group of amalgamated sources for the driver or a hook.
:: USAGE:   call "%TOOLDIR%\stage_sources.bat" "caller" KIND "file" ...
:: ARGS:    %1  Caller name used for source ownership and diagnostics.
::              Use "ext/misc" for stock sources or "%~nx0" in a hook.
::          %2  Guard suffix for an extension (ROT for SQLITE_ENABLE_ROT),
::              --plain for C without registration, or --header for a local
::              include that the bundler will follow from a C source.
::          %3  Literal file path, absolute or relative to the caller's
::              working directory. The staged copy keeps the basename.
::          Include at least one .c root. Declare each basename once per
::          driver run. Include local headers by basename in this group.
:: INPUT:   TSRC points to an existing staging directory.
::          TCLSH_CMD and TOOLDIR select Jim and its companion tools.
:: OUTPUT:  Reserve staged basenames for this caller. Copy the group and check
::          all guards against their own initializers before patching. Bundle
::          all C sources and check declared includes. Publish OPT_XTRA,
::          EXTRA_SRC, PLAIN_SRC and STAGED_NAMES only on success. Preserve
::          Jim's signed exit status.
:: EXAMPLE: Stage two stock extensions from SQLite's ext\misc directory.
::          call "%TOOLDIR%\stage_sources.bat" "ext/misc" CSV "csv.c" ROT "rot13.c"
::          if not "%ERRORLEVEL%"=="0" exit /b %ERRORLEVEL%
:: ============================================================================

setlocal EnableExtensions EnableDelayedExpansion

set "OWNER=%~1"
if not defined OWNER goto :USAGE
set "SOURCES="
set "MISC_EXT="
set "HEADERS="
set "PAIRS="
shift

:PAIR

if "%~1"=="" goto :READY
if "%~2"=="" goto :USAGE
rem Ownership on disk permits retries. This list covers only the current run.
for %%F in (%STAGED_NAMES%) do if /i "%%~F"=="%~nx2" goto :DUPLICATE
set STAGED_NAMES=%STAGED_NAMES% "%~nx2"
set SOURCES=%SOURCES% "%~2"
if /i "%~1"=="--header" (
    if /i "%~x2"==".c" goto :BAD_HEADER
    set HEADERS=%HEADERS% "%~nx2"
    goto :NEXT_PAIR
)
if /i not "%~x2"==".c" goto :BAD_SOURCE
set MISC_EXT=%MISC_EXT% "%~nx2"
if /i "%~1"=="--plain" (
    set PLAIN_SRC=%PLAIN_SRC% ""%TSRC%\%~nx2""
) else (
    set PAIRS=%PAIRS% %~1 "%~nx2"
    set "OPT_XTRA=%OPT_XTRA% -DSQLITE_ENABLE_%~1"
    set EXTRA_SRC=%EXTRA_SRC% ""%TSRC%\%~nx2""
)

:NEXT_PAIR
shift
shift
goto :PAIR

:DUPLICATE
echo %ERROR% "%OWNER%" duplicate staged basename "%~nx2" for %~1 "%~2". 1>&2
exit /b 1

:BAD_HEADER
echo %ERROR% "%OWNER%" expected a local include for --header "%~2", got a C source. 1>&2
exit /b 1

:BAD_SOURCE
echo %ERROR% "%OWNER%" expected a .c source for %~1 "%~2". 1>&2
exit /b 1

:USAGE

echo %ERROR% "%OWNER%" requires KIND "file" pairs with at least one C source. 1>&2
exit /b 1

:READY

if not defined MISC_EXT goto :USAGE
set "STAGE=Copy MISC_EXT"
set "SCRIPT=copy_here.tcl"
echo %INFO% ========== %STAGE% ===========
"%TCLSH_CMD%" "%TOOLDIR%\%SCRIPT%" --files-to "%TSRC%" --owner "%OWNER%" %SOURCES%
set "EXIT_STATUS=%ERRORLEVEL%"
if not "%EXIT_STATUS%"=="0" goto :FAILED

cd /d "%TSRC%"
if not "%ERRORLEVEL%"=="0" (
    echo %ERROR% "%OWNER%" cannot enter "%TSRC%" for source preparation. 1>&2
    exit /b %ERRORLEVEL%
)

if not defined PAIRS goto :BUNDLE
set "STAGE=Patch MISC_EXT"
set "SCRIPT=patch_sqlite_misc_autoext.tcl"
echo:
echo %INFO% ========== %STAGE% ===========
"%TCLSH_CMD%" "%TOOLDIR%\%SCRIPT%" --expect-guards %PAIRS%
set "EXIT_STATUS=%ERRORLEVEL%"
if not "%EXIT_STATUS%"=="0" goto :FAILED

:BUNDLE

set "STAGE=Bundle MISC_EXT"
set "SCRIPT=bundle_extra_src.tcl"
if defined HEADERS (
    set "SCRIPT=bundle_staged.tcl"
    set MISC_EXT=%MISC_EXT% --headers %HEADERS%
)
echo:
echo %INFO% ========== %STAGE% ===========
"%TCLSH_CMD%" "%TOOLDIR%\%SCRIPT%" %MISC_EXT%
set "EXIT_STATUS=%ERRORLEVEL%"
if not "%EXIT_STATUS%"=="0" goto :FAILED

endlocal & set "OPT_XTRA=%OPT_XTRA%" & set "EXTRA_SRC=%EXTRA_SRC%" & set "PLAIN_SRC=%PLAIN_SRC%" & set STAGED_NAMES=%STAGED_NAMES%& exit /b 0

:FAILED

echo %ERROR% %STAGE% failed. "%OWNER%" ran "%TCLSH_CMD%" "%TOOLDIR%\%SCRIPT%" with exit code %EXIT_STATUS%. 1>&2
exit /b %EXIT_STATUS%
