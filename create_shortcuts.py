"""Cross-platform Desktop & Start Menu Shortcut Creator with optional Checkbox GUI.

Used at the end of `setup.bat` (Windows) or `install_linux.sh` (Linux) so users
can explicitly choose with checkboxes whether to create:
  - Start Menu shortcut
  - Desktop shortcut
  - Launch silently at Windows/Linux startup
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path
from typing import Optional

from startup_win import set_startup_enabled

IS_WINDOWS = sys.platform == "win32"
IS_LINUX = sys.platform.startswith("linux")


def generate_app_icon(out_ico: Path) -> Path:
    """Generate a clean muted Graphite studio microphone `.ico` file using Pillow."""
    out_ico.parent.mkdir(parents=True, exist_ok=True)
    try:
        from PIL import Image, ImageDraw

        size = 256
        img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        # Matte Graphite rounded square
        draw.rounded_rectangle([12, 12, size - 12, size - 12], radius=56, fill=(23, 24, 28, 255), outline=(56, 60, 70, 255), width=6)
        # Minimal monochrome mic capsule
        draw.rounded_rectangle([104, 58, 152, 148], radius=24, fill=(236, 238, 242, 255))
        # Restrained studio terracotta arc
        draw.arc([72, 92, 184, 186], start=0, end=180, fill=(217, 107, 82, 255), width=14)
        # Stand
        draw.line([128, 184, 128, 210], fill=(236, 238, 242, 255), width=14)
        draw.line([96, 210, 160, 210], fill=(236, 238, 242, 255), width=14)
        img.save(out_ico, format="ICO", sizes=[(256, 256), (64, 64), (48, 48), (32, 32), (16, 16)])
    except Exception:
        pass
    return out_ico


def _create_windows_lnk(lnk_path: Path, target: str, arguments: str, work_dir: Path, icon_path: Optional[Path]) -> bool:
    lnk_path.parent.mkdir(parents=True, exist_ok=True)
    icon_line = f'$s.IconLocation = "{icon_path}";' if (icon_path and icon_path.exists()) else ""
    ps = (
        f'$ws = New-Object -ComObject WScript.Shell; '
        f'$s = $ws.CreateShortcut("{lnk_path}"); '
        f'$s.TargetPath = "{target}"; '
        f'$s.Arguments = "{arguments}"; '
        f'$s.WorkingDirectory = "{work_dir}"; '
        f'$s.Description = "TinyASR Voice Typer (100% Offline)"; '
        f'{icon_line} '
        f'$s.Save()'
    )
    proc = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, check=False)
    return proc.returncode == 0 and lnk_path.exists()


def _resolve_windows_launcher(app_dir: Path) -> tuple[str, str]:
    exe = app_dir / "TinyASR_Voice_Typer.exe"
    if exe.exists():
        return str(exe), ""
    pyw = app_dir / ".venv" / "Scripts" / "pythonw.exe"
    if pyw.exists():
        return str(pyw), f'"{app_dir / "app.py"}"'
    return str(app_dir / "run.bat"), ""


def apply_shortcut_choices(
    app_dir: Path,
    *,
    create_desktop: bool = False,
    create_start_menu: bool = True,
    launch_at_startup: bool = False,
) -> dict[str, bool]:
    """Create or remove Desktop, Start Menu, and Startup shortcuts per user choices."""
    app_dir = Path(app_dir).resolve()
    results = {"desktop": False, "start_menu": False, "startup": False}

    if IS_WINDOWS:
        ico = generate_app_icon(app_dir / "tinyasr.ico")
        target, args = _resolve_windows_launcher(app_dir)

        desktop_lnk = Path.home() / "Desktop" / "TinyASR Voice Typer.lnk"
        if create_desktop:
            results["desktop"] = _create_windows_lnk(desktop_lnk, target, args, app_dir, ico)
        else:
            desktop_lnk.unlink(missing_ok=True)

        appdata = Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming"))
        start_lnk = appdata / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "TinyASR Voice Typer.lnk"
        if create_start_menu:
            results["start_menu"] = _create_windows_lnk(start_lnk, target, args, app_dir, ico)
        else:
            start_lnk.unlink(missing_ok=True)

        results["startup"] = set_startup_enabled(launch_at_startup, app_dir)
        return results

    if IS_LINUX:
        desktop_entry = "\n".join(
            [
                "[Desktop Entry]",
                "Type=Application",
                "Name=TinyASR Voice Typer",
                "Comment=100% Offline Floating Voice Typing (74 Languages)",
                f'Exec="{app_dir / "run_linux.sh"}"',
                f"Path={app_dir}",
                "Terminal=false",
                "Categories=Utility;AudioVideo;Accessibility;",
                "",
            ]
        )
        apps_file = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share")) / "applications" / "tinyasr-voice-typer.desktop"
        if create_start_menu:
            apps_file.parent.mkdir(parents=True, exist_ok=True)
            apps_file.write_text(desktop_entry, encoding="utf-8")
            results["start_menu"] = True
        else:
            apps_file.unlink(missing_ok=True)

        desk_file = Path.home() / "Desktop" / "TinyASR Voice Typer.desktop"
        if create_desktop:
            desk_file.parent.mkdir(parents=True, exist_ok=True)
            desk_file.write_text(desktop_entry, encoding="utf-8")
            desk_file.chmod(0o755)
            results["desktop"] = True
        else:
            desk_file.unlink(missing_ok=True)

        results["startup"] = set_startup_enabled(launch_at_startup, app_dir)
        return results

    return results


def open_shortcut_checkbox_gui(app_dir: Path) -> dict[str, bool]:
    """Show a clean, muted Graphite checkbox dialog during installation."""
    import tkinter as tk

    result_box: dict[str, bool] = {"desktop": False, "start_menu": False, "startup": False}

    root = tk.Tk()
    root.title("TinyASR Voice Typer — Install Options")
    root.geometry("420x255")
    root.configure(bg="#17181C")
    root.resizable(False, False)

    var_start = tk.BooleanVar(value=True)
    var_desk = tk.BooleanVar(value=False)
    var_boot = tk.BooleanVar(value=False)

    frame = tk.Frame(root, bg="#17181C", padx=22, pady=18)
    frame.pack(fill="both", expand=True)

    tk.Label(
        frame, text="Choose Shortcuts & Startup Options",
        font=("Segoe UI Semibold", 11), fg="#ECEEF2", bg="#17181C", anchor="w",
    ).pack(fill="x", pady=(0, 4))
    tk.Label(
        frame, text="Select where you want TinyASR Voice Typer shortcuts created:",
        font=("Segoe UI", 9), fg="#9AA0AD", bg="#17181C", anchor="w",
    ).pack(fill="x", pady=(0, 14))

    cb_opts = dict(
        font=("Segoe UI", 9), fg="#ECEEF2", bg="#17181C",
        activebackground="#17181C", activeforeground="#ECEEF2",
        selectcolor="#23262D", anchor="w", cursor="hand2",
    )
    tk.Checkbutton(frame, text="Create Start Menu shortcut", variable=var_start, **cb_opts).pack(fill="x", pady=3)
    tk.Checkbutton(frame, text="Create Desktop shortcut icon", variable=var_desk, **cb_opts).pack(fill="x", pady=3)
    tk.Checkbutton(frame, text="Launch silently at Windows startup (System Tray)", variable=var_boot, **cb_opts).pack(fill="x", pady=3)

    def _apply() -> None:
        res = apply_shortcut_choices(
            app_dir,
            create_desktop=var_desk.get(),
            create_start_menu=var_start.get(),
            launch_at_startup=var_boot.get(),
        )
        result_box.update(res)
        root.destroy()

    btn_row = tk.Frame(frame, bg="#17181C")
    btn_row.pack(side="bottom", fill="x", pady=(16, 0))
    tk.Button(
        btn_row, text="Skip", font=("Segoe UI", 9), fg="#9AA0AD", bg="#23262D",
        bd=0, padx=14, pady=6, cursor="hand2", command=root.destroy,
    ).pack(side="left")
    tk.Button(
        btn_row, text="Apply & Finish", font=("Segoe UI Semibold", 9), fg="#141518", bg="#ECEEF2",
        bd=0, padx=16, pady=6, cursor="hand2", command=_apply,
    ).pack(side="right")

    root.mainloop()
    return result_box


def main() -> int:
    parser = argparse.ArgumentParser(description="Create TinyASR Voice Typer shortcuts")
    parser.add_argument("--gui", action="store_true", help="Show interactive checkbox dialog")
    parser.add_argument("--desktop", action="store_true", help="Create Desktop shortcut")
    parser.add_argument("--start-menu", action="store_true", help="Create Start Menu shortcut")
    parser.add_argument("--startup", action="store_true", help="Enable Launch at Startup")
    args = parser.parse_args()

    app_dir = Path(__file__).resolve().parent
    if args.gui:
        open_shortcut_checkbox_gui(app_dir)
    else:
        apply_shortcut_choices(
            app_dir,
            create_desktop=args.desktop,
            create_start_menu=args.start_menu,
            launch_at_startup=args.startup,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
