#!/usr/bin/env bash
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$APP_DIR"

if [[ -x ".venv/bin/python" ]]; then
  exec ".venv/bin/python" "$APP_DIR/app.py" "$@"
else
  exec python3 "$APP_DIR/app.py" "$@"
fi
