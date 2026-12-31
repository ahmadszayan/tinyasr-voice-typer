"""100% Local Speed & Time-Saved Analytics (`user_data/stats.json`).

Tracks how many words you dictated offline and estimates time saved compared
to average keyboard typing speed (default 40 WPM). Strictly local — zero
cloud sync, zero telemetry, never leaves your PC.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class StatsSnapshot:
    total_words: int
    total_sessions: int
    total_dictation_seconds: float
    minutes_saved: float
    avg_wpm: int
    words_by_language: dict[str, int]


class StatsStore:
    """Lightweight JSON store for local offline dictation speed & time-saved stats."""

    def __init__(self, user_data_dir: Path, baseline_typing_wpm: float = 40.0) -> None:
        self.user_data_dir = Path(user_data_dir)
        self.stats_path = self.user_data_dir / "stats.json"
        self.baseline_typing_wpm = max(15.0, float(baseline_typing_wpm))
        self._data = self._load()

    def _load(self) -> dict:
        if self.stats_path.exists():
            try:
                raw = json.loads(self.stats_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    return {
                        "total_words": int(raw.get("total_words", 0)),
                        "total_sessions": int(raw.get("total_sessions", 0)),
                        "total_dictation_seconds": float(raw.get("total_dictation_seconds", 0.0)),
                        "words_by_language": dict(raw.get("words_by_language", {})),
                    }
            except Exception:
                pass
        return {
            "total_words": 0,
            "total_sessions": 0,
            "total_dictation_seconds": 0.0,
            "words_by_language": {},
        }

    def _save(self) -> None:
        self.user_data_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.stats_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self._data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        tmp.replace(self.stats_path)

    def record_dictation(self, text: str, lang_code: str = "en", duration_seconds: float = 0.0) -> StatsSnapshot:
        """Record a committed dictation phrase and persist updated local stats."""
        words = len([w for w in (text or "").strip().split() if w])
        if words <= 0:
            return self.snapshot()

        # Estimate speaking duration (~130 WPM) when exact stream duration is not provided
        dur = float(duration_seconds) if duration_seconds > 0.2 else max(0.5, (words / 130.0) * 60.0)
        self._data["total_words"] = int(self._data["total_words"]) + words
        self._data["total_sessions"] = int(self._data["total_sessions"]) + 1
        self._data["total_dictation_seconds"] = round(float(self._data["total_dictation_seconds"]) + dur, 2)
        by_lang = self._data.setdefault("words_by_language", {})
        by_lang[lang_code] = int(by_lang.get(lang_code, 0)) + words
        self._save()
        return self.snapshot()

    def snapshot(self) -> StatsSnapshot:
        words = int(self._data.get("total_words", 0))
        sessions = int(self._data.get("total_sessions", 0))
        secs = float(self._data.get("total_dictation_seconds", 0.0))
        typing_mins = words / self.baseline_typing_wpm if words > 0 else 0.0
        speaking_mins = secs / 60.0
        saved = max(0.0, typing_mins - speaking_mins)
        wpm = int(round((words / speaking_mins))) if speaking_mins > 0.05 else 0
        return StatsSnapshot(
            total_words=words,
            total_sessions=sessions,
            total_dictation_seconds=round(secs, 1),
            minutes_saved=round(saved, 1),
            avg_wpm=wpm,
            words_by_language=dict(self._data.get("words_by_language", {})),
        )

    def reset(self) -> None:
        self._data = {
            "total_words": 0,
            "total_sessions": 0,
            "total_dictation_seconds": 0.0,
            "words_by_language": {},
        }
        self._save()
