"""Offline Rule-Based Meeting Summary & Action-Item Extractor (Zero LLMs).

Extracts action items, dates/deadlines, and key sentences from Meeting Captions
or Audio Drop-Zone transcripts in both English and Bengali, exporting clean
Markdown notes without any external API or local LLM.
"""

from __future__ import annotations

import datetime as _dt
import re
from dataclasses import dataclass


_ACTION_CUES = (
    r"\b(?:todo|to-do|action item|action|need to|have to|must|will send|will share|follow up|follow-up|deadline|assign|assigned to|please send|remind|schedule)\b",
    r"(?:পাঠাতে হবে|করতে হবে|চেক করব|ফলো-?আপ|ডেডলাইন|কালকে|আগামীকাল|জমা দিতে হবে|পাঠিয়ে দেব|তৈরি করব|কাজটা করতে হবে|মনে করিয়ে)",
)
_ACTION_RE = re.compile("|".join(_ACTION_CUES), re.IGNORECASE | re.UNICODE)

_DATE_RE = re.compile(
    r"\b(?:\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}(?:/\d{2,4})?|"
    r"(?:mon|tue|wed|thu|fri|sat|sun)(?:day)?|"
    r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+\d{1,2}|"
    r"tomorrow|today|next week|eod|friday|monday)\b|"
    r"(?:আজকে|কালকে|আগামীকাল|পরশু|আগামী সপ্তাহে|রবিবার|সোমবার|মঙ্গলবার|বুধবার|বৃহস্পতিবার|শুক্রবার|শনিবার)",
    re.IGNORECASE | re.UNICODE,
)


@dataclass(frozen=True)
class MeetingSummary:
    title: str
    created_at: str
    key_points: list[str]
    action_items: list[str]
    dates_mentioned: list[str]
    word_count: int
    markdown: str


def _split_sentences(text: str) -> list[str]:
    raw = re.split(r"(?:[\n\r]+|(?<=[.!?।])\s+)", (text or "").strip())
    return [s.strip() for s in raw if s and len(s.strip()) >= 6]


def summarize_transcript(transcript: str, title: str = "Meeting Notes") -> MeetingSummary:
    """Produce a clean offline Markdown summary with extracted action items and dates."""
    sentences = _split_sentences(transcript)
    actions: list[str] = []
    key_points: list[str] = []
    dates_found: list[str] = []
    seen_dates: set[str] = set()

    for sent in sentences:
        for m in _DATE_RE.findall(sent):
            token = m.strip()
            low = token.lower()
            if token and low not in seen_dates:
                seen_dates.add(low)
                dates_found.append(token)
        if _ACTION_RE.search(sent):
            if sent not in actions:
                actions.append(sent)
        elif len(key_points) < 6 and len(sent.split()) >= 4:
            key_points.append(sent)

    if not key_points and sentences:
        key_points = sentences[:4]

    created = _dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    word_count = len((transcript or "").split())

    lines: list[str] = [
        f"# {title}",
        f"_Generated offline by TinyASR Voice Typer on {created} ({word_count} words)_",
        "",
        "## Action Items",
    ]
    if actions:
        for a in actions:
            lines.append(f"- [ ] {a}")
    else:
        lines.append("- _(No explicit action items detected)_")

    if dates_found:
        lines.extend(["", "## Dates & Deadlines Mentioned", f"- {', '.join(dates_found)}"])

    lines.extend(["", "## Key Points"])
    for kp in key_points:
        lines.append(f"- {kp}")

    lines.extend(["", "## Full Transcript", "", (transcript or "").strip()])

    return MeetingSummary(
        title=title,
        created_at=created,
        key_points=key_points,
        action_items=actions,
        dates_mentioned=dates_found,
        word_count=word_count,
        markdown="\n".join(lines).strip() + "\n",
    )
