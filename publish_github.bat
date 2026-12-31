@echo off
setlocal enabledelayedexpansion
echo ================================================================
echo   TinyASR Voice Typer - 1-Click GitHub Publish & Release Script
echo ================================================================
echo.

where git >nul 2>nul
if errorlevel 1 (
  echo [ERROR] Git is not installed. Download Git from https://git-scm.com/downloads
  pause
  exit /b 1
)

if not exist ".git" (
  echo [1/5] Initializing local Git repository (branch: main)...
  git init -b main
) else (
  echo [1/5] Existing Git repository detected.
)

echo [2/5] Checking .gitignore safety (models and user_data must stay local)...
findstr /C:"models/" .gitignore >nul 2>nul || echo models/>>.gitignore
findstr /C:"user_data/" .gitignore >nul 2>nul || echo user_data/>>.gitignore
findstr /C:"*.exe" .gitignore >nul 2>nul || echo *.exe>>.gitignore

set "REPO_URL="
for /f "delims=" %%i in ('git remote get-url origin 2^>nul') do set "REPO_URL=%%i"
if "%REPO_URL%"=="" (
  set /p REPO_URL="Enter your empty GitHub repo URL (e.g. https://github.com/USERNAME/tinyasr-voice-typer.git): "
  if "!REPO_URL!"=="" (
    echo [CANCELLED] No repository URL provided.
    exit /b 1
  )
  git remote add origin "!REPO_URL!"
) else (
  echo Remote origin: %REPO_URL%
)

set "TAG_VER=v1.0.0"
set /p INPUT_TAG="Release tag to publish [%TAG_VER%]: "
if not "%INPUT_TAG%"=="" set "TAG_VER=%INPUT_TAG%"

echo [3/5] Staging source files and creating commit...
git add .
git commit -m "Release %TAG_VER%: TinyASR Voice Typer (Windows, macOS, Linux)" || echo (Nothing new to commit)

echo [4/5] Creating tag %TAG_VER%...
git tag -f %TAG_VER%

echo [5/5] Pushing main branch and %TAG_VER% to GitHub...
echo This automatically triggers GitHub Actions to build Windows .exe, macOS .dmg, and Linux AppImage!
git push -u origin main
git push origin %TAG_VER%

echo.
echo [DONE] Published! Open your GitHub repository -> Actions / Releases tab to watch the builds.
pause
