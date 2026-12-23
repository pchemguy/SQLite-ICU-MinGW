@echo off
:: ============================================================================
:: SCRIPT:  stage_sources.bat
:: PURPOSE: Stage one group of amalgamated sources for the driver or a hook.
:: USAGE:   call "%TOOLDIR%\stage_sources.bat" "caller"
:: INPUT:   SOURCES lists quoted input paths. MISC_EXT lists their basenames.
::          TSRC exists. TCLSH_CMD and TOOLDIR select Jim and the Tcl tools.
:: OUTPUT:  Checked copies, initializer registrations and bundled sources.
::          Stop at the first failed step and preserve Jim's signed exit code.
:: ============================================================================
setlocal EnableExtensions DisableDelayedExpansion

set "STAGE=Copy MISC_EXT"
set "SCRIPT=copy_here.tcl"
echo %INFO% ========== %STAGE% ===========
"%TCLSH_CMD%" "%TOOLDIR%\%SCRIPT%" --files-to "%TSRC%" %SOURCES%
set "STATUS=%ERRORLEVEL%"
if not "%STATUS%"=="0" goto :FAILED

cd /d "%TSRC%"
if not "%ERRORLEVEL%"=="0" (
    echo %ERROR% "%~1" cannot enter "%TSRC%" for source preparation. 1>&2
    exit /b %ERRORLEVEL%
)

set "STAGE=Patch MISC_EXT"
set "SCRIPT=patch_sqlite_misc_autoext.tcl"
echo:
echo %INFO% ========== %STAGE% ===========
"%TCLSH_CMD%" "%TOOLDIR%\%SCRIPT%" %MISC_EXT%
set "STATUS=%ERRORLEVEL%"
if not "%STATUS%"=="0" goto :FAILED

set "STAGE=Bundle MISC_EXT"
set "SCRIPT=bundle_extra_src.tcl"
echo:
echo %INFO% ========== %STAGE% ===========
"%TCLSH_CMD%" "%TOOLDIR%\%SCRIPT%" %MISC_EXT%
set "STATUS=%ERRORLEVEL%"
if not "%STATUS%"=="0" goto :FAILED
exit /b 0

:FAILED
echo %ERROR% %STAGE% failed. "%~1" ran "%TCLSH_CMD%" "%TOOLDIR%\%SCRIPT%" with exit code %STATUS%. 1>&2
exit /b %STATUS%
