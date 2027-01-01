"""Voice Interaction & Accessibility Module (Zero Extra Models / Zero Extra MB).

Includes:
1. Voice Cursor Navigation & Editing (EN + BN: 'select last sentence', 'delete last word',
   'go to start of line', 'copy all', 'শেষ শব্দ মুছো', 'সব সিলেক্ট করো')
2. Offline OS-Native Text-to-Speech (Read-Back) Proofreader (Windows SAPI / macOS say / Linux espeak)
3. Global Push-to-Mute & Mic Status HUD Controller
"""

from __future__ import annotations

import re
import subprocess
import sys
from dataclasses import dataclass
from typing import Callable, Optional

from voice_match import best_match


_PUNCT_RE = re.compile(r"[^\w\s\u0980-\u09FF]+", re.UNICODE)


def _norm(text: str) -> str:
    return " ".join(_PUNCT_RE.sub(" ", (text or "").strip().lower()).split())


# ── 1. Voice Cursor Navigation & Editing ─────────────────────────────────────

@dataclass(frozen=True)
class CursorEditCommand:
    action: str  # "delete_last_word" | "select_all" | "copy_all" | "cut_selection" | "paste" | "line_start" | "line_end" | "select_last_sentence"
    label: str
    keys_win: tuple[str, ...]
    keys_mac: tuple[str, ...]


_CURSOR_COMMANDS: dict[str, CursorEditCommand] = {
    "delete last word": CursorEditCommand("delete_last_word", "Delete last word", ("ctrl", "backspace"), ("alt", "backspace")),
    "শেষ শব্দ মুছো": CursorEditCommand("delete_last_word", "Delete last word", ("ctrl", "backspace"), ("alt", "backspace")),
    "select all": CursorEditCommand("select_all", "Select all", ("ctrl", "a"), ("cmd", "a")),
    "সব সিলেক্ট করো": CursorEditCommand("select_all", "Select all", ("ctrl", "a"), ("cmd", "a")),
    "copy all": CursorEditCommand("copy_all", "Copy all", ("ctrl", "a", "ctrl", "c"), ("cmd", "a", "cmd", "c")),
    "সব কপি করো": CursorEditCommand("copy_all", "Copy all", ("ctrl", "a", "ctrl", "c"), ("cmd", "a", "cmd", "c")),
    "cut selection": CursorEditCommand("cut_selection", "Cut selection", ("ctrl", "x"), ("cmd", "x")),
    "paste here": CursorEditCommand("paste", "Paste", ("ctrl", "v"), ("cmd", "v")),
    "go to start of line": CursorEditCommand("line_start", "Go to start of line", ("home",), ("cmd", "left")),
    "go to end of line": CursorEditCommand("line_end", "Go to end of line", ("end",), ("cmd", "right")),
    "select last sentence": CursorEditCommand("select_last_sentence", "Select last sentence", ("shift", "home"), ("cmd", "shift", "left")),
}


def match_cursor_edit_command(utterance: str) -> Optional[CursorEditCommand]:
    """Match a spoken cursor navigation or editing command (EN + BN)."""
    hit = best_match(utterance, _CURSOR_COMMANDS)
    return _CURSOR_COMMANDS[hit] if hit is not None else None


def execute_cursor_edit(
    cmd: CursorEditCommand,
    send_shortcut_fn: Optional[Callable[[tuple[str, ...]], None]] = None,
    platform: Optional[str] = None,
) -> bool:
    """Execute a matched cursor edit command via OS shortcut sender."""
    plat = platform or sys.platform
    keys = cmd.keys_mac if plat == "darwin" else cmd.keys_win
    if send_shortcut_fn is not None:
        send_shortcut_fn(keys)
        return True
    try:
        from pynput.keyboard import Controller, Key

        kb = Controller()
        mod_map = {
            "ctrl": Key.ctrl,
            "shift": Key.shift,
            "alt": Key.alt,
            "cmd": Key.cmd,
            "backspace": Key.backspace,
            "home": Key.home,
            "end": Key.end,
            "left": Key.left,
            "right": Key.right,
        }
        if cmd.action == "copy_all":
            mod = Key.cmd if plat == "darwin" else Key.ctrl
            with kb.pressed(mod):
                kb.tap("a")
            with kb.pressed(mod):
                kb.tap("c")
            return True

        mods = [mod_map[k] for k in keys[:-1] if k in mod_map]
        final = mod_map.get(keys[-1], keys[-1])
        for m in mods:
            kb.press(m)
        kb.tap(final)
        for m in reversed(mods):
            kb.release(m)
        return True
    except Exception:
        return False


# ── 2. Offline OS-Native Text-to-Speech Proofreader ──────────────────────────

def build_tts_command(text: str, platform: Optional[str] = None) -> list[str]:
    """Build a safe shell=False OS-native TTS command (0 MB extra models)."""
    clean = " ".join((text or "").split())[:1500]
    if not clean:
        return []
    plat = platform or sys.platform
    if plat == "win32":
        escaped = clean.replace("'", "''")
        ps = (
            "Add-Type -AssemblyName System.Speech; "
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            f"$s.Speak('{escaped}')"
        )
        return ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps]
    if plat == "darwin":
        return ["say", clean]
    return ["espeak", clean]


def read_back_text(text: str, dry_run: bool = False, platform: Optional[str] = None) -> tuple[bool, list[str]]:
    """Read back dictated text asynchronously using the host OS TTS engine."""
    cmd = build_tts_command(text, platform=platform)
    if not cmd:
        return False, []
    if dry_run:
        return True, cmd
    try:
        subprocess.Popen(cmd, shell=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True, cmd
    except Exception:
        return False, cmd


# ── 3. Global Push-to-Mute & Mic Status HUD Controller ───────────────────────

class MicMuteController:
    """Tracks global push-to-mute state for meetings & live dictation HUD."""

    def __init__(self, muted: bool = False) -> None:
        self.muted = bool(muted)

    def toggle(self) -> bool:
        self.muted = not self.muted
        return self.muted

    def hud_status(self) -> dict[str, str]:
        if self.muted:
            return {"state": "muted", "label": "Mic Muted", "badge": "MUTED"}
        return {"state": "live", "label": "Mic Live", "badge": "LIVE"}
