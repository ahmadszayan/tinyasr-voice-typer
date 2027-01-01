"""Custom Voice Macros & App Launcher (100% Offline, TinyASR-Only).

Zero extra AI models or external APIs required: matches TinyASR's decoded
text deterministically against built-in and user-defined offline phrases,
and executes safe cross-platform OS actions (Windows, macOS, Linux).

Safety guardrails:
- Whole-utterance matching that forgives small recognition mistakes, so normal
  sentences like "I need to open calculator later" never misfire.
- Allowlisted safe action types (`builtin`, `open_url`, `open_app`) with
  `shell=False` subprocess execution to prevent command injection.
"""

from __future__ import annotations

import ctypes
import json
import os
import re
import subprocess
import sys
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from voice_match import best_match, open_installed_app

_PUNCT_RE = re.compile(r"[^\w\s\u0980-\u09FF]+", re.UNICODE)


def _normalize_phrase(text: str) -> str:
    cleaned = _PUNCT_RE.sub(" ", (text or "").strip().lower())
    return " ".join(cleaned.split())


@dataclass(frozen=True)
class VoiceMacro:
    trigger: str
    action_type: str  # "builtin" | "open_url" | "open_app" | "installed_app"
    target: str
    label: str = ""
    enabled: bool = True


@dataclass(frozen=True)
class MacroResult:
    matched: bool
    executed: bool
    trigger: str = ""
    label: str = ""
    message: str = ""


DEFAULT_BUILTIN_MACROS: list[dict] = [
    {"trigger": "open calculator", "action_type": "builtin", "target": "open_calculator", "label": "Open Calculator", "enabled": True},
    {"trigger": "ক্যালকুলেটর খোলো", "action_type": "builtin", "target": "open_calculator", "label": "Open Calculator", "enabled": True},
    {"trigger": "open browser", "action_type": "builtin", "target": "open_browser", "label": "Open Browser", "enabled": True},
    {"trigger": "ব্রাউজার খোলো", "action_type": "builtin", "target": "open_browser", "label": "Open Browser", "enabled": True},
    {"trigger": "open notepad", "action_type": "builtin", "target": "open_notepad", "label": "Open Notes / Editor", "enabled": True},
    {"trigger": "open files", "action_type": "builtin", "target": "open_file_manager", "label": "Open File Manager", "enabled": True},
    {"trigger": "lock screen", "action_type": "builtin", "target": "lock_screen", "label": "Lock Screen", "enabled": True},
    {"trigger": "স্ক্রিন লক করো", "action_type": "builtin", "target": "lock_screen", "label": "Lock Screen", "enabled": True},
    {"trigger": "volume up", "action_type": "builtin", "target": "volume_up", "label": "Volume Up", "enabled": True},
    {"trigger": "volume down", "action_type": "builtin", "target": "volume_down", "label": "Volume Down", "enabled": True},
    {"trigger": "mute audio", "action_type": "builtin", "target": "mute_audio", "label": "Mute / Unmute Audio", "enabled": True},
    {"trigger": "ভলিউম বাড়াও", "action_type": "builtin", "target": "volume_up", "label": "Volume Up", "enabled": True},
    {"trigger": "ভলিউম কমাও", "action_type": "builtin", "target": "volume_down", "label": "Volume Down", "enabled": True},
    {"trigger": "সাউন্ড বন্ধ করো", "action_type": "builtin", "target": "mute_audio", "label": "Mute / Unmute Audio", "enabled": True},
]


# What the "+ Add" form offers besides apps and sites: (target, English label, Bangla label).
QUICK_ACTIONS = [
    ("volume_up", "Volume up", "ভলিউম বাড়ানো"), ("volume_down", "Volume down", "ভলিউম কমানো"), ("mute_audio", "Mute sound", "সাউন্ড বন্ধ"),
    ("lock_screen", "Lock screen", "স্ক্রিন লক"),
]
if sys.platform == "win32":
    QUICK_ACTIONS += [
        ("take_screenshot", "Take a screenshot", "স্ক্রিনশট নেওয়া"), ("show_desktop", "Show desktop", "ডেস্কটপ দেখানো"),
        ("play_pause", "Play or pause music", "গান চালানো বা থামানো"), ("next_track", "Next song", "পরের গান"),
    ]
_WIN_KEYS = {"take_screenshot": (0x5B, 0x10, 0x53), "show_desktop": (0x5B, 0x44), "play_pause": (0xB3,), "next_track": (0xB0,)}


def _send_win_vk(vk_code: int) -> None:
    if sys.platform != "win32":
        return
    user32 = ctypes.windll.user32
    user32.keybd_event(vk_code, 0, 0, 0)
    user32.keybd_event(vk_code, 0, 2, 0)


def _execute_builtin(target: str, platform: Optional[str] = None) -> tuple[bool, str]:
    plat = platform or sys.platform
    if target == "open_calculator":
        if plat == "win32":
            subprocess.Popen(["calc.exe"], shell=False)
        elif plat == "darwin":
            subprocess.Popen(["open", "-a", "Calculator"], shell=False)
        else:
            subprocess.Popen(["gnome-calculator"], shell=False)
        return True, "Launched Calculator"

    if target == "open_browser":
        webbrowser.open("https://www.google.com")
        return True, "Opened default browser"

    if target == "open_notepad":
        if plat == "win32":
            subprocess.Popen(["notepad.exe"], shell=False)
        elif plat == "darwin":
            subprocess.Popen(["open", "-a", "TextEdit"], shell=False)
        else:
            subprocess.Popen(["gedit"], shell=False)
        return True, "Launched text editor"

    if target == "open_file_manager":
        if plat == "win32":
            subprocess.Popen(["explorer.exe"], shell=False)
        elif plat == "darwin":
            subprocess.Popen(["open", "."], shell=False)
        else:
            subprocess.Popen(["xdg-open", str(Path.home())], shell=False)
        return True, "Opened file manager"

    if target == "lock_screen":
        if plat == "win32":
            ctypes.windll.user32.LockWorkStation()
        elif plat == "darwin":
            subprocess.Popen(["pmset", "displaysleepnow"], shell=False)
        else:
            subprocess.Popen(["loginctl", "lock-session"], shell=False)
        return True, "Locked screen"

    if target == "volume_up":
        if plat == "win32":
            _send_win_vk(0xAF)  # VK_VOLUME_UP
        elif plat == "darwin":
            subprocess.Popen(["osascript", "-e", "set volume output volume ((output volume of (get volume settings)) + 10)"], shell=False)
        else:
            subprocess.Popen(["pactl", "set-sink-volume", "@DEFAULT_SINK@", "+5%"], shell=False)
        return True, "Increased volume"

    if target == "volume_down":
        if plat == "win32":
            _send_win_vk(0xAE)  # VK_VOLUME_DOWN
        elif plat == "darwin":
            subprocess.Popen(["osascript", "-e", "set volume output volume ((output volume of (get volume settings)) - 10)"], shell=False)
        else:
            subprocess.Popen(["pactl", "set-sink-volume", "@DEFAULT_SINK@", "-5%"], shell=False)
        return True, "Decreased volume"

    if target == "mute_audio":
        if plat == "win32":
            _send_win_vk(0xAD)  # VK_VOLUME_MUTE
        elif plat == "darwin":
            subprocess.Popen(["osascript", "-e", "set volume output muted (not (output muted of (get volume settings)))"], shell=False)
        else:
            subprocess.Popen(["pactl", "set-sink-mute", "@DEFAULT_SINK@", "toggle"], shell=False)
        return True, "Toggled audio mute"

    if target in _WIN_KEYS and plat == "win32":
        keys = _WIN_KEYS[target]
        for vk in keys:
            ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
        for vk in reversed(keys):
            ctypes.windll.user32.keybd_event(vk, 0, 2, 0)
        return True, target.replace("_", " ").capitalize()

    return False, f"Unknown built-in action: {target}"


class VoiceMacroEngine:
    """Stores, matches, and safely executes custom offline voice macros."""

    def __init__(
        self,
        user_data_dir: Path,
        executor: Optional[Callable[[VoiceMacro], tuple[bool, str]]] = None,
    ) -> None:
        self.user_data_dir = Path(user_data_dir)
        self.store_path = self.user_data_dir / "voice_macros.json"
        self._executor = executor
        self._macros: list[VoiceMacro] = []
        self._load()

    def _load(self) -> None:
        if self.store_path.exists():
            try:
                raw = json.loads(self.store_path.read_text(encoding="utf-8"))
                items = raw.get("macros", raw) if isinstance(raw, dict) else raw
                self._macros = [
                    VoiceMacro(
                        trigger=str(m["trigger"]).strip(),
                        action_type=str(m.get("action_type", "builtin")),
                        target=str(m.get("target", "")),
                        label=str(m.get("label", m["trigger"])),
                        enabled=bool(m.get("enabled", True)),
                    )
                    for m in items
                    if isinstance(m, dict) and m.get("trigger") and m.get("target")
                ]
                if self._macros:
                    return
            except Exception:
                pass
        self._macros = [VoiceMacro(**m) for m in DEFAULT_BUILTIN_MACROS]

    def save(self) -> None:
        self.user_data_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "macros": [
                {
                    "trigger": m.trigger,
                    "action_type": m.action_type,
                    "target": m.target,
                    "label": m.label,
                    "enabled": m.enabled,
                }
                for m in self._macros
            ]
        }
        tmp = self.store_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.store_path)

    def list_macros(self) -> list[VoiceMacro]:
        return list(self._macros)

    def add_macro(self, trigger: str, action_type: str, target: str, label: str = "") -> VoiceMacro:
        norm = _normalize_phrase(trigger)
        if not norm:
            raise ValueError("Macro trigger phrase cannot be empty.")
        if action_type not in ("builtin", "open_url", "open_app", "installed_app"):
            raise ValueError(f"Unsupported macro action_type: {action_type}")
        if action_type == "open_url" and not (target.startswith("https://") or target.startswith("http://")):
            raise ValueError("URL macro must start with https:// or http://")

        macro = VoiceMacro(
            trigger=trigger.strip(),
            action_type=action_type,
            target=target.strip(),
            label=(label or trigger).strip(),
            enabled=True,
        )
        self._macros = [m for m in self._macros if _normalize_phrase(m.trigger) != norm]
        self._macros.append(macro)
        self.save()
        return macro

    def remove_macro(self, trigger: str) -> bool:
        norm = _normalize_phrase(trigger)
        before = len(self._macros)
        self._macros = [m for m in self._macros if _normalize_phrase(m.trigger) != norm]
        if len(self._macros) != before:
            self.save()
            return True
        return False

    def match(self, utterance: str) -> Optional[VoiceMacro]:
        active = {m.trigger: m for m in self._macros if m.enabled}
        hit = best_match(utterance, active)
        return active[hit] if hit is not None else None

    def try_execute(self, utterance: str, enabled: bool = True, dry_run: bool = False) -> MacroResult:
        if not enabled:
            return MacroResult(matched=False, executed=False)
        macro = self.match(utterance)
        if macro is None:
            return MacroResult(matched=False, executed=False)
        if dry_run:
            return MacroResult(
                matched=True,
                executed=False,
                trigger=macro.trigger,
                label=macro.label,
                message=f"[dry-run] Would execute {macro.action_type}:{macro.target}",
            )
        if self._executor is not None:
            ok, msg = self._executor(macro)
            return MacroResult(matched=True, executed=ok, trigger=macro.trigger, label=macro.label, message=msg)

        try:
            if macro.action_type == "builtin":
                ok, msg = _execute_builtin(macro.target)
            elif macro.action_type == "open_url":
                webbrowser.open(macro.target)
                ok, msg = True, f"Opened {macro.target}"
            elif macro.action_type == "open_app":
                if os.path.exists(macro.target):
                    if sys.platform == "win32":
                        os.startfile(macro.target)  # type: ignore[attr-defined]  # also opens folders and documents
                    else:
                        subprocess.Popen([macro.target], shell=False)
                    ok, msg = True, f"Launched {Path(macro.target).name}"
                else:
                    ok, msg = False, f"App path not found: {macro.target}"
            elif macro.action_type == "installed_app":
                open_installed_app(macro.target)
                ok, msg = True, f"Opened {macro.label}"
            else:
                ok, msg = False, f"Unsupported action type: {macro.action_type}"
            return MacroResult(matched=True, executed=ok, trigger=macro.trigger, label=macro.label, message=msg)
        except Exception as exc:
            return MacroResult(matched=True, executed=False, trigger=macro.trigger, label=macro.label, message=str(exc))
