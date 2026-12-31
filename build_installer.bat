@echo off
setlocal
echo Building Windows 1-Click Installer (TinyASR_Setup.exe) via Inno Setup...

if not exist "TinyASR_Voice_Typer.exe" (
  echo Portable .exe not found yet. Building lean .exe first...
  call build_exe.bat
  if errorlevel 1 exit /b 1
)

set "ISCC_BIN="
where iscc >nul 2>nul && set "ISCC_BIN=iscc"
if "%ISCC_BIN%"=="" if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC_BIN=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if "%ISCC_BIN%"=="" if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" set "ISCC_BIN=%ProgramFiles%\Inno Setup 6\ISCC.exe"

if "%ISCC_BIN%"=="" (
  echo [INFO] Inno Setup 6 is not installed locally.
  echo GitHub Actions (.github/workflows/release.yml) compiles TinyASR_Setup.exe automatically on tag push,
  echo or install Inno Setup 6 from https://jrsoftware.org/isdl.php and re-run build_installer.bat.
  exit /b 0
)

"%ISCC_BIN%" "packaging\windows\TinyASR_Installer.iss"
if errorlevel 1 exit /b 1
echo [DONE] TinyASR_Setup.exe compiled successfully!
