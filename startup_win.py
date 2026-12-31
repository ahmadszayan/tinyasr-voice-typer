"""Cross-platform Startup integration:
  - Windows: HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run (no admin required)
  - Linux:   ~/.config/autostart/tinyasr-voice-typer.desktop (XDG Autostart)
  - macOS:   ~/Library/LaunchAgents/com.tinyasr.voicetyper.plist (LaunchAgent)
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

IS_WINDOWS = sys.platform == "win32"
IS_LINUX = sys.platform.startswith("linux")
IS_MACOS = sys.platform == "darwin"
RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_VALUE_NAME = "TinyASRVoiceTyper"


def _linux_autostart_file() -> Path:
    cfg_home = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config"))
    return cfg_home / "autostart" / "tinyasr-voice-typer.desktop"


def _macos_launchagent_file() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / "com.tinyasr.voicetyper.plist"


def build_startup_command(app_dir: Path) -> str:
    """Build a properly quoted silent launch command for Windows, Linux, or macOS Startup."""
    app_py = (app_dir / "app.py").resolve()
    if IS_WINDOWS:
        venv_pythonw = (app_dir / ".venv" / "Scripts" / "pythonw.exe").resolve()
        if venv_pythonw.exists():
            exe = str(venv_pythonw)
        else:
            exe_path = Path(sys.executable)
            pyw = exe_path.with_name("pythonw.exe")
            exe = str(pyw if pyw.exists() else exe_path)
        return f'"{exe}" "{app_py}" --minimized'

    if IS_MACOS:
        run_sh = (app_dir / "run_macos.sh").resolve()
        if run_sh.exists():
            return f'"{run_sh}" --minimized'
    else:
        run_sh = (app_dir / "run_linux.sh").resolve()
        if run_sh.exists():
            return f'"{run_sh}" --minimized'

    venv_py = (app_dir / ".venv" / "bin" / "python3").resolve()
    exe = str(venv_py if venv_py.exists() else sys.executable)
    return f'"{exe}" "{app_py}" --minimized'


def is_startup_enabled() -> bool:
    if IS_WINDOWS:
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_READ) as key:
                val, _ = winreg.QueryValueEx(key, APP_VALUE_NAME)
                return bool(val)
        except FileNotFoundError:
            return False
        except Exception:
            return False
    if IS_LINUX:
        return _linux_autostart_file().exists()
    if IS_MACOS:
        return _macos_launchagent_file().exists()
    return False


def set_startup_enabled(enabled: bool, app_dir: Path) -> bool:
    """Enable or disable automatic launch on sign-in (Windows, Linux, or macOS)."""
    if IS_WINDOWS:
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_SET_VALUE) as key:
                if enabled:
                    cmd = build_startup_command(app_dir)
                    winreg.SetValueEx(key, APP_VALUE_NAME, 0, winreg.REG_SZ, cmd)
                else:
                    try:
                        winreg.DeleteValue(key, APP_VALUE_NAME)
                    except FileNotFoundError:
                        pass
            return True
        except Exception:
            return False

    if IS_LINUX:
        try:
            desktop_file = _linux_autostart_file()
            if enabled:
                desktop_file.parent.mkdir(parents=True, exist_ok=True)
                cmd = build_startup_command(app_dir)
                desktop_file.write_text(
                    "\n".join(
                        [
                            "[Desktop Entry]",
                            "Type=Application",
                            "Name=TinyASR Voice Typer",
                            "Comment=Offline Floating Voice Typing powered by TinyASR",
                            f"Exec={cmd}",
                            "Terminal=false",
                            "X-GNOME-Autostart-enabled=true",
                            "",
                        ]
                    ),
                    encoding="utf-8",
                )
            else:
                desktop_file.unlink(missing_ok=True)
            return True
        except Exception:
            return False

    if IS_MACOS:
        try:
            plist = _macos_launchagent_file()
            if enabled:
                plist.parent.mkdir(parents=True, exist_ok=True)
                run_sh = str((app_dir / "run_macos.sh").resolve())
                plist.write_text(
                    f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>com.tinyasr.voicetyper</string>
  <key>ProgramArguments</key><array><string>{run_sh}</string><string>--minimized</string></array>
  <key>RunAtLoad</key><true/>
</dict></plist>
""",
                    encoding="utf-8",
                )
            else:
                plist.unlink(missing_ok=True)
            return True
        except Exception:
            return False

    return True
