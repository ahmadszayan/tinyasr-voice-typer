@echo off
setlocal
cd /d "%~dp0"

echo ==================================================
echo   TinyASR Voice Typer — Windows Setup
echo ==================================================
echo.

where python >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python 3.10+ not found. Please install Python from https://www.python.org/
    pause
    exit /b 1
)

if not exist ".venv" (
    echo [1/4] Creating Python virtual environment...
    python -m venv .venv
)

call .venv\Scripts\activate.bat

echo [2/4] Installing Python dependencies...
python -m pip install --upgrade pip
pip install -r requirements.txt

echo [3/4] Downloading default English TinyASR pack + Silero VAD (~35 MB)...
echo       (Install any of 74 other languages anytime in Settings -^> Languages,
echo        or run: python download_models.py en bn)
python download_models.py
if errorlevel 1 (
    echo [ERROR] Model download failed. Check internet connection and try again.
    pause
    exit /b 1
)

echo [4/4] Checking Rust compiler (cargo) to build native TinyASR engine...
where cargo >nul 2>nul
if errorlevel 1 (
    echo [NOTE] Rust/cargo is not installed.
    echo   Option A: Download the pre-built Portable release from GitHub Releases (no Rust needed)
    echo   Option B: Install Rust from https://rustup.rs/ and re-run setup.bat
    echo   Option C: Install tinyasr-python CLI from https://github.com/yshalsager/tinyasr-python
) else (
    echo Building rust_helper\target\release\tinyasr_helper.exe ...
    pushd rust_helper
    cargo build --release
    if errorlevel 1 (
        echo [WARN] Rust build failed. Check compiler output above.
    ) else (
        copy /Y target\release\tinyasr_helper.exe "%~dp0tinyasr_helper.exe" >nul
        echo [OK] tinyasr_helper.exe built and ready!
    )
    popd
)

echo.
echo Setup complete! Double-click run.bat to launch TinyASR Voice Typer.
echo.
echo Opening shortcut options (Start Menu / Desktop / Startup)...
".venv\Scripts\python.exe" create_shortcuts.py --gui
pause
