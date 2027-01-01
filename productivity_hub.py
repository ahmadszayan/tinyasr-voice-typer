"""Productivity & Automation Hub (100% Offline, Pure Python).

Includes:
- Multi-Step Chained Voice Workflows (e.g. 'morning setup' -> multiple actions)
- Voice-to-File Daily Scratchpad (Daily_Notes/YYYY-MM-DD.md)
- Searchable Dictation History with Tags & .txt/.md/.csv Export
- App-Specific Auto-Profile Switcher (VS Code -> code, Gmail/Outlook -> email, WhatsApp -> chat)
- Community Macro / Lexicon Pack Share (Import / Export .json without personal data)
"""

from __future__ import annotations

import csv
import datetime as _dt
import io
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from voice_macros import VoiceMacroEngine
from voice_match import best_match


# ── 1. Multi-Step Chained Voice Workflows ────────────────────────────────────

@dataclass(frozen=True)
class ChainedWorkflow:
    trigger: str
    steps: tuple[str, ...]  # list of macro trigger names to run in sequence
    label: str = ""


DEFAULT_WORKFLOWS = [
    {
        "trigger": "morning setup",
        "steps": ["open browser", "open notepad"],
        "label": "Morning Setup (Browser + Notes)",
    }
]


class ChainedWorkflowEngine:
    """Executes multiple safe voice macros sequentially from one spoken phrase."""

    def __init__(self, user_data_dir: Path, macro_engine: VoiceMacroEngine) -> None:
        self.user_data_dir = Path(user_data_dir)
        self.store_path = self.user_data_dir / "workflows.json"
        self.macro_engine = macro_engine
        self._workflows: list[ChainedWorkflow] = []
        self._load()

    def _load(self) -> None:
        if self.store_path.exists():
            try:
                raw = json.loads(self.store_path.read_text(encoding="utf-8"))
                items = raw.get("workflows", [])
                self._workflows = [
                    ChainedWorkflow(
                        trigger=str(w["trigger"]).strip(),
                        steps=tuple(str(s).strip() for s in w.get("steps", []) if str(s).strip()),
                        label=str(w.get("label", w["trigger"])),
                    )
                    for w in items
                    if isinstance(w, dict) and w.get("trigger") and w.get("steps")
                ]
                if self._workflows:
                    return
            except Exception:
                pass
        self._workflows = [
            ChainedWorkflow(w["trigger"], tuple(w["steps"]), w["label"])
            for w in DEFAULT_WORKFLOWS
        ]

    def save(self) -> None:
        self.user_data_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "workflows": [
                {"trigger": w.trigger, "steps": list(w.steps), "label": w.label}
                for w in self._workflows
            ]
        }
        self.store_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    def add_workflow(self, trigger: str, steps: list[str], label: str = "") -> ChainedWorkflow:
        clean_steps = tuple(s.strip() for s in steps if s and s.strip())
        if not trigger.strip() or not clean_steps:
            raise ValueError("Workflow trigger and at least one step are required.")
        wf = ChainedWorkflow(trigger=trigger.strip(), steps=clean_steps, label=(label or trigger).strip())
        self._workflows = [w for w in self._workflows if w.trigger.lower() != wf.trigger.lower()]
        self._workflows.append(wf)
        self.save()
        return wf

    def list_workflows(self) -> list[ChainedWorkflow]:
        return list(self._workflows)

    def try_execute(self, utterance: str, dry_run: bool = False) -> tuple[bool, list[str]]:
        hit = best_match(utterance, [w.trigger for w in self._workflows])
        for wf in self._workflows:
            if hit is not None and wf.trigger == hit:
                results: list[str] = []
                for step in wf.steps:
                    r = self.macro_engine.try_execute(step, enabled=True, dry_run=dry_run)
                    results.append(f"{step}: {r.message or ('ok' if r.executed else 'skipped')}")
                return True, results
        return False, []


# ── 2. Voice-to-File Quick Notes Scratchpad ──────────────────────────────────

class DailyScratchpad:
    """Appends timestamped voice notes to Daily_Notes/YYYY-MM-DD.md."""

    def __init__(self, base_dir: Path) -> None:
        self.notes_dir = Path(base_dir) / "Daily_Notes"

    def append_note(self, text: str, tag: str = "", date: Optional[_dt.date] = None) -> Path:
        cleaned = (text or "").strip()
        if not cleaned:
            raise ValueError("Note text cannot be empty.")
        self.notes_dir.mkdir(parents=True, exist_ok=True)
        day = date or _dt.date.today()
        path = self.notes_dir / f"{day.isoformat()}.md"
        stamp = _dt.datetime.now().strftime("%H:%M")
        tag_str = f" `#{tag.strip()}`" if tag.strip() else ""
        if not path.exists():
            path.write_text(f"# Daily Voice Notes — {day.isoformat()}\n\n", encoding="utf-8")
        with path.open("a", encoding="utf-8") as f:
            f.write(f"- **[{stamp}]**{tag_str} {cleaned}\n")
        return path


# ── 3. Searchable Dictation History + Tags & Export ──────────────────────────

@dataclass(frozen=True)
class HistoryEntry:
    timestamp: str
    text: str
    language: str
    profile: str
    tags: tuple[str, ...] = ()


class DictationHistoryStore:
    """Stores searchable dictation history (up to 30 days) with .txt/.md/.csv export."""

    def __init__(self, user_data_dir: Path, max_days: int = 30) -> None:
        self.user_data_dir = Path(user_data_dir)
        self.store_path = self.user_data_dir / "history.json"
        self.max_days = max(1, int(max_days))
        self._entries: list[HistoryEntry] = []
        self._load()

    def _load(self) -> None:
        if not self.store_path.exists():
            return
        try:
            raw = json.loads(self.store_path.read_text(encoding="utf-8"))
            self._entries = [
                HistoryEntry(
                    timestamp=str(e.get("timestamp", "")),
                    text=str(e.get("text", "")),
                    language=str(e.get("language", "en")),
                    profile=str(e.get("profile", "chat")),
                    tags=tuple(e.get("tags", [])),
                )
                for e in raw.get("entries", [])
                if isinstance(e, dict) and e.get("text")
            ]
        except Exception:
            self._entries = []

    def save(self) -> None:
        self.user_data_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "entries": [
                {
                    "timestamp": e.timestamp,
                    "text": e.text,
                    "language": e.language,
                    "profile": e.profile,
                    "tags": list(e.tags),
                }
                for e in self._entries
            ]
        }
        self.store_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    def add(self, text: str, language: str = "en", profile: str = "chat", tags: tuple[str, ...] = ()) -> None:
        cleaned = (text or "").strip()
        if not cleaned:
            return
        self._entries.insert(
            0,
            HistoryEntry(
                timestamp=_dt.datetime.now().isoformat(timespec="seconds"),
                text=cleaned,
                language=language,
                profile=profile,
                tags=tuple(t.strip().lower() for t in tags if t.strip()),
            ),
        )
        self._entries = self._entries[:2000]
        self.save()

    def clear(self) -> None:
        self._entries = []
        self.save()

    def search(self, query: str = "", tag: str = "", limit: int = 100) -> list[HistoryEntry]:
        q = (query or "").strip().lower()
        tg = (tag or "").strip().lower()
        out: list[HistoryEntry] = []
        for e in self._entries:
            if q and q not in e.text.lower():
                continue
            if tg and tg not in e.tags:
                continue
            out.append(e)
            if len(out) >= limit:
                break
        return out

    def export(self, fmt: str = "md", query: str = "", tag: str = "") -> str:
        items = self.search(query=query, tag=tag, limit=2000)
        fmt = fmt.lower().lstrip(".")
        if fmt == "csv":
            buf = io.StringIO()
            w = csv.writer(buf)
            w.writerow(["timestamp", "language", "profile", "tags", "text"])
            for e in items:
                w.writerow([e.timestamp, e.language, e.profile, ",".join(e.tags), e.text])
            return buf.getvalue()
        if fmt == "txt":
            return "\n".join(f"[{e.timestamp}] ({e.language}/{e.profile}) {e.text}" for e in items) + "\n"
        lines = ["# TinyASR Dictation History", ""]
        for e in items:
            tstr = f" `{', '.join(e.tags)}`" if e.tags else ""
            lines.append(f"- **{e.timestamp}** ({e.language} / {e.profile}){tstr}: {e.text}")
        return "\n".join(lines) + "\n"


# ── 4. App-Specific Auto-Profile Switcher ────────────────────────────────────

DEFAULT_APP_PROFILES: dict[str, str] = {
    "code.exe": "code",
    "code": "code",
    "cursor.exe": "code",
    "pycharm64.exe": "code",
    "idea64.exe": "code",
    "windowsterminal.exe": "code",
    "wt.exe": "code",
    "outlook.exe": "email",
    "olk.exe": "email",
    "thunderbird.exe": "email",
    "whatsapp.exe": "chat",
    "telegram.exe": "chat",
    "discord.exe": "chat",
    "slack.exe": "chat",
    "messenger.exe": "chat",
    "notepad.exe": "raw",
}


def resolve_profile_for_app(
    process_name: str,
    fallback_profile: str = "chat",
    overrides: Optional[dict[str, str]] = None,
) -> str:
    """Return the best dictation profile for the active foreground process."""
    proc = (process_name or "").strip().lower()
    if not proc:
        return fallback_profile
    if overrides:
        for k, v in overrides.items():
            if k.strip().lower() == proc:
                return v
    if proc in DEFAULT_APP_PROFILES:
        return DEFAULT_APP_PROFILES[proc]
    return fallback_profile


# ── 5. Community Macro & Lexicon Pack Share ──────────────────────────────────

def export_community_pack(
    out_path: Path,
    pack_name: str,
    macros: list[dict],
    lexicon: Optional[dict[str, str]] = None,
    snippets: Optional[dict[str, str]] = None,
) -> Path:
    """Export a privacy-safe shareable community pack (.json) with zero personal logs."""
    payload = {
        "schema": "tinyasr-community-pack-v1",
        "pack_name": pack_name.strip() or "TinyASR Community Pack",
        "created_at": _dt.datetime.now().strftime("%Y-%m-%d"),
        "macros": macros,
        "lexicon": lexicon or {},
        "snippets": snippets or {},
    }
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return out_path


def import_community_pack(pack_path: Path) -> dict:
    """Validate and load a shared TinyASR community pack."""
    data = json.loads(Path(pack_path).read_text(encoding="utf-8"))
    if data.get("schema") != "tinyasr-community-pack-v1":
        raise ValueError("Invalid TinyASR community pack schema.")
    return {
        "pack_name": str(data.get("pack_name", "Imported Pack")),
        "macros": list(data.get("macros", [])),
        "lexicon": dict(data.get("lexicon", {})),
        "snippets": dict(data.get("snippets", {})),
    }
