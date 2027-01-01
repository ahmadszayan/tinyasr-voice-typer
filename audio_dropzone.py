"""Offline Audio File / Voice Note Drop-Zone Transcriber.

Converts `.wav`, `.mp3`, `.ogg`, `.opus`, `.m4a`, `.flac`, or `.webm` voice notes
into 16 kHz mono PCM16 audio and transcribes them 100% offline via TinyASR,
optional TinyLID auto language detection, TextPipeline, and Personal Memory.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import threading
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional, Sequence

from asr_engine import TinyASRStreamSession, get_native_model, has_native_tinyasr_pkg
from memory_store import MemoryStore
from text_pipeline import process_dictated_text
from subtitles import SubtitleCue, export_subtitles as _write_subs, text_to_timed_cues
from tinylid import TinyLIDDetector

SUPPORTED_AUDIO_EXTENSIONS = {".wav", ".mp3", ".ogg", ".opus", ".m4a", ".flac", ".webm"}


@dataclass
class FileTranscriptionResult:
    source_file: str
    detected_language: str
    duration_seconds: float
    raw_text: str
    final_text: str
    cues: list[SubtitleCue] = field(default_factory=list)

    def export_subtitles(self, out_path: Path, fmt: str = "srt") -> Path:
        cues = self.cues or text_to_timed_cues(self.final_text, self.duration_seconds)
        return _write_subs(cues, out_path, fmt=fmt)


def _words_to_cues(words: Sequence, max_chars: int = 80, max_gap_s: float = 0.8, max_len_s: float = 6.0) -> list[SubtitleCue]:
    """Group recognized words into subtitle cues using their real timestamps."""
    cues: list[SubtitleCue] = []
    text, start, end = "", 0.0, 0.0
    for w in words:
        piece = w.text if (w.join or not text) else f" {w.text}"
        too_long = len(text) + len(piece) > max_chars or w.end - start > max_len_s
        sentence_end = text.endswith((".", "?", "!", "।", "…"))
        if text and not w.join and (too_long or sentence_end or w.start - end > max_gap_s):
            cues.append(SubtitleCue(start_s=start, end_s=max(end, start + 0.3), text=text))
            text, piece = "", w.text
        if not text:
            start = w.start
        text += piece
        end = w.end
    if text:
        cues.append(SubtitleCue(start_s=start, end_s=max(end, start + 0.3), text=text))
    return cues


def is_supported_audio_file(path: Path) -> bool:
    return path.suffix.lower() in SUPPORTED_AUDIO_EXTENSIONS


def convert_to_pcm16_wav(src: Path, dst_wav: Path, target_sr: int = 16000) -> float:
    """Convert any supported audio file to 16 kHz mono PCM16 WAV. Returns duration in seconds."""
    if not src.exists():
        raise FileNotFoundError(f"Audio file not found: {src}")

    # Fast path for native 16kHz mono PCM16 WAV (zero external deps)
    if src.suffix.lower() == ".wav":
        try:
            with wave.open(str(src), "rb") as wf:
                if wf.getnchannels() == 1 and wf.getsampwidth() == 2 and wf.getframerate() == target_sr:
                    shutil.copy2(src, dst_wav)
                    return wf.getnframes() / float(target_sr)
        except wave.Error:
            pass

    # Primary converter: ffmpeg (handles WhatsApp .ogg/.opus, .mp3, .m4a, .flac, .webm)
    ffmpeg_bin = shutil.which("ffmpeg")
    if ffmpeg_bin:
        proc = subprocess.run(
            [
                ffmpeg_bin,
                "-y",
                "-i",
                str(src),
                "-ac",
                "1",
                "-ar",
                str(target_sr),
                "-c:a",
                "pcm_s16le",
                str(dst_wav),
            ],
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        if proc.returncode == 0 and dst_wav.exists():
            with wave.open(str(dst_wav), "rb") as wf:
                return wf.getnframes() / float(wf.getframerate() or target_sr)
        raise RuntimeError(f"ffmpeg failed to decode {src.name}: {proc.stderr.strip()[:200]}")

    # Secondary converter: soundfile + numpy resampling
    try:
        import numpy as np  # type: ignore
        import soundfile as sf  # type: ignore

        data, sr = sf.read(str(src), dtype="float32", always_2d=False)
        if data.ndim > 1:
            data = data.mean(axis=1)
        if sr != target_sr and len(data) > 0:
            ratio = target_sr / float(sr)
            new_len = max(1, int(round(len(data) * ratio)))
            x_old = np.linspace(0.0, 1.0, len(data), endpoint=False)
            x_new = np.linspace(0.0, 1.0, new_len, endpoint=False)
            data = np.interp(x_new, x_old, data).astype(np.float32)
        pcm = np.clip(data * 32767.0, -32768, 32767).astype("<i2")
        with wave.open(str(dst_wav), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(target_sr)
            wf.writeframes(pcm.tobytes())
        return len(pcm) / float(target_sr)
    except ImportError as exc:
        raise RuntimeError(
            f"Install ffmpeg (or soundfile) to transcribe {src.suffix} files."
        ) from exc


def _transcribe_with_cli(wav_path: Path, lang: str, models_dir: Path, duration_s: float) -> str:
    """Fallback for installs without the in-process engine: run `tinyasr transcribe`-style streaming."""
    with wave.open(str(wav_path), "rb") as wf:
        pcm = wf.readframes(wf.getnframes())
    collected: list[str] = []
    errors: list[str] = []
    finished = threading.Event()
    session = TinyASRStreamSession(
        language=lang, models_dir=models_dir,
        on_commit=collected.append, on_error=errors.append,
    )
    session.start()
    proc = session._proc
    chunk = 16000 * 2 // 5
    for off in range(0, len(pcm), chunk):
        session._audio_queue.put(pcm[off : off + chunk], timeout=60)
    session._audio_queue.put(None, timeout=60)
    if proc is not None:
        proc.wait(timeout=max(60.0, duration_s * 2))
        finished.wait(0.3)
    if errors and not collected:
        raise RuntimeError(errors[-1])
    return " ".join(t.strip() for t in collected if t.strip()).strip()


def transcribe_audio_file(
    audio_path: Path,
    models_dir: Path,
    language: str = "en",
    auto_detect_lid: bool = False,
    allowed_languages: Optional[Sequence[str]] = None,
    snippets: Optional[dict] = None,
    smart_auto_format: bool = True,
    memory: Optional[MemoryStore] = None,
    progress_cb: Optional[Callable[[str], None]] = None,
) -> FileTranscriptionResult:
    """Transcribe a voice note or audio file completely offline."""
    src = Path(audio_path)
    if not is_supported_audio_file(src):
        raise ValueError(f"Unsupported audio format: {src.suffix}")

    with tempfile.TemporaryDirectory() as td:
        wav_path = Path(td) / "normalized_16k.wav"
        if progress_cb:
            progress_cb(f"Preparing {src.name}...")
        duration = convert_to_pcm16_wav(src, wav_path, target_sr=16000)

        chosen_lang = language
        if auto_detect_lid:
            lid = TinyLIDDetector(models_dir)
            if lid.is_available():
                if progress_cb:
                    progress_cb("Detecting spoken language (TinyLID)...")
                detected, conf = lid.detect_from_wav(wav_path, allowed_languages, fallback_language=language)
                if conf >= 0.45:
                    chosen_lang = detected

        if progress_cb:
            progress_cb(f"Transcribing ({chosen_lang.upper()}, {duration:.1f}s)...")

        cues: list[SubtitleCue] = []
        if has_native_tinyasr_pkg():
            result = get_native_model(chosen_lang, models_dir).transcribe(wav_path, language=chosen_lang)
            raw_text = result.text.strip()
            cues = _words_to_cues(result.words)
        else:
            raw_text = _transcribe_with_cli(wav_path, chosen_lang, models_dir, duration)
        final_text = raw_text
        if final_text and memory is not None:
            final_text = memory.apply(final_text, lang_code=chosen_lang)
        if final_text:
            res = process_dictated_text(
                final_text,
                lang_code=chosen_lang,
                voice_commands=False,
                snippets=snippets or {},
                smart_format=smart_auto_format,
            )
            final_text = res.text

        return FileTranscriptionResult(
            source_file=src.name,
            detected_language=chosen_lang,
            duration_seconds=round(duration, 2),
            raw_text=raw_text,
            final_text=final_text,
            cues=cues,
        )
