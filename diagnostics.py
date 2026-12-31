"""Privacy-Safe 1-Click Diagnostics Bundle for GitHub Issue Reports.

Collects OS, display server, Python/Rust backend, installed language packs,
and sanitized error metadata — strictly EXCLUDING personal transcripts,
Personal Lexicon, snippets, or user_data contents.
"""

from __future__ import annotations

import os
import platform
import sys
from pathlib import Path
from typing import Iterable, Optional

from asr_engine import detect_backend, find_rust_helper, find_tinyasr_cli
from download_models import is_tinylid_installed
from version import APP_VERSION


def build_diagnostics_report(
    models_dir: Path,
    cfg: dict,
    recent_errors: Optional[Iterable[str]] = None,
) -> str:
    """Return a privacy-safe Markdown diagnostics block ready to paste into GitHub Issues."""
    sys_name = platform.system()
    display_srv = "Win32"
    if sys.platform.startswith("linux"):
        display_srv = "Wayland" if os.environ.get("WAYLAND_DISPLAY") else "X11"
    elif sys.platform == "darwin":
        display_srv = "macOS Quartz"

    installed_tzf = []
    if models_dir.exists():
        installed_tzf = sorted(p.name for p in models_dir.glob("*.tzf"))

    backend = detect_backend(cfg.get("backend", "auto"))
    rust_present = bool(find_rust_helper())
    cli_present = bool(find_tinyasr_cli())
    lid_ready = is_tinylid_installed(models_dir)
    par_ready = (models_dir / "tinypar.tpar").exists()

    lines = [
        "### TinyASR Voice Typer Diagnostics (Privacy-Safe)",
        f"- **App Version:** `v{APP_VERSION}`",
        f"- **OS / Arch:** `{sys_name} {platform.release()} ({platform.machine()})`",
        f"- **Display Server:** `{display_srv}`",
        f"- **Python:** `{sys.version.split()[0]}`",
        f"- **ASR Backend:** `{backend}` (Rust daemon: `{rust_present}`, CLI: `{cli_present}`)",
        f"- **Active Language / Profile:** `{cfg.get('language', 'en')}` / `{cfg.get('dictation_profile', 'chat')}`",
        f"- **Installed Packs ({len(installed_tzf)}):** `{', '.join(installed_tzf) if installed_tzf else 'none'}`",
        f"- **Optional Models:** `TinyLID={lid_ready}`, `TinyPAR={par_ready}`",
        f"- **Audio DSP:** `noise_filter={cfg.get('noise_filter', 'balanced')}`, `audio_ducking={cfg.get('auto_audio_ducking', True)}`",
        f"- **Typing Mode:** `{cfg.get('typing_mode', 'clipboard')}`, `modifier_guard={cfg.get('modifier_conflict_guard', True)}`",
    ]

    errs = [str(e).strip()[:180] for e in (recent_errors or []) if str(e).strip()][-20:]
    if errs:
        lines.append("- **Recent Sanitized Errors:**")
        lines.append("```text")
        lines.extend(errs)
        lines.append("```")
    else:
        lines.append("- **Recent Errors:** `None`")

    return "\n".join(lines)
