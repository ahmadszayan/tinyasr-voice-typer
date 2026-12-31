@echo off
setlocal
echo Building lean 1-click TinyASR_Voice_Typer.exe (excluding test, dev, and unused modules)...

".venv\Scripts\python.exe" -c "from pathlib import Path; from create_shortcuts import generate_app_icon; generate_app_icon(Path('tinyasr.ico'))"

".venv\Scripts\pyinstaller.exe" ^
  --noconfirm --clean --onefile --windowed ^
  --optimize 2 ^
  --icon tinyasr.ico ^
  --collect-all tinyasr ^
  --exclude-module pytest ^
  --exclude-module _pytest ^
  --exclude-module pygments ^
  --exclude-module setuptools ^
  --exclude-module pkg_resources ^
  --exclude-module unittest ^
  --exclude-module pydoc ^
  --exclude-module doctest ^
  --exclude-module test ^
  --exclude-module tkinter.test ^
  --exclude-module lib2to3 ^
  --exclude-module hf_xet ^
  --exclude-module huggingface_hub ^
  --exclude-module PIL._avif ^
  --exclude-module PIL._webp ^
  --name TinyASR_Voice_Typer ^
  app.py

if exist "dist\TinyASR_Voice_Typer.exe" (
  copy /Y "dist\TinyASR_Voice_Typer.exe" "TinyASR_Voice_Typer.exe" >nul
  echo [DONE] Lean TinyASR_Voice_Typer.exe ready!
) else (
  echo [ERROR] Build failed.
  exit /b 1
)
