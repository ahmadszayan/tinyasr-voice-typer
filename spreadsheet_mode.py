"""Offline Voice-to-Form & Spreadsheet Entry Mode (Excel / Google Sheets / Web Forms).

Parses spoken cell-navigation commands in English and Bengali:
- 'next cell' / 'পরের ঘর' -> Tab
- 'previous cell' / 'আগের ঘর' -> Shift+Tab
- 'next row' / 'পরের সারি' -> Enter
- 'row down' -> Down, 'row up' -> Up

Also supports inline multi-cell dictation like:
  "500 next cell 1200 next cell Dhaka next row"
splitting it cleanly into ordered text + keystroke actions.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Optional


@dataclass(frozen=True)
class FormAction:
    kind: str   # "text" | "key"
    value: str  # text to type, or key name ("tab", "shift+tab", "enter", "down", "up")


_NAV_TOKENS: dict[str, str] = {
    "next cell": "tab",
    "tab cell": "tab",
    "পরের ঘর": "tab",
    "previous cell": "shift+tab",
    "prev cell": "shift+tab",
    "আগের ঘর": "shift+tab",
    "next row": "enter",
    "পরের সারি": "enter",
    "row down": "down",
    "row up": "up",
}

_SPLIT_RE = re.compile(
    r"(" + "|".join(re.escape(k) for k in sorted(_NAV_TOKENS, key=len, reverse=True)) + r")",
    re.IGNORECASE | re.UNICODE,
)


def parse_spreadsheet_utterance(utterance: str) -> list[FormAction]:
    """Split a spoken spreadsheet/form utterance into ordered text and navigation key actions."""
    raw = (utterance or "").strip()
    if not raw:
        return []
    parts = _SPLIT_RE.split(raw)
    actions: list[FormAction] = []
    for part in parts:
        tok = part.strip(" ,.")
        if not tok:
            continue
        low = tok.lower()
        if low in _NAV_TOKENS:
            actions.append(FormAction(kind="key", value=_NAV_TOKENS[low]))
        else:
            actions.append(FormAction(kind="text", value=tok))
    return actions


def has_spreadsheet_commands(utterance: str) -> bool:
    return bool(_SPLIT_RE.search(utterance or ""))


def execute_spreadsheet_actions(
    actions: list[FormAction],
    type_fn: Callable[[str], None],
    key_fn: Optional[Callable[[str], None]] = None,
) -> int:
    """Execute parsed spreadsheet text/key actions. Returns count of executed actions."""
    executed = 0

    def _default_key(k: str) -> None:
        from pynput.keyboard import Controller, Key

        kb = Controller()
        if k == "tab":
            kb.tap(Key.tab)
        elif k == "shift+tab":
            with kb.pressed(Key.shift):
                kb.tap(Key.tab)
        elif k == "enter":
            kb.tap(Key.enter)
        elif k == "down":
            kb.tap(Key.down)
        elif k == "up":
            kb.tap(Key.up)

    sender = key_fn or _default_key
    for act in actions:
        if act.kind == "text":
            type_fn(act.value)
        elif act.kind == "key":
            sender(act.value)
        executed += 1
    return executed
