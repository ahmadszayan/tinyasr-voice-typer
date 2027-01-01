"""Point the Scoop and WinGet manifests at a release, with hashes taken from the real files.

Usage: python scripts/update_manifests.py 1.3.0 <folder with release files> [repo root]
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

REPO = "ahmadszayan/tinyasr-voice-typer"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main(version: str, files: Path, root: Path) -> None:
    version = version.lstrip("v")
    base = f"https://github.com/{REPO}/releases/download/v{version}"

    scoop_path = root / "bucket" / "tinyasr-voice-typer.json"
    scoop = json.loads(scoop_path.read_text(encoding="utf-8"))
    name = "TinyASR_Voice_Typer_Windows_Portable.zip"
    scoop["version"] = version
    scoop["architecture"]["64bit"] = {"url": f"{base}/{name}", "hash": sha256(files / name)}
    scoop_path.write_text(json.dumps(scoop, indent=4, ensure_ascii=False) + "\n", encoding="utf-8")

    setup = "TinyASR_Voice_Typer_Setup.exe"
    for path in (root / "packaging" / "winget").glob("AhmadSZayan.TinyASRVoiceTyper*.yaml"):
        text = path.read_text(encoding="utf-8")
        text = re.sub(r"(?m)^PackageVersion: .*$", f"PackageVersion: {version}", text)
        text = re.sub(r"(InstallerUrl: ).*", rf"\g<1>{base}/{setup}", text)
        text = re.sub(r"(InstallerSha256: ).*", lambda m: m.group(1) + sha256(files / setup).upper(), text)
        text = re.sub(r"(ReleaseNotesUrl: ).*", rf"\g<1>https://github.com/{REPO}/releases/tag/v{version}", text)
        path.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main(sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3]) if len(sys.argv) > 3 else Path(__file__).resolve().parent.parent)
