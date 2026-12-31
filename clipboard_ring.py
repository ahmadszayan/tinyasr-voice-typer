"""Dictation Clipboard Ring & Pinned Templates (100% Local).

Stores the most recent dictated snippets in a rolling ring buffer (max 15)
alongside user-pinned reusable templates (addresses, email signatures, quick
replies). Supports voice-triggered template insertion ("insert template <name>")
and 1-click paste from the Tools panel or System Tray.
"""

from __future__ import annotations

import datetime as _dt
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


MAX_RING_ITEMS = 15

_TEMPLATE_VOICE_PATTERNS = (
    re.compile(r"^(?:paste|insert)\s+(?:template|pinned)\s+(.+)$", re.IGNORECASE),
    re.compile(r"^(?:টেমপ্লেট|পিন)\s+(.+?)(?:\s+পেস্ট|\s+বসাও)?$", re.UNICODE),
)


@dataclass(frozen=True)
class RingEntry:
    text: str
    timestamp: str
    language: str = "en"


@dataclass(frozen=True)
class PinnedTemplate:
    name: str
    text: str


class ClipboardRingStore:
    """Lightweight offline clipboard ring + pinned templates store."""

    def __init__(self, user_data_dir: Path, max_items: int = MAX_RING_ITEMS) -> None:
        self.user_data_dir = Path(user_data_dir)
        self.store_path = self.user_data_dir / "clipboard_ring.json"
        self.max_items = max(1, int(max_items))
        self._recent: list[RingEntry] = []
        self._pinned: list[PinnedTemplate] = []
        self._load()

    def _load(self) -> None:
        if not self.store_path.exists():
            return
        try:
            raw = json.loads(self.store_path.read_text(encoding="utf-8"))
            self._recent = [
                RingEntry(
                    text=str(r["text"]),
                    timestamp=str(r.get("timestamp", "")),
                    language=str(r.get("language", "en")),
                )
                for r in raw.get("recent", [])
                if isinstance(r, dict) and r.get("text")
            ][: self.max_items]
            self._pinned = [
                PinnedTemplate(name=str(p["name"]), text=str(p["text"]))
                for p in raw.get("pinned", [])
                if isinstance(p, dict) and p.get("name") and p.get("text")
            ]
        except Exception:
            self._recent = []
            self._pinned = []

    def save(self) -> None:
        self.user_data_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "recent": [
                {"text": r.text, "timestamp": r.timestamp, "language": r.language}
                for r in self._recent[: self.max_items]
            ],
            "pinned": [
                {"name": p.name, "text": p.text}
                for p in self._pinned
            ],
        }
        tmp = self.store_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.store_path)

    def push_dictation(self, text: str, language: str = "en") -> None:
        cleaned = (text or "").strip()
        if not cleaned:
            return
        # Deduplicate consecutive identical entries
        self._recent = [r for r in self._recent if r.text != cleaned]
        entry = RingEntry(
            text=cleaned,
            timestamp=_dt.datetime.now().strftime("%H:%M:%S"),
            language=language or "en",
        )
        self._recent.insert(0, entry)
        self._recent = self._recent[: self.max_items]
        self.save()

    def recent_items(self) -> list[RingEntry]:
        return list(self._recent)

    def pinned_templates(self) -> list[PinnedTemplate]:
        return list(self._pinned)

    def pin_template(self, name: str, text: str) -> PinnedTemplate:
        clean_name = (name or "").strip()
        clean_text = (text or "").strip()
        if not clean_name or not clean_text:
            raise ValueError("Template name and text are required.")
        key = clean_name.lower()
        self._pinned = [p for p in self._pinned if p.name.lower() != key]
        tpl = PinnedTemplate(name=clean_name, text=clean_text)
        self._pinned.append(tpl)
        self.save()
        return tpl

    def unpin_template(self, name: str) -> bool:
        key = (name or "").strip().lower()
        before = len(self._pinned)
        self._pinned = [p for p in self._pinned if p.name.lower() != key]
        if len(self._pinned) != before:
            self.save()
            return True
        return False

    def get_template(self, name: str) -> Optional[PinnedTemplate]:
        key = (name or "").strip().lower()
        for p in self._pinned:
            if p.name.lower() == key:
                return p
        return None

    def match_voice_template(self, utterance: str) -> Optional[PinnedTemplate]:
        """Match spoken phrases like 'paste template signature' against pinned templates."""
        text = (utterance or "").strip().rstrip(".!?।")
        if not text or not self._pinned:
            return None
        for pat in _TEMPLATE_VOICE_PATTERNS:
            m = pat.match(text)
            if m:
                target = m.group(1).strip().lower()
                for p in self._pinned:
                    if p.name.lower() == target:
                        return p
        return None

    def clear_recent(self) -> None:
        self._recent = []
        self.save()
