@echo off

::
:: Extracts archive using 7z.
::
:: %~1 - NAME - User-friendly name shown in logging.
:: %~2 - FLAG - Absolute Path to a file or directory within %~4.
::              If it already exists on disk, skip extraction.
:: %~3 - SRC  - Absolute archive path - MUST exist.
:: %~4 - DST  - Extraction directory path - MUST exist.
::
:: Archive content is extracted into %~4.
::
:: %~2 FLAG is assumed to not include version suffix even if archive content
:: naming convention uses one. For example, for zlib.tar.gz verion 1.4 expect
::     - "zlib-1.4" - top-level container;
::     - "zlib-1.4/win32/Makefile.msc" - probe inside archive;
::     - "zlib/win32/Makefile.msc" - %~2 FLAG, probe on disk - version suffix
::        is stripped after extraction.
::   
:: The script tests for possible presense of version suffix in top-level path
:: element of archive member corresponding to the on-disk %~2 FLAG {extensions
:: are not supported} and derives archive PROBE, e.g.:
::     - "zlib.EXT/win32/Makefile.msc" would yield "zlib*.EXT/win32/Makefile.msc".
::
:: Archive must pass the test with the derived PROBE or fail otherwise.
:: When top-level path element in archive includes version suffix, rename
:: it automaticaly to match the FLAG.
::
:: XSTARTED="%~4/%~nx3.part" marks an interrupted in-place extraction for retry.

:: ============================================================================ MAIN BEGIN
:: ============================================================================
:MAIN

setlocal EnableExtensions EnableDelayedExpansion

set "EXIT_STATUS=0"

call :COLOR_SCHEME

call :WHERE_CLI "7z.exe" "7Zip" || (
    set "EXIT_STATUS=!ERRORLEVEL!"
    echo %ERROR% 7zip not found...
    exit /b !EXIT_STATUS!
)

echo:
echo --------------------------------------------------------------------------------
echo %WARN% Processing %NAME% archive using 7z.
echo:

call :PARSE_ARGS %* || (
    set "EXIT_STATUS=1"
    goto :EXTRACT_EXIT
)

if exist "%DST%/%FLAG%" if not exist "%XSTARTED%" (
    set "EXIT_STATUS=0"
    echo %INFO% OK - PRESENT - "%DST%/%FLAG%".
    echo %INFO% OK - ABSENT  - "%XSTARTED%".
    echo %OKOK% ===== Using previously extracted %NAME% =====
    goto :EXTRACT_EXIT
)

echo %INFO% ===== Check %NAME% archive for presence of the probe =====
echo:

:: Check for and set on disk interruption flag.

if exist "%XSTARTED%" (
    echo %WARN% Found "%XSTARTED%" flag. Prior extraction was interrupted. Overwriting.
) else (
    echo: >"%XSTARTED%"
)

:: Handle nested TAR archive.

call :HANDLE_TAR "%SRC%" || (
    set "EXIT_STATUS=!ERRORLEVEL!"
    goto :EXTRACT_EXIT
)

:: Test archive for presence of probe.

call :ARCHIVE_PROBE || (
    set "EXIT_STATUS=1"
    goto :EXTRACT_EXIT
)

echo %INFO% ===== Extract %NAME% archive =====
echo:

7z x "%SRC%" -y -o"%DST%"
set "EXIT_STATUS=%ERRORLEVEL%"
if "%EXIT_STATUS%"=="0" (
    echo %INFO% Extracted %NAME%.
) else (
    echo %ERROR% Failed to extract %NAME%. Error Code: %EXIT_STATUS%.
    goto :EXTRACT_EXIT
)

:: Check file flag in extracted archive on disk.

if not exist "%DST%/%ARCH_FLAG%" (
    set "EXIT_STATUS=1"
    echo %ERROR% Extraction failed. "%DST%/%ARCH_FLAG%" not found.
    goto :EXTRACT_EXIT
)

:: Rename temporary FSO.

if /i not "%ARCH_LEAD%"=="%FLAG_LEAD%" (
    move "%DST%/%ARCH_LEAD%" "%DST%/%FLAG_LEAD%"
    set "EXIT_STATUS=!ERRORLEVEL!"
    if not "!EXIT_STATUS!"=="0" (
        echo %ERROR% Failed to rename "%DST%/%ARCH_LEAD%" to "%DST%/%FLAG_LEAD%".
        goto :EXTRACT_EXIT
    )
)

:: Check file flag in extracted archive on disk after rename.

if not exist "%DST%/%FLAG%" (
    set "EXIT_STATUS=1"
    echo %ERROR% Extraction failed. "%DST%/%FLAG%" not found.
    goto :EXTRACT_EXIT
)

:: Delete XSTARTED

del /q "%XSTARTED:/=\%" || (
    set "EXIT_STATUS=1"
    echo %ERROR% Extraction failed. Failed to delete flag "%XSTARTED%".
    goto :EXTRACT_EXIT
)

if exist "%XSTARTED%" (
    set "EXIT_STATUS=1"
    echo %ERROR% Extraction failed. Failed to delete flag "%XSTARTED%".
    goto :EXTRACT_EXIT
)

:EXTRACT_EXIT

echo:
echo %WARN% Completed %NAME% archive extraction.
echo --------------------------------------------------------------------------------
echo:

if not defined EXIT_STATUS (set "EXIT_STATUS=0")
endlocal & exit /b %EXIT_STATUS%
:: ============================================================================
:: ============================================================================ MAIN END


:: ############################################################################
:: ############################################################################
:: ############################################################################


:: ============================================================================ PARSE_ARGS BEGIN
:: ============================================================================
:PARSE_ARGS

set "_EXIT_STATUS=0"

set "NAME=%~1"
set "SRC=%~3"
set "SRC=%SRC:\=/%"
set "DST=%~4"
set "DST=%DST:\=/%"
set "FLAG=%~2"
set "FLAG=%FLAG:\=/%"
set "FLAG=!FLAG:%DST%/=!"
set "XSTARTED=%DST%/%~nx3.part"

echo %INFO% ----------------------------------------------------------------------
echo %INFO% CLI arguments:
echo %INFO%
echo %INFO% %*
echo %INFO% ----------------------------------------------------------------------

if "%~4"=="" (
    set "_EXIT_STATUS=1"
    echo %ERROR% Missing required parameters.
    echo %INFO%  USAGE: call %~nx0 "NAME" "FLAG" "SRC" "DST"
    goto :PARSE_ARGS_EXIT
)

if not exist "%SRC%" (
    set "_EXIT_STATUS=1"
    echo %ERROR% Archive "%SRC%" not found.
    goto :PARSE_ARGS_EXIT
)

if exist "%SRC%/" (
    set "_EXIT_STATUS=1"
    echo %ERROR% Expected an archive file, not a directory: "%SRC%".
    goto :PARSE_ARGS_EXIT
)

if not exist "%DST%\." (
    set "_EXIT_STATUS=1"
    echo %ERROR% Output directory "%DST%" not found.
    goto :PARSE_ARGS_EXIT
)

set "VARS_TITLE=Main VARS:"
call :CHECK_VARS "NAME" "FLAG" "SRC" "DST" "XSTARTED"
set "VARS_TITLE="

:PARSE_ARGS_EXIT

if not defined _EXIT_STATUS (set "_EXIT_STATUS=0")
exit /b %_EXIT_STATUS%
:: ============================================================================
:: ============================================================================ PARSE_ARGS END


:: ============================================================================ HANDLE_TAR BEGIN
:: ============================================================================
:HANDLE_TAR

:: Handles nested TAR archive as 7z does not do it transparently.
::
:: %~1 - SRC  - Absolute archive path - MUST exist.

set "_EXIT_STATUS=0"

:: If not a nested TAR archive skip further processing.

set "_SRC=%~dpn1"
if /i not "%_SRC:~-4%"==".tar" (
    echo:
    echo %INFO% Not a nested tar archive.
    set "_SRC="
    goto :HANDLE_TAR_EXIT
)
set "_SRC="

:: For a nested TAR, uncompress the outer layer and place the tar file
:: next to the source.

echo %INFO% Uncompressing the outer layer of a nested TAR archive.

:: A failed outer extraction must stop before the listing or inner probe.
7z x "%~1" -y -o"%~dp1"  || (
    set "_EXIT_STATUS=!ERRORLEVEL!"
    echo %ERROR% Failed to uncompress outer layer of "%SRC%".
    goto :HANDLE_TAR_EXIT
)

:: For a nested TAR, name of the tar file may contain the same version suffix
:: as the container dir inside. Update SRC to point to actual .tar file name. 

set "CLI7Z=7z.exe l -ba"
for /f "usebackq tokens=6 delims= " %%A in (`%CLI7Z% "%SRC%"`) do (
    set "SRC=%~dp1%%A"
)
echo %INFO% Updated SRC: "%SRC%".

:HANDLE_TAR_EXIT

set "_SRC="

if not defined _EXIT_STATUS (set "_EXIT_STATUS=0")
exit /b %_EXIT_STATUS%
:: ============================================================================
:: ============================================================================ HANDLE_TAR END


:: ============================================================================ ARCHIVE_PROBE BEGIN
:: ============================================================================
:ARCHIVE_PROBE

set "_EXIT_STATUS=0"

::                                           LEAD + TAIL
:: Split path like zlib/win32/Makefile.msc = zlib + win32/Makefile.msc

set "FLAG_LEAD="
set "FLAG_TAIL="
for /f "usebackq tokens=1,* delims=/" %%P in ('%FLAG%') do (
    set "FLAG_LEAD=%%~P"
    set "FLAG_TAIL=%%~Q"
)

set "PROBE=%FLAG_LEAD%*"
if defined FLAG_TAIL (set "PROBE=%PROBE%/%FLAG_TAIL%")

:: Probe archive for presence of the flag member.

set "ARCH_LEAD="
set "ARCH_TAIL="

:: Probe is pattern like zlib*/win32/Makefile.msc
::                                                       LEAD     + TAIL
:: Split archive path like zlib-1.4/win32/Makefile.msc = zlib-1.4 + win32/Makefile.msc

set "CLI7Z=7z.exe l -ba"
for /f "usebackq tokens=6 delims= " %%A in (`%CLI7Z% "%SRC%" "%PROBE%"`) do (
    set "LINE=%%A"
    set "LINE=!LINE:\=/!"
    for /f "usebackq tokens=1,* delims=/" %%L in ('!LINE!') do (
        set "ARCH_LEAD=%%~L"
        set "ARCH_TAIL=%%~M"
    )
)

if defined ARCH_LEAD (
    set "_EXIT_STATUS=0"
    if defined ARCH_TAIL (
        set "ARCH_FLAG=%ARCH_LEAD%/%ARCH_TAIL%"
    ) else (
        set "ARCH_FLAG=%ARCH_LEAD%"
    )
    echo %INFO% "!ARCH_FLAG!" found inside "%SRC%".
) else (
    set "_EXIT_STATUS=1"
    echo %ERROR% "%PROBE%" not found inside "%SRC%".
)

:: set "VARS_TITLE=Archive probe components"
:: call :CHECK_VARS "PROBE" "FLAG_LEAD" "FLAG_TAIL" "ARCH_LEAD" "ARCH_TAIL"
:: echo:
:: set "VARS_TITLE="

if not defined _EXIT_STATUS (set "_EXIT_STATUS=0")
exit /b %_EXIT_STATUS%
:: ============================================================================
:: ============================================================================ ARCHIVE_PROBE END


:: ============================================================================ CHECK_VARS BEGIN
:: ============================================================================
:CHECK_VARS
:: 
:: Accepts variable number of variable name candidates. For each name reports,
:: if the corresponding variable is undefined or its value, if defined.
:: Set VARS_TITLE before calling to replace default title.

setlocal

set "PAD10=          "
set "WIDTH=25"
if not defined VARS_TITLE (set "VARS_TITLE=Checking environment variables:")

echo:
echo ----------------------------------------------------------------------
echo %WARN% %VARS_TITLE%
echo %INFO%

:NEXT_VAR

if "%~1"=="" goto :CHECK_VARS_EXIT

set "VAR_LABEL=%~1=%PAD10%%PAD10%%PAD10%%PAD10%"
set "VAR_LABEL=!VAR_LABEL:~0,%WIDTH%!"

if defined %~1 (
    echo %INFO% %VAR_LABEL% `!%~1!`
) else (
    echo %WARN% %VAR_LABEL% not defined.
)
shift & goto :NEXT_VAR

:CHECK_VARS_EXIT

echo ----------------------------------------------------------------------
echo:

endlocal & exit /b 0
:: ============================================================================
:: ============================================================================ CHECK_VARS END


:: ============================================================================ WHERE_CLI BEGIN
:: ============================================================================
:WHERE_CLI
:: ---------------------------------------------------------------------
:: %1 - Tool for `where` command, e.g., "link.exe"
:: %2 - Label for stdout message, e.g., "LINK_EXE"
:: %3 - If TRUE, treat as optional dependency {WARN, not ERROR}.
:: ---------------------------------------------------------------------

set "_EXIT_STATUS=0"
set "TOOL=%~1"
set "PAD10=          "
set "WIDTH=15"
set "TOOL_LABEL=%~2=%PAD10%%PAD10%%PAD10%%PAD10%"
set "TOOL_LABEL=!TOOL_LABEL:~0,%WIDTH%!"
if /i "%~3"=="TRUE" (
    set "LEVEL=%WARN%"
) else (
    set "LEVEL=%ERROR%"
)

set "CLIPATH="
set "CLIDIR="
for /f "usebackq delims=" %%I in (`where "%TOOL%" 2^>nul`) do (
    if "!CLIPATH!"=="" (
        set "CLIPATH=%%~I"
        set "CLIDIR=%%~dpI"
    )
)
if defined CLIPATH (
    echo %INFO% %TOOL_LABEL% %CLIPATH%
) else (
    echo %LEVEL% %TOOL_LABEL% is not found.
    set "_EXIT_STATUS=1"
)
if /i "%~3"=="TRUE" (set "_EXIT_STATUS=0")

if not defined _EXIT_STATUS (set "_EXIT_STATUS=0")
exit /b %_EXIT_STATUS%
:: ============================================================================
:: ============================================================================ WHERE_CLI END


:: ============================================================================ COLOR_SCHEME BEGIN
:: ============================================================================
:COLOR_SCHEME
:: ---------------------------------------------------------------------
:: Color Scheme (with NOCOLOR fallback)
:: ---------------------------------------------------------------------

if defined _ARG_NOCOLOR set "NOCOLOR=1"
if defined NO_COLOR set "NOCOLOR=1"
if defined NOCOLOR (
    set  "INFO= [INFO]  "
    set  "OKOK= [-OK-]  "
    set  "WARN= [WARN]  "
    set "ERROR= [ERROR] "
) else (
    set  "INFO=[100;92m [INFO]  [0m"
    set  "OKOK=[103;94m [-OK-]  [0m"
    set  "WARN=[106;35m [WARN]  [0m"
    set "ERROR=[105;34m [ERROR] [0m"
)

exit /b 0
:: ============================================================================
:: ============================================================================ COLOR_SCHEME END
