"""Portable Dark/Light System Theme Auto-Sync (Windows, macOS, Linux).

Detects OS appearance using native platform APIs with zero third-party
dependencies, and maps Dark -> 'graphite' and Light -> 'paper' (Warm Paper),
strictly preserving TinyASR's muted architectural theme palette.
"""

from __future__ import annotations

import os
import subprocess
import sys
from typing import Optional


DARK_THEME_KEY = "graphite"
LIGHT_THEME_KEY = "paper"


def detect_system_appearance(platform: Optional[str] = None) -> str:
    """Return 'dark' or 'light' based on the host OS theme setting."""
    plat = platform or sys.platform
    if plat == "win32":
        try:
            import winreg  # type: ignore

            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
            ) as key:
                val, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
                return "light" if int(val) == 1 else "dark"
        except Exception:
            return "dark"

    if plat == "darwin":
        try:
            out = subprocess.check_output(
                ["defaults", "read", "-g", "AppleInterfaceStyle"],
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=1.5,
            )
            return "dark" if "dark" in out.lower() else "light"
        except Exception:
            return "light"

    # Linux (GNOME / KDE / GTK fallback)
    try:
        out = subprocess.check_output(
            ["gsettings", "get", "org.gnome.desktop.interface", "color-scheme"],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=1.5,
        )
        if "dark" in out.lower():
            return "dark"
        if "light" in out.lower() or "default" in out.lower():
            return "light"
    except Exception:
        pass
    gtk_theme = os.environ.get("GTK_THEME", "").lower()
    if "dark" in gtk_theme:
        return "dark"
    return "dark"


def resolve_synced_theme(
    current_theme: str,
    auto_sync: bool,
    detected_appearance: Optional[str] = None,
) -> str:
    """Return the theme key to apply ('graphite' for dark, 'paper' for light)."""
    if not auto_sync:
        return current_theme
    appearance = detected_appearance or detect_system_appearance()
    return LIGHT_THEME_KEY if appearance == "light" else DARK_THEME_KEY
