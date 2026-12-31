#!/usr/bin/env bash
# Build a single-file Linux AppImage for TinyASR Voice Typer (x86_64)
# Usage: ./packaging/linux/build_appimage.sh
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
APPDIR="$ROOT_DIR/build_appimage/TinyASR_Voice_Typer.AppDir"
OUT_APPIMAGE="$ROOT_DIR/TinyASR_Voice_Typer-x86_64.AppImage"

rm -rf "$APPDIR"
mkdir -p "$APPDIR/usr/bin/tinyasr"

# Copy Python application + optional native Rust daemon
cp "$ROOT_DIR"/*.py "$ROOT_DIR/config.json" "$ROOT_DIR/requirements.txt" "$ROOT_DIR/LICENSE" "$APPDIR/usr/bin/tinyasr/"
if [[ -x "$ROOT_DIR/rust_helper/target/release/tinyasr_helper" ]]; then
  cp "$ROOT_DIR/rust_helper/target/release/tinyasr_helper" "$APPDIR/usr/bin/tinyasr/"
fi

# Create AppRun entrypoint
cat > "$APPDIR/AppRun" << 'EOF'
#!/usr/bin/env bash
HERE="$(dirname "$(readlink -f "${0}")")"
APP_HOME="${XDG_DATA_HOME:-$HOME/.local/share}/tinyasr-voice-typer"
mkdir -p "$APP_HOME"
export PYTHONPATH="$HERE/usr/bin/tinyasr:${PYTHONPATH:-}"
exec python3 "$HERE/usr/bin/tinyasr/app.py" "$@"
EOF
chmod +x "$APPDIR/AppRun"

# Desktop entry & minimal SVG icon
cat > "$APPDIR/tinyasr-voice-typer.desktop" << 'EOF'
[Desktop Entry]
Type=Application
Name=TinyASR Voice Typer
Comment=100% Offline Floating Voice Typing (74 Languages)
Exec=AppRun
Icon=tinyasr-voice-typer
Categories=Utility;AudioVideo;Accessibility;
Terminal=false
EOF

cat > "$APPDIR/tinyasr-voice-typer.svg" << 'EOF'
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
  <rect width="64" height="64" rx="16" fill="#17181C"/>
  <rect x="26" y="14" width="12" height="24" rx="6" fill="#ECEEF2"/>
  <path d="M18 32a14 14 0 0 0 28 0" fill="none" stroke="#D96B52" stroke-width="4" stroke-linecap="round"/>
  <line x1="32" y1="46" x2="32" y2="52" stroke="#ECEEF2" stroke-width="4" stroke-linecap="round"/>
</svg>
EOF

if command -v appimagetool >/dev/null 2>&1; then
  ARCH=x86_64 appimagetool "$APPDIR" "$OUT_APPIMAGE"
  echo "[DONE] Built AppImage: $OUT_APPIMAGE"
else
  echo "[INFO] AppDir prepared at: $APPDIR"
  echo "       Install appimagetool (or run inside GitHub Actions) to pack $OUT_APPIMAGE."
fi
