"""1-Click Auto-Update System via GitHub Releases.

Checks `https://api.github.com/repos/<owner>/<repo>/releases/latest`, compares
semantic versions, downloads either the standalone `TinyASR_Voice_Typer.exe`
(fastest 1-click swap on Windows) or the Windows Portable ZIP, verifies
integrity, and applies a clean swap-and-relaunch script on Windows.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from version import APP_VERSION, GITHUB_REPO


_ASSET = {
    "win32": "TinyASR_Voice_Typer.exe",
    "darwin": "TinyASR_Voice_Typer_macOS.dmg",
    "linux": "TinyASR_Voice_Typer_Linux_x64.tar.gz",
}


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


def _select_best_asset_url(assets: list[dict]) -> Optional[str]:
    """Pick the best 1-click asset for the current OS (preferring direct .exe on Windows)."""
    if sys.platform == "win32":
        for asset in assets:
            name = str(asset.get("name", "")).lower()
            if name == "tinyasr_voice_typer.exe":
                return str(asset.get("browser_download_url"))
        for asset in assets:
            name = str(asset.get("name", "")).lower()
            if name.endswith(".zip") and "windows" in name:
                return str(asset.get("browser_download_url"))
    elif sys.platform == "darwin":
        for asset in assets:
            name = str(asset.get("name", "")).lower()
            if name.endswith(".dmg"):
                return str(asset.get("browser_download_url"))
    else:
        for asset in assets:
            name = str(asset.get("name", "")).lower()
            if "linux" in name and (name.endswith(".tar.gz") or not "." in name):
                return str(asset.get("browser_download_url"))
    if assets:
        return str(assets[0].get("browser_download_url"))
    return None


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

    # The public release page is used first: GitHub's API allows only 60 requests an hour from one
    # internet address, and many homes and offices share one.
    agent = {"User-Agent": f"TinyASR-Voice-Typer/{current_version}"}
    page = f"https://github.com/{repo}/releases"
    dl_url: Optional[str] = None
    notes = ""
    try:
        with urllib.request.urlopen(urllib.request.Request(f"{page}/latest", headers=agent), timeout=timeout_s) as resp:
            html_url = resp.url
        if "/releases/tag/" not in html_url:
            raise ValueError("no release tag in the address")
        tag = html_url.rsplit("/", 1)[1]
        if is_newer_version(tag, current_version):
            url = f"{page}/download/{tag}/{_ASSET.get(sys.platform, _ASSET['linux'])}"
            try:
                with urllib.request.urlopen(urllib.request.Request(url, headers=agent, method="HEAD"), timeout=timeout_s):
                    dl_url = url
            except urllib.error.HTTPError:
                pass  # this system's file is not uploaded; the app offers the download page instead
    except (OSError, ValueError):
        req = urllib.request.Request(
            f"https://api.github.com/repos/{repo}/releases/latest", headers={"Accept": "application/vnd.github+json", **agent})
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        tag = str(data.get("tag_name", current_version))
        html_url = str(data.get("html_url", page))
        notes = str(data.get("body", "")).strip()
        dl_url = _select_best_asset_url(list(data.get("assets", [])))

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
    """Download release .exe or .zip into a temp folder and verify integrity."""
    stage_dir = Path(tempfile.mkdtemp(prefix="tinyasr_update_"))
    is_exe = download_url.lower().split("?")[0].endswith(".exe")
    out_path = stage_dir / ("TinyASR_Voice_Typer.exe" if is_exe else "update.zip")

    if progress_cb:
        progress_cb("Downloading update..." if is_exe else "Downloading update archive...")
    req = urllib.request.Request(download_url, headers={"User-Agent": f"TinyASR-Voice-Typer/{APP_VERSION}"})
    with urllib.request.urlopen(req, timeout=90.0) as resp, open(out_path, "wb") as fout:
        while True:
            chunk = resp.read(262144)
            if not chunk:
                break
            fout.write(chunk)

    if progress_cb:
        progress_cb("Verifying package integrity...")

    if is_exe:
        header = out_path.read_bytes()[:2]
        if header != b"MZ" or out_path.stat().st_size < 1024 * 1024:
            raise ValueError("Downloaded executable failed integrity check.")
        return out_path

    with zipfile.ZipFile(out_path, "r") as zf:
        if zf.testzip() is not None:
            raise ValueError("Downloaded update archive is corrupted.")
        extract_dir = stage_dir / "extracted"
        zf.extractall(extract_dir)
    nested = extract_dir / "TinyASR_Voice_Typer"
    return nested if nested.is_dir() else extract_dir


def apply_windows_update_and_restart(staged_path: Path, app_dir: Path) -> bool:
    """Spawn a detached PowerShell swap script on Windows that replaces app files & relaunches."""
    if sys.platform != "win32":
        return False
    ps_script = staged_path.parent / "apply_update.ps1"
    exe_target = app_dir / "TinyASR_Voice_Typer.exe"
    if staged_path.is_file() and staged_path.suffix.lower() == ".exe":
        ps_body = f"""
Start-Sleep -Milliseconds 1200
for ($i = 0; $i -lt 15; $i++) {{
    try {{
        Copy-Item -Path "{staged_path}" -Destination "{exe_target}" -Force -ErrorAction Stop
        break
    }} catch {{
        Start-Sleep -Milliseconds 500
    }}
}}
Start-Process -FilePath "{exe_target}" -WorkingDirectory "{app_dir}"
""".strip()
    else:
        relaunch = (
            f'Start-Process -FilePath "{exe_target}" -WorkingDirectory "{app_dir}"'
            if exe_target.exists()
            else f'Start-Process -FilePath "{app_dir / "run.bat"}" -WorkingDirectory "{app_dir}"'
        )
        ps_body = f"""
Start-Sleep -Milliseconds 1200
$src = "{staged_path}"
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
""".strip()

    # Windows PowerShell reads a script without this mark as ANSI and breaks paths such as C:\\Users\\বাংলা.
    ps_script.write_text(ps_body, encoding="utf-8-sig")
    # The new program must unpack itself, not reuse this one's temporary folder.
    env = {k: v for k, v in os.environ.items() if not k.startswith(("_PYI_", "_MEI"))}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    subprocess.Popen(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden", "-File", str(ps_script)],
        creationflags=subprocess.CREATE_NO_WINDOW,
        env=env,
    )
    return True
