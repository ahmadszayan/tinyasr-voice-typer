"""Portable USB Mode (`--portable` or `portable.flag` next to executable).

When Portable Mode is active, all configuration (`config.json`), cached language
models (`models/`), personal memory/training data (`user_data/`), and meeting
transcripts stay self-contained inside the portable directory so the user can
carry TinyASR Voice Typer on any USB flash drive across Windows, Linux, or macOS.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class RuntimePaths:
    portable: bool
    root_dir: Path
    config_path: Path
    models_dir: Path
    user_data_dir: Path
    meetings_dir: Path


def resolve_runtime_paths(base_dir: Path, force_portable: bool = False) -> RuntimePaths:
    """Resolve storage paths for standard or Portable USB mode."""
    base = Path(base_dir).resolve()
    is_portable = bool(force_portable or (base / "portable.flag").exists())

    if is_portable:
        data_root = base / "PortableData"
        return RuntimePaths(
            portable=True,
            root_dir=data_root,
            config_path=data_root / "config.json",
            models_dir=data_root / "models",
            user_data_dir=data_root / "user_data",
            meetings_dir=data_root / "user_data" / "meetings",
        )

    return RuntimePaths(
        portable=False,
        root_dir=base,
        config_path=base / "config.json",
        models_dir=base / "models",
        user_data_dir=base / "user_data",
        meetings_dir=base / "user_data" / "meetings",
    )


def ensure_portable_layout(paths: RuntimePaths) -> None:
    """Ensure all required directories exist in Portable or Standard mode."""
    paths.root_dir.mkdir(parents=True, exist_ok=True)
    paths.models_dir.mkdir(parents=True, exist_ok=True)
    paths.user_data_dir.mkdir(parents=True, exist_ok=True)
    paths.meetings_dir.mkdir(parents=True, exist_ok=True)
