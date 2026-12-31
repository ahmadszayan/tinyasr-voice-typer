#!/usr/bin/env bash
set -euo pipefail

echo "================================================================"
echo "  TinyASR Voice Typer - 1-Click GitHub Publish & Release Script"
echo "================================================================"

if ! command -v git >/dev/null 2>&1; then
  echo "[ERROR] git is not installed."
  exit 1
fi

if [ ! -d ".git" ]; then
  echo "[1/5] Initializing local Git repository (branch: main)..."
  git init -b main
else
  echo "[1/5] Existing Git repository detected."
fi

for entry in "models/" "user_data/" "*.exe"; do
  grep -qxF "$entry" .gitignore 2>/dev/null || echo "$entry" >> .gitignore
done

ORIGIN_URL="$(git remote get-url origin 2>/dev/null || true)"
if [ -z "$ORIGIN_URL" ]; then
  read -r -p "Enter your empty GitHub repo URL (e.g. https://github.com/USERNAME/tinyasr-voice-typer.git): " ORIGIN_URL
  if [ -z "$ORIGIN_URL" ]; then
    echo "[CANCELLED] No repository URL provided."
    exit 1
  fi
  git remote add origin "$ORIGIN_URL"
fi

read -r -p "Release tag to publish [v1.0.0]: " TAG_VER
TAG_VER="${TAG_VER:-v1.0.0}"

git add .
git commit -m "Release ${TAG_VER}: TinyASR Voice Typer (Windows, macOS, Linux)" || true
git tag -f "$TAG_VER"
git push -u origin main
git push origin "$TAG_VER"

echo "[DONE] Published ${TAG_VER}! Check GitHub -> Actions / Releases."
