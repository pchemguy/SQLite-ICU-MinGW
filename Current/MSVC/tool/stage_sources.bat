@echo off
:: ============================================================================
:: SCRIPT:  stage_sources.bat
:: PURPOSE: Stage one group of amalgamated sources for the driver or a hook.
:: USAGE:   call "%TOOLDIR%\stage_sources.bat" "caller" GUARD "source" ...
:: ARGS:    %1  Caller name used for source ownership and diagnostics.
::              Use "ext/misc" for stock sources or "%~nx0" in a hook.
::          %2  Guard suffix for the following source's initializer.
::              Use ROT for SQLITE_ENABLE_ROT.
::          %3  Literal C source path, absolute or relative to the caller's
::              working directory. The staged copy keeps the basename.
::          Supply one or more GUARD "source" pairs after the caller name.
:: INPUT:   TSRC points to an existing staging directory.
::          TCLSH_CMD and TOOLDIR select Jim and its companion tools.
:: OUTPUT:  Reserve staged basenames for this caller. Copy the group and check
::          all guards against their own initializers before patching. Bundle
::          the staged files. Publish the same guards and paths to OPT_XTRA and
::          EXTRA_SRC only on success. Preserve Jim's signed exit status.
:: EXAMPLE: Stage two stock extensions from SQLite's ext\misc directory.
::          call "%TOOLDIR%\stage_sources.bat" "ext/misc" CSV "csv.c" ROT "rot13.c"
::          if not "%ERRORLEVEL%"=="0" exit /b %ERRORLEVEL%
:: ============================================================================

setlocal EnableExtensions EnableDelayedExpansion

if "%~3"=="" goto :USAGE

set "OWNER=%~1"
set "SOURCES="
set "MISC_EXT="
set "PAIRS="
shift

:PAIR

if "%~1"=="" goto :READY
if "%~2"=="" goto :USAGE
set SOURCES=%SOURCES% "%~2"
set MISC_EXT=%MISC_EXT% "%~nx2"
set PAIRS=%PAIRS% %~1 "%~nx2"
set "OPT_XTRA=%OPT_XTRA% -DSQLITE_ENABLE_%~1"
set EXTRA_SRC=%EXTRA_SRC% ""%TSRC%\%~nx2""
shift
shift
goto :PAIR

:USAGE

echo %ERROR% "%OWNER%" requires GUARD "source" pairs. 1>&2
exit /b 1

:READY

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

set "STAGE=Patch MISC_EXT"
set "SCRIPT=patch_sqlite_misc_autoext.tcl"
echo:
echo %INFO% ========== %STAGE% ===========
"%TCLSH_CMD%" "%TOOLDIR%\%SCRIPT%" --expect-guards %PAIRS%
set "EXIT_STATUS=%ERRORLEVEL%"
if not "%EXIT_STATUS%"=="0" goto :FAILED

set "STAGE=Bundle MISC_EXT"
set "SCRIPT=bundle_extra_src.tcl"
echo:
echo %INFO% ========== %STAGE% ===========
"%TCLSH_CMD%" "%TOOLDIR%\%SCRIPT%" %MISC_EXT%
set "EXIT_STATUS=%ERRORLEVEL%"
if not "%EXIT_STATUS%"=="0" goto :FAILED

endlocal & set "OPT_XTRA=%OPT_XTRA%" & set "EXTRA_SRC=%EXTRA_SRC%" & exit /b 0

:FAILED

echo %ERROR% %STAGE% failed. "%OWNER%" ran "%TCLSH_CMD%" "%TOOLDIR%\%SCRIPT%" with exit code %EXIT_STATUS%. 1>&2
exit /b %EXIT_STATUS%
