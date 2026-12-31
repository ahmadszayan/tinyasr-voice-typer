"""Timestamped Subtitle Exporter (.srt and .vtt) for YouTube & Video Editors.

Exports captions from Live Meeting Captions (`MeetingCaptionSession`) or
Audio Drop-Zone (`FileTranscriptionResult`) into standard SubRip (.srt) and
WebVTT (.vtt) formats cleanly, splitting long blocks into readable 2-line cues.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence


@dataclass(frozen=True)
class SubtitleCue:
    start_s: float
    end_s: float
    text: str


def _format_srt_time(seconds: float) -> str:
    ms_total = max(0, int(round(seconds * 1000.0)))
    hours, rem = divmod(ms_total, 3_600_000)
    mins, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hours:02d}:{mins:02d}:{secs:02d},{ms:03d}"


def _format_vtt_time(seconds: float) -> str:
    return _format_srt_time(seconds).replace(",", ".")


def text_to_timed_cues(
    text: str,
    total_duration_s: float,
    max_chars_per_cue: int = 84,
) -> list[SubtitleCue]:
    """Split transcribed text proportionally across `total_duration_s` into readable cues."""
    cleaned = re.sub(r"\s+", " ", text or "").strip()
    if not cleaned:
        return []

    duration = max(1.0, float(total_duration_s))
    # Split on sentence boundaries first, then wrap overly long sentences
    raw_sentences = [s.strip() for s in re.split(r"(?<=[.!?।])\s+", cleaned) if s.strip()]
    chunks: list[str] = []
    for sent in raw_sentences:
        if len(sent) <= max_chars_per_cue:
            chunks.append(sent)
        else:
            words = sent.split(" ")
            cur: list[str] = []
            cur_len = 0
            for w in words:
                if cur and cur_len + 1 + len(w) > max_chars_per_cue:
                    chunks.append(" ".join(cur))
                    cur = [w]
                    cur_len = len(w)
                else:
                    cur.append(w)
                    cur_len += (1 if cur_len else 0) + len(w)
            if cur:
                chunks.append(" ".join(cur))

    total_chars = sum(max(1, len(c)) for c in chunks)
    cues: list[SubtitleCue] = []
    cursor = 0.0
    for i, chunk in enumerate(chunks):
        share = duration * (max(1, len(chunk)) / float(total_chars))
        start = cursor
        end = duration if i == len(chunks) - 1 else min(duration, start + max(0.8, share))
        cues.append(SubtitleCue(start_s=start, end_s=end, text=chunk))
        cursor = end
    return cues


def render_srt(cues: Sequence[SubtitleCue]) -> str:
    """Render SubtitleCue sequence as UTF-8 SubRip (.srt) text."""
    blocks: list[str] = []
    for idx, cue in enumerate(cues, start=1):
        blocks.append(
            f"{idx}\n{_format_srt_time(cue.start_s)} --> {_format_srt_time(cue.end_s)}\n{cue.text.strip()}"
        )
    return "\n\n".join(blocks) + ("\n" if blocks else "")


def render_vtt(cues: Sequence[SubtitleCue]) -> str:
    """Render SubtitleCue sequence as UTF-8 WebVTT (.vtt) text."""
    blocks: list[str] = ["WEBVTT", ""]
    for cue in cues:
        blocks.append(
            f"{_format_vtt_time(cue.start_s)} --> {_format_vtt_time(cue.end_s)}\n{cue.text.strip()}\n"
        )
    return "\n".join(blocks)


def export_subtitles(
    cues: Iterable[SubtitleCue],
    out_path: Path,
    fmt: str = "srt",
) -> Path:
    """Write cues to `.srt` or `.vtt` file (UTF-8) and return the written path."""
    cue_list = list(cues)
    fmt_low = fmt.lower().lstrip(".")
    if fmt_low == "vtt":
        content = render_vtt(cue_list)
    elif fmt_low == "srt":
        content = render_srt(cue_list)
    else:
        raise ValueError(f"Unsupported subtitle format: {fmt}")

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(content, encoding="utf-8")
    return out_path
