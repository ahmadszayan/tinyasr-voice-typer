"""Media, Subtitles & Dual-Speaker Pro Module (100% Offline).

Includes:
- Batch Audio Folder Transcriber (.ogg/.mp3/.wav/.m4a/.flac -> .txt + .srt)
- Dual-Speaker Separation Log ([You] Mic vs [Remote] System Audio)
- YouTube-Standard Subtitle Line-Break (<=42 chars/line, max 2 lines) & Reading-Speed Optimizer
- Voice Note Playback & Clickable Timestamp Seeker (soundfile + sounddevice)
"""

from __future__ import annotations

import datetime as _dt
import textwrap
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from subtitles import SubtitleCue, render_srt, render_vtt


SUPPORTED_AUDIO_EXTS = {".wav", ".mp3", ".ogg", ".opus", ".flac", ".m4a"}


# ── 1. Subtitle Line-Break & Reading-Speed Optimizer ─────────────────────────

def optimize_subtitle_segments(
    segments: list[SubtitleCue],
    max_line_chars: int = 42,
    max_lines: int = 2,
    min_duration_s: float = 1.2,
    max_duration_s: float = 6.5,
) -> list[SubtitleCue]:
    """Wrap subtitle lines to <=42 chars (YouTube standard) and balance display timings."""
    out: list[SubtitleCue] = []
    max_block_chars = max_line_chars * max_lines

    for seg in segments:
        clean = " ".join((seg.text or "").split())
        if not clean:
            continue

        # Split overly long segments into balanced sub-cues
        raw_chunks = textwrap.wrap(clean, width=max_block_chars, break_long_words=False) or [clean]
        total_dur = max(min_duration_s, seg.end_s - seg.start_s)
        per_dur = max(min_duration_s, min(max_duration_s, total_dur / len(raw_chunks)))

        cursor = seg.start_s
        for chunk in raw_chunks:
            lines = textwrap.wrap(chunk, width=max_line_chars, break_long_words=False)[:max_lines]
            wrapped = "\n".join(lines)
            end_s = round(cursor + per_dur, 3)
            out.append(SubtitleCue(start_s=round(cursor, 3), end_s=end_s, text=wrapped))
            cursor = end_s

    return out


# ── 2. Dual-Speaker Separation Log ([You] vs [Remote]) ───────────────────────

@dataclass(frozen=True)
class SpeakerLine:
    speaker: str  # "You" | "Remote"
    start_s: float
    end_s: float
    text: str


class DualSpeakerCaptionLog:
    """Separates microphone ([You]) and loopback system audio ([Remote]) captions."""

    def __init__(self) -> None:
        self._lines: list[SpeakerLine] = []

    def add_line(self, speaker: str, text: str, start_s: float, end_s: float) -> Optional[SpeakerLine]:
        cleaned = (text or "").strip()
        if not cleaned:
            return None
        label = "You" if speaker.lower() in ("you", "mic", "local") else "Remote"
        entry = SpeakerLine(speaker=label, start_s=max(0.0, float(start_s)), end_s=max(float(start_s) + 0.5, float(end_s)), text=cleaned)
        self._lines.append(entry)
        self._lines.sort(key=lambda x: x.start_s)
        return entry

    def lines(self) -> list[SpeakerLine]:
        return list(self._lines)

    def to_markdown(self, title: str = "Dual-Speaker Meeting Transcript") -> str:
        out = [f"# {title}", f"_Recorded {_dt.datetime.now().strftime('%Y-%m-%d %H:%M')}_", ""]
        for ln in self._lines:
            mm, ss = divmod(int(ln.start_s), 60)
            out.append(f"- **[{mm:02d}:{ss:02d}] [{ln.speaker}]** {ln.text}")
        return "\n".join(out) + "\n"

    def to_subtitles(self, fmt: str = "srt") -> str:
        segs = [
            SubtitleCue(start_s=ln.start_s, end_s=ln.end_s, text=f"[{ln.speaker}] {ln.text}")
            for ln in self._lines
        ]
        opt = optimize_subtitle_segments(segs)
        return render_vtt(opt) if fmt.lower() == "vtt" else render_srt(opt)


# ── 3. Batch Audio Folder Transcriber ────────────────────────────────────────

@dataclass(frozen=True)
class BatchFileResult:
    source_path: Path
    txt_path: Optional[Path]
    srt_path: Optional[Path]
    ok: bool
    error: str = ""


def batch_transcribe_folder(
    input_dir: Path,
    output_dir: Path,
    transcribe_fn: Callable[[Path], list[SubtitleCue]],
    on_progress: Optional[Callable[[int, int, Path], None]] = None,
) -> list[BatchFileResult]:
    """Batch transcribe all supported audio files in `input_dir` to `.txt` and optimized `.srt`."""
    in_path = Path(input_dir)
    out_path = Path(output_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    files = sorted(p for p in in_path.iterdir() if p.is_file() and p.suffix.lower() in SUPPORTED_AUDIO_EXTS)
    results: list[BatchFileResult] = []
    total = len(files)

    for idx, audio_file in enumerate(files, 1):
        if on_progress:
            on_progress(idx, total, audio_file)
        try:
            segs = transcribe_fn(audio_file)
            opt_segs = optimize_subtitle_segments(segs)
            txt_file = out_path / f"{audio_file.stem}.txt"
            srt_file = out_path / f"{audio_file.stem}.srt"
            txt_file.write_text("\n".join(s.text.replace("\n", " ") for s in opt_segs) + "\n", encoding="utf-8")
            srt_file.write_text(render_srt(opt_segs), encoding="utf-8")
            results.append(BatchFileResult(audio_file, txt_file, srt_file, ok=True))
        except Exception as exc:
            results.append(BatchFileResult(audio_file, None, None, ok=False, error=str(exc)))

    return results


# ── 4. Voice Note Playback & Clickable Timestamp Seeker ──────────────────────

class AudioTimestampPlayer:
    """Plays an audio file from any clicked transcript timestamp (start_s)."""

    def __init__(self) -> None:
        self._data = None
        self._sr: int = 16000
        self._loaded_path: Optional[Path] = None

    def load(self, audio_path: Path) -> float:
        import soundfile as sf

        data, sr = sf.read(str(audio_path), dtype="float32")
        self._data = data
        self._sr = int(sr)
        self._loaded_path = Path(audio_path)
        return round(len(data) / float(sr), 2)

    def play_from(self, start_s: float) -> float:
        """Seek to `start_s` seconds and play asynchronously via sounddevice."""
        if self._data is None:
            raise RuntimeError("No audio file loaded.")
        import sounddevice as sd

        idx = max(0, min(len(self._data) - 1, int(float(start_s) * self._sr)))
        sd.stop()
        sd.play(self._data[idx:], samplerate=self._sr)
        return round(idx / float(self._sr), 2)

    def stop(self) -> None:
        try:
            import sounddevice as sd
            sd.stop()
        except Exception:
            pass
