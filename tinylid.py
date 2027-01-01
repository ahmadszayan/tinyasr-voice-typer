"""Offline Spoken Language Identification (TinyLID) integration.

Uses Telegram TinyASR's official `tinylid.bin` (~3.88 MB) model to automatically
detect which of the user's installed/pinned languages is being spoken without
pressing any manual switch hotkey.
"""

from __future__ import annotations

import json
import subprocess
import tempfile
import wave
from pathlib import Path
from typing import Optional, Sequence

from asr_engine import find_rust_helper, find_tinyasr_cli
from models_catalog import PACK_BY_CODE

TINYLID_FILENAME = "tinylid.bin"

_DETECTOR_CACHE: dict[str, object] = {}


def _detect_native(wav_path: Path, lid_path: Path, models_dir: Path, allowed: list[str]) -> Optional[str]:
    """Detect which of `allowed` is spoken with the bundled in-process engine.

    The engine only answers with a language its own recognizer has, and raises
    ValueError when the detected language belongs to another pack, so each
    installed pack is asked in turn.
    """
    from tinyasr import NativeDetector, _audio

    from asr_engine import get_native_model, resolve_model_paths
    from models_catalog import get_pack, is_pack_installed

    codes = [c for c in allowed if is_pack_installed(c, models_dir)]
    if len(codes) < 2:
        return None
    _, vad_path = resolve_model_paths(codes[0], models_dir, prefer_uncompressed=True)
    detector = _DETECTOR_CACHE.get(str(lid_path))
    if detector is None:
        detector = NativeDetector(lid_path.read_bytes(), Path(vad_path).read_bytes(), 1)
        _DETECTOR_CACHE[str(lid_path)] = detector

    by_pack: dict[str, list[str]] = {}
    for c in codes:
        by_pack.setdefault(get_pack(c).tzf_name, []).append(c)
    groups = list(by_pack.values())
    for i, group in enumerate(groups):
        if i == len(groups) - 1 and len(group) == 1 and len(groups) > 1:
            return group[0]  # every other pack was ruled out
        model = get_native_model(group[0], models_dir)
        try:
            pieces = model._native.transcribe(_audio.chunks(wav_path), codes, detector)
        except ValueError:
            continue
        return pieces[0][0] if pieces else None
    return None


class TinyLIDDetector:
    """Identifies spoken language from 16 kHz mono PCM16 audio using TinyLID."""

    def __init__(self, models_dir: Path, sample_rate: int = 16000) -> None:
        self.models_dir = Path(models_dir)
        self.sample_rate = sample_rate

    @property
    def model_path(self) -> Path:
        return self.models_dir / TINYLID_FILENAME

    def is_available(self) -> bool:
        return self.model_path.exists() and self.model_path.stat().st_size > 100_000

    def detect_from_pcm(
        self,
        pcm16_bytes: bytes,
        allowed_languages: Optional[Sequence[str]] = None,
        fallback_language: str = "en",
    ) -> tuple[str, float]:
        """Detect language code and confidence score (0.0-1.0) from raw 16kHz PCM16 audio."""
        if not pcm16_bytes or len(pcm16_bytes) < self.sample_rate:  # < 0.5s audio
            return fallback_language, 0.0

        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
            tmp_path = Path(tmp.name)
        try:
            with wave.open(str(tmp_path), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(self.sample_rate)
                wf.writeframes(pcm16_bytes)
            return self.detect_from_wav(tmp_path, allowed_languages, fallback_language)
        finally:
            tmp_path.unlink(missing_ok=True)

    def detect_from_wav(
        self,
        wav_path: Path,
        allowed_languages: Optional[Sequence[str]] = None,
        fallback_language: str = "en",
    ) -> tuple[str, float]:
        """Run TinyLID against a 16kHz mono WAV file and filter to installed languages."""
        allowed = [c for c in (allowed_languages or []) if c in PACK_BY_CODE]
        if not self.is_available():
            return fallback_language, 0.0

        # 0. In-process engine (the one bundled in the released app)
        try:
            found = _detect_native(Path(wav_path), self.model_path, self.models_dir, allowed)
            if found in allowed:
                return found, 1.0
        except Exception:
            pass

        # 1. Try native Rust helper (--lid mode) if available
        rust_bin = find_rust_helper()
        if rust_bin:
            try:
                proc = subprocess.run(
                    [str(rust_bin), "--lid", str(self.model_path), "--wav", str(wav_path)],
                    capture_output=True,
                    text=True,
                    timeout=5.0,
                    check=False,
                )
                if proc.returncode == 0 and proc.stdout.strip():
                    data = json.loads(proc.stdout.strip().splitlines()[-1])
                    return self._select_best_language(data, allowed, fallback_language)
            except Exception:
                pass

        # 2. Try tinyasr-python CLI (`tinyasr lid`)
        cli = find_tinyasr_cli()
        if cli:
            try:
                proc = subprocess.run(
                    [cli, "lid", "--model", str(self.model_path), "--audio", str(wav_path), "--json"],
                    capture_output=True,
                    text=True,
                    timeout=6.0,
                    check=False,
                )
                if proc.returncode == 0 and proc.stdout.strip():
                    data = json.loads(proc.stdout.strip().splitlines()[-1])
                    return self._select_best_language(data, allowed, fallback_language)
            except Exception:
                pass

        return fallback_language, 0.0

    @staticmethod
    def _select_best_language(
        payload: dict,
        allowed: list[str],
        fallback_language: str,
    ) -> tuple[str, float]:
        """Pick highest-scoring allowed language from TinyLID JSON response."""
        probs = payload.get("probabilities") or payload.get("scores") or {}
        if isinstance(probs, dict) and probs:
            candidates = (
                [(lang, float(score)) for lang, score in probs.items() if lang in allowed]
                if allowed
                else [(lang, float(score)) for lang, score in probs.items() if lang in PACK_BY_CODE]
            )
            if candidates:
                best_lang, best_score = max(candidates, key=lambda kv: kv[1])
                return best_lang, max(0.0, min(1.0, best_score))

        lang = str(payload.get("language", "")).strip().lower()
        conf = float(payload.get("confidence", 0.0))
        if lang and (not allowed or lang in allowed) and lang in PACK_BY_CODE:
            return lang, max(0.0, min(1.0, conf))
        return fallback_language, 0.0
