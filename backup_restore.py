"""1-Click Settings & Personal Memory Backup / Restore (`.tinyasr-backup`).

Creates a portable, self-contained ZIP archive containing `config.json`,
`user_data/memory.json` (Personal Lexicon + Spelling Memory),
`user_data/training/manifest.jsonl`, `user_data/stats.json`,
`user_data/voice_macros.json`, and `user_data/clipboard_ring.json` —
intentionally excluding bulky `.tzf` model binaries so backups stay tiny.
"""

from __future__ import annotations

import datetime as _dt
import json
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from version import APP_VERSION

BACKUP_MANIFEST_NAME = "backup_manifest.json"
ALLOWED_RESTORE_FILES = {
    "config.json",
    "user_data/memory.json",
    "user_data/training/manifest.jsonl",
    "user_data/stats.json",
    "user_data/voice_macros.json",
    "user_data/clipboard_ring.json",
}

_JSON_RESTORE_FILES = {
    "config.json",
    "user_data/memory.json",
    "user_data/stats.json",
    "user_data/voice_macros.json",
    "user_data/clipboard_ring.json",
}


@dataclass(frozen=True)
class BackupSummary:
    archive_path: Path
    files_included: list[str]
    size_bytes: int


def create_backup(
    config_path: Path,
    user_data_dir: Path,
    out_path: Optional[Path] = None,
) -> BackupSummary:
    """Export settings, Personal Lexicon, macros, clipboard ring, stats, and memory."""
    config_path = Path(config_path)
    user_data_dir = Path(user_data_dir)
    if out_path is None:
        stamp = _dt.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        out_path = user_data_dir / f"tinyasr_backup_{stamp}.tinyasr-backup"
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    candidates = [
        (config_path, "config.json"),
        (user_data_dir / "memory.json", "user_data/memory.json"),
        (user_data_dir / "training" / "manifest.jsonl", "user_data/training/manifest.jsonl"),
        (user_data_dir / "stats.json", "user_data/stats.json"),
        (user_data_dir / "voice_macros.json", "user_data/voice_macros.json"),
        (user_data_dir / "clipboard_ring.json", "user_data/clipboard_ring.json"),
    ]

    included: list[str] = []
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for src, arcname in candidates:
            if src.exists() and src.is_file():
                zf.write(src, arcname)
                included.append(arcname)
        manifest = {
            "app_version": APP_VERSION,
            "created_at": _dt.datetime.now().isoformat(timespec="seconds"),
            "files": included,
        }
        zf.writestr(BACKUP_MANIFEST_NAME, json.dumps(manifest, indent=2))

    return BackupSummary(
        archive_path=out_path,
        files_included=included,
        size_bytes=out_path.stat().st_size,
    )


def restore_backup(
    archive_path: Path,
    config_path: Path,
    user_data_dir: Path,
) -> list[str]:
    """Safely validate and restore settings & personal memory from a `.tinyasr-backup` archive.

    Guards against Zip-Slip path traversal by strictly allowing only whitelisted files.
    Returns the list of restored relative file names.
    """
    archive_path = Path(archive_path)
    if not archive_path.exists():
        raise FileNotFoundError(f"Backup archive not found: {archive_path}")

    restored: list[str] = []
    with zipfile.ZipFile(archive_path, "r") as zf:
        names = set(zf.namelist())
        if BACKUP_MANIFEST_NAME not in names:
            raise ValueError("Invalid TinyASR backup archive (missing backup_manifest.json).")

        for arcname in sorted(names):
            if arcname not in ALLOWED_RESTORE_FILES:
                continue
            raw = zf.read(arcname)
            if arcname in _JSON_RESTORE_FILES:
                json.loads(raw.decode("utf-8"))
            if arcname == "config.json":
                dst = config_path
            else:
                rel = arcname.removeprefix("user_data/")
                dst = user_data_dir / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(raw)
            restored.append(arcname)

    return restored
