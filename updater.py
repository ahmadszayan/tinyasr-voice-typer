"""1-Click Auto-Update System via GitHub Releases.

Checks `https://api.github.com/repos/<owner>/<repo>/releases/latest`, compares
semantic versions, downloads the Windows Portable ZIP, verifies integrity, and
applies a clean swap-and-relaunch script on Windows.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from version import APP_VERSION, GITHUB_REPO


@dataclass(frozen=True)
class UpdateInfo:
    current_version: str
    latest_version: str
    update_available: bool
    release_url: str
    download_url: Optional[str]
    notes: str


def parse_semver(ver: str) -> tuple[int, ...]:
    cleaned = ver.strip().lstrip("vV")
    parts = []
    for token in cleaned.split("."):
        num = "".join(ch for ch in token if ch.isdigit())
        parts.append(int(num) if num else 0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts[:3])


def is_newer_version(latest: str, current: str = APP_VERSION) -> bool:
    return parse_semver(latest) > parse_semver(current)


def check_for_updates(repo: str = GITHUB_REPO, current_version: str = APP_VERSION, timeout_s: float = 5.0) -> UpdateInfo:
    if not repo or "YOUR_USERNAME" in repo:
        return UpdateInfo(
            current_version=current_version,
            latest_version=current_version,
            update_available=False,
            release_url=f"https://github.com/{repo}/releases",
            download_url=None,
            notes="Set your GitHub owner/repo in version.py or config.json to enable live update checks.",
        )

    api_url = f"https://api.github.com/repos/{repo}/releases/latest"
    req = urllib.request.Request(
        api_url,
        headers={"Accept": "application/vnd.github+json", "User-Agent": f"TinyASR-Voice-Typer/{current_version}"},
    )
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    tag = str(data.get("tag_name", current_version))
    html_url = str(data.get("html_url", f"https://github.com/{repo}/releases"))
    notes = str(data.get("body", "")).strip()
    dl_url: Optional[str] = None
    for asset in data.get("assets", []):
        name = str(asset.get("name", "")).lower()
        if name.endswith(".zip") and "windows" in name:
            dl_url = str(asset.get("browser_download_url"))
            break
    if not dl_url and data.get("assets"):
        dl_url = str(data["assets"][0].get("browser_download_url"))

    return UpdateInfo(
        current_version=current_version,
        latest_version=tag.lstrip("vV"),
        update_available=is_newer_version(tag, current_version),
        release_url=html_url,
        download_url=dl_url,
        notes=notes,
    )


def download_and_stage_update(
    download_url: str,
    progress_cb: Optional[Callable[[str], None]] = None,
) -> Path:
    """Download release ZIP into a temp folder and verify it is a valid archive."""
    stage_dir = Path(tempfile.mkdtemp(prefix="tinyasr_update_"))
    zip_path = stage_dir / "update.zip"
    if progress_cb:
        progress_cb("Downloading update archive...")
    req = urllib.request.Request(download_url, headers={"User-Agent": f"TinyASR-Voice-Typer/{APP_VERSION}"})
    with urllib.request.urlopen(req, timeout=30.0) as resp, open(zip_path, "wb") as fout:
        fout.write(resp.read())

    if progress_cb:
        progress_cb("Verifying package integrity...")
    with zipfile.ZipFile(zip_path, "r") as zf:
        if zf.testzip() is not None:
            raise ValueError("Downloaded update archive is corrupted.")
        extract_dir = stage_dir / "extracted"
        zf.extractall(extract_dir)
    return extract_dir


def apply_windows_update_and_restart(extracted_dir: Path, app_dir: Path) -> bool:
    """Spawn a detached PowerShell swap script on Windows that replaces app files & relaunches."""
    if sys.platform != "win32":
        return False
    ps_script = extracted_dir.parent / "apply_update.ps1"
    exe_target = app_dir / "TinyASR-Voice-Typer.exe"
    relaunch = f'Start-Process -FilePath "{exe_target}"' if exe_target.exists() else f'Start-Process -FilePath "{app_dir / "run.bat"}"'
    ps_script.write_text(
        f"""
Start-Sleep -Milliseconds 900
$src = "{extracted_dir}"
$dst = "{app_dir}"
Get-ChildItem -Path $src -Recurse -File | ForEach-Object {{
    $rel = $_.FullName.Substring($src.Length).TrimStart('\\')
    if ($rel -notlike 'config.json' -and $rel -notlike 'user_data*' -and $rel -notlike 'models*') {{
        $destFile = Join-Path $dst $rel
        New-Item -ItemType Directory -Force -Path (Split-Path $destFile) | Out-Null
        Copy-Item -Path $_.FullName -Destination $destFile -Force
    }}
}}
{relaunch}
""".strip(),
        encoding="utf-8",
    )
    subprocess.Popen(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden", "-File", str(ps_script)],
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    return True
