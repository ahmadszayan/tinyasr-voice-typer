"""Offline Live Meeting Captions & System Audio Loopback (WASAPI / PulseAudio Monitor).

Captures system playback audio (Zoom, Google Meet, Teams, YouTube) without
needing any virtual audio cable on Windows (WASAPI Loopback) or Linux
(PulseAudio/PipeWire `.monitor` sources), streams live 2-line captions, and
exports timestamped Markdown meeting notes (`user_data/meetings/*.md`).
"""

from __future__ import annotations

import datetime as _dt
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional
from subtitles import SubtitleCue, export_subtitles as _write_subs

IS_WINDOWS = sys.platform == "win32"
IS_LINUX = sys.platform.startswith("linux")


@dataclass
class CaptionEntry:
    timestamp: str
    language: str
    text: str


@dataclass
class LoopbackDeviceInfo:
    index: int
    name: str
    sample_rate: int
    channels: int
    backend: str  # "wasapi_loopback" | "linux_monitor" | "fallback_input"


def find_system_loopback_device(devices: Optional[list[dict[str, Any]]] = None) -> Optional[LoopbackDeviceInfo]:
    """Find the best available system-audio loopback device (Windows WASAPI or Linux monitor).

    Accepts an optional `devices` list for deterministic unit testing without audio hardware.
    """
    dev_list = devices
    if dev_list is None:
        try:
            import sounddevice as sd  # type: ignore

            dev_list = [dict(d, index=i) for i, d in enumerate(sd.query_devices())]
        except Exception:
            return None

    # 1. Linux PulseAudio / PipeWire monitor sources (e.g. "Monitor of Built-in Audio Analog Stereo")
    for idx, d in enumerate(dev_list):
        name = str(d.get("name", ""))
        max_in = int(d.get("max_input_channels", 0))
        if max_in > 0 and ("monitor" in name.lower() or "loopback" in name.lower() or "stereo mix" in name.lower()):
            return LoopbackDeviceInfo(
                index=int(d.get("index", idx)),
                name=name,
                sample_rate=int(d.get("default_samplerate", 48000) or 48000),
                channels=min(2, max_in),
                backend="linux_monitor" if "monitor" in name.lower() else "wasapi_loopback",
            )

    # 2. Windows WASAPI output device (can be opened with WasapiSettings(loopback=True))
    if IS_WINDOWS or devices is not None:
        for idx, d in enumerate(dev_list):
            name = str(d.get("name", ""))
            max_out = int(d.get("max_output_channels", 0))
            hostapi_name = str(d.get("hostapi_name", "")).lower()
            if max_out > 0 and ("wasapi" in hostapi_name or "speakers" in name.lower() or "headphones" in name.lower()):
                return LoopbackDeviceInfo(
                    index=int(d.get("index", idx)),
                    name=name,
                    sample_rate=int(d.get("default_samplerate", 48000) or 48000),
                    channels=min(2, max_out),
                    backend="wasapi_loopback",
                )

    return None


class MeetingCaptionSession:
    """Manages live rolling captions and Markdown note export for a meeting."""

    def __init__(
        self,
        meetings_dir: Path,
        title: str = "Meeting Notes",
        language: str = "en",
    ) -> None:
        self.meetings_dir = Path(meetings_dir)
        self.title = title
        self.language = language
        self.started_at = _dt.datetime.now()
        self.entries: list[CaptionEntry] = []

    def add_caption(self, text: str, language: Optional[str] = None, now: Optional[_dt.datetime] = None) -> Optional[CaptionEntry]:
        cleaned = text.strip()
        if not cleaned:
            return None
        ts = (now or _dt.datetime.now()).strftime("%H:%M:%S")
        entry = CaptionEntry(timestamp=ts, language=(language or self.language).upper(), text=cleaned)
        self.entries.append(entry)
        return entry

    def get_overlay_lines(self, max_lines: int = 2, max_chars_per_line: int = 92) -> list[str]:
        """Return the latest 1-2 clean subtitle lines for the floating caption bar."""
        if not self.entries:
            return []
        recent = self.entries[-max_lines:]
        out: list[str] = []
        for e in recent:
            line = e.text
            if len(line) > max_chars_per_line:
                line = "..." + line[-(max_chars_per_line - 3) :]
            out.append(line)
        return out

    def export_markdown(self, out_path: Optional[Path] = None) -> Path:
        """Write timestamped meeting notes to a clean Markdown file."""
        self.meetings_dir.mkdir(parents=True, exist_ok=True)
        if out_path is None:
            stamp = self.started_at.strftime("%Y-%m-%d_%H-%M-%S")
            out_path = self.meetings_dir / f"meeting_{stamp}.md"

        elapsed = max(0, int((_dt.datetime.now() - self.started_at).total_seconds()))
        mins, secs = divmod(elapsed, 60)
        lines = [
            f"# {self.title}",
            "",
            f"- **Date:** {self.started_at.strftime('%Y-%m-%d %H:%M')}",
            f"- **Duration:** {mins}m {secs}s",
            f"- **Primary Language:** {self.language.upper()}",
            f"- **Segments:** {len(self.entries)}",
            "- **Engine:** TinyASR Voice Typer (100% Offline)",
            "",
            "## Transcript",
            "",
        ]
        if not self.entries:
            lines.append("_(No speech captured)_")
        else:
            for e in self.entries:
                lines.append(f"- **[{e.timestamp}]** `[{e.language}]` {e.text}")
        lines.append("")
        out_path.write_text("\n".join(lines), encoding="utf-8")
        return out_path

    def export_subtitles(self, fmt: str = "srt", out_path: Optional[Path] = None) -> Path:
        """Export captured meeting captions as timestamped `.srt` or `.vtt` subtitles."""
        self.meetings_dir.mkdir(parents=True, exist_ok=True)
        ext = fmt.lower().lstrip(".")
        if out_path is None:
            stamp = self.started_at.strftime("%Y-%m-%d_%H-%M-%S")
            out_path = self.meetings_dir / f"meeting_{stamp}.{ext}"
        cues: list[SubtitleCue] = []
        cursor = 0.0
        for e in self.entries:
            dur = max(1.5, min(6.0, len(e.text) / 14.0))
            cues.append(SubtitleCue(start_s=cursor, end_s=cursor + dur, text=e.text))
            cursor += dur
        return _write_subs(cues, out_path, fmt=ext)
