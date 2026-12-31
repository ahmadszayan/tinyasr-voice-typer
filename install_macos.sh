#!/usr/bin/env bash
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$APP_DIR"

echo "============================================================"
echo "  TinyASR Voice Typer — macOS Setup (Apple Silicon & Intel)"
echo "============================================================"
echo ""

if ! command -v python3 >/dev/null 2>&1; then
  echo "[ERROR] python3 not found. Install via Homebrew: brew install python@3.11 python-tk@3.11"
  exit 1
fi

if command -v brew >/dev/null 2>&1; then
  brew list portaudio >/dev/null 2>&1 || echo "[INFO] Tip: brew install portaudio ffmpeg"
fi

if [[ ! -d ".venv" ]]; then
  echo "[1/4] Creating Python virtual environment (.venv)..."
  python3 -m venv .venv
fi

echo "[2/4] Installing Python dependencies..."
.venv/bin/python -m pip install --upgrade pip -q
.venv/bin/python -m pip install -r requirements.txt

if command -v cargo >/dev/null 2>&1 && [[ -f "rust_helper/Cargo.toml" ]]; then
  echo "[3/4] Building native Rust TinyASR warm daemon for macOS..."
  (cd rust_helper && cargo build --release) || echo "[WARN] Rust build skipped; using tinyasr-python CLI fallback."
else
  echo "[3/4] Rust cargo not found — skipping native build."
fi

echo "[4/4] Downloading default English TinyASR pack (~35 MB, resumable + SHA-256 verified)..."
.venv/bin/python download_models.py en
chmod +x "$APP_DIR/run_macos.sh"

echo ""
echo "[DONE] TinyASR Voice Typer is ready on macOS!"
echo "       Grant Accessibility permission (System Settings -> Privacy & Security -> Accessibility)"
echo "       so TinyASR can paste dictated text into any app."
echo "       Run now: ./run_macos.sh"
