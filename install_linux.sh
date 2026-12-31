#!/usr/bin/env bash
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$APP_DIR"

echo "============================================================"
echo "  TinyASR Voice Typer — Linux Setup (X11 & Wayland)"
echo "============================================================"
echo ""

# 1. Check Python 3.10+
if ! command -v python3 >/dev/null 2>&1; then
  echo "[ERROR] python3 not found. Please install Python 3.10+."
  exit 1
fi

# 2. Check recommended system utilities for focus-safe typing & audio
MISSING_DEPS=()
if [[ -n "${WAYLAND_DISPLAY:-}" ]]; then
  command -v wtype >/dev/null 2>&1 || MISSING_DEPS+=("wtype")
  command -v wl-copy >/dev/null 2>&1 || MISSING_DEPS+=("wl-clipboard")
else
  command -v xdotool >/dev/null 2>&1 || MISSING_DEPS+=("xdotool")
  command -v xclip >/dev/null 2>&1 || MISSING_DEPS+=("xclip")
fi
command -v ffmpeg >/dev/null 2>&1 || MISSING_DEPS+=("ffmpeg (optional, for MP3/OGG Drop-Zone)")

if (( ${#MISSING_DEPS[@]} > 0 )); then
  echo "[INFO] Recommended Linux packages not detected: ${MISSING_DEPS[*]}"
  echo "       Debian/Ubuntu: sudo apt install python3-tk libportaudio2 xdotool xclip wtype wl-clipboard ffmpeg"
  echo "       Arch Linux:    sudo pacman -S tk portaudio xdotool xclip wtype wl-clipboard ffmpeg"
  echo "       Fedora:        sudo dnf install python3-tkinter portaudio xdotool xclip wtype wl-clipboard ffmpeg"
  echo ""
fi

# 3. Create virtual environment
if [[ ! -d ".venv" ]]; then
  echo "[1/4] Creating Python virtual environment (.venv)..."
  python3 -m venv .venv
fi

echo "[2/4] Installing Python dependencies..."
.venv/bin/python -m pip install --upgrade pip -q
.venv/bin/python -m pip install -r requirements.txt

# 4. Build native Rust helper if cargo is installed
if command -v cargo >/dev/null 2>&1 && [[ -f "rust_helper/Cargo.toml" ]]; then
  echo "[3/4] Building native Rust TinyASR daemon (optional, fast <20ms startup)..."
  (cd rust_helper && cargo build --release) || echo "[WARN] Rust build skipped; will use tinyasr-python fallback."
else
  echo "[3/4] Rust cargo not found — skipping native build (tinyasr-python CLI fallback ready)."
fi

# 5. Download default English TinyASR model once
echo "[4/4] Downloading default English TinyASR pack (~35 MB, resumable + SHA-256 verified)..."
.venv/bin/python download_models.py en

# 6. Install XDG Desktop entry
DESKTOP_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
mkdir -p "$DESKTOP_DIR"
cat > "$DESKTOP_DIR/tinyasr-voice-typer.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=TinyASR Voice Typer
Comment=100% Offline Floating Voice Typing (74 Languages)
Exec="$APP_DIR/run_linux.sh"
Path=$APP_DIR
Terminal=false
Categories=Utility;AudioVideo;Accessibility;
StartupNotify=false
EOF
chmod +x "$APP_DIR/run_linux.sh"

echo ""
echo "[DONE] TinyASR Voice Typer is ready on Linux!"
echo "       Run now:  ./run_linux.sh"
echo "       Or launch 'TinyASR Voice Typer' from your application menu."
