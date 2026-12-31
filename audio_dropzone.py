"""Offline Audio File / Voice Note Drop-Zone Transcriber.

Converts `.wav`, `.mp3`, `.ogg`, `.opus`, `.m4a`, `.flac`, or `.webm` voice notes
into 16 kHz mono PCM16 audio and transcribes them 100% offline via TinyASR,
optional TinyLID auto language detection, TextPipeline, and Personal Memory.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional, Sequence

from asr_engine import TinyASRStreamSession
from memory_store import MemoryStore
from text_pipeline import process_dictated_text
from subtitles import export_subtitles as _write_subs, text_to_timed_cues
from tinylid import TinyLIDDetector

SUPPORTED_AUDIO_EXTENSIONS = {".wav", ".mp3", ".ogg", ".opus", ".m4a", ".flac", ".webm"}


@dataclass
class FileTranscriptionResult:
    source_file: str
    detected_language: str
    duration_seconds: float
    raw_text: str
    final_text: str

    def export_subtitles(self, out_path: Path, fmt: str = "srt") -> Path:
        cues = text_to_timed_cues(self.final_text, self.duration_seconds)
        return _write_subs(cues, out_path, fmt=fmt)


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

        with wave.open(str(wav_path), "rb") as wf:
            pcm_bytes = wf.readframes(wf.getnframes())

        collected: list[str] = []
        session = TinyASRStreamSession(
            language=chosen_lang,
            models_dir=models_dir,
            on_partial=lambda _t: None,
            on_commit=lambda text: collected.append(text),
            on_error=lambda _err: None,
        )
        session.start()
        try:
            chunk_bytes = 16000 * 2 // 5  # 200 ms chunks
            for offset in range(0, len(pcm_bytes), chunk_bytes):
                session.feed_pcm16(pcm_bytes[offset : offset + chunk_bytes])
        finally:
            session.stop(flush=True)

        raw_text = " ".join(t.strip() for t in collected if t.strip()).strip()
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
        )
