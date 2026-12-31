"""Privacy, Security, Capsule Customization & RAM Efficiency (Zero Extra Packages).

Includes:
- Private / Incognito Dictation Mode (1-click pause for History, Stats, Clipboard Ring, Training)
- Password-Protected Encrypted Backup (.tinyasr-enc using PBKDF2-HMAC-SHA256 + HMAC authentication)
- Capsule Opacity, Mini-Dot Mode & Custom Size configuration
- RAM Auto-Unload Idle Timer (frees cached ASR model after configurable idle minutes)
- Custom Audio Feedback Sound (volume-controlled tone synth or user .wav file)
"""

from __future__ import annotations

import hashlib
import hmac
import os
import struct
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

import numpy as np

from backup_restore import create_backup, restore_backup


# ── 1. Private / Incognito Dictation Mode ────────────────────────────────────

class IncognitoController:
    """Temporarily pauses all local logging (History, Stats, Clipboard Ring, Training)."""

    def __init__(self, enabled: bool = False) -> None:
        self.enabled = bool(enabled)

    def toggle(self) -> bool:
        self.enabled = not self.enabled
        return self.enabled

    def should_record_local_data(self) -> bool:
        return not self.enabled


# ── 2. Password-Protected Encrypted Backup (.tinyasr-enc) ────────────────────

_ENC_MAGIC = b"TASRENC1"
_PBKDF2_ITERS = 200_000


def _derive_keys(password: str, salt: bytes) -> tuple[bytes, bytes]:
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PBKDF2_ITERS, dklen=64)
    return dk[:32], dk[32:]


def _keystream_xor(enc_key: bytes, nonce: bytes, data: bytes) -> bytes:
    out = bytearray(len(data))
    block_idx = 0
    pos = 0
    while pos < len(data):
        block = hashlib.sha256(enc_key + nonce + struct.pack(">I", block_idx)).digest()
        chunk = data[pos : pos + len(block)]
        for i, b in enumerate(chunk):
            out[pos + i] = b ^ block[i]
        pos += len(chunk)
        block_idx += 1
    return bytes(out)


def encrypt_bytes(plaintext: bytes, password: str) -> bytes:
    if not password or len(password) < 4:
        raise ValueError("Backup password must be at least 4 characters.")
    salt = os.urandom(16)
    nonce = os.urandom(16)
    enc_key, mac_key = _derive_keys(password, salt)
    ciphertext = _keystream_xor(enc_key, nonce, plaintext)
    header = _ENC_MAGIC + salt + nonce
    tag = hmac.new(mac_key, header + ciphertext, hashlib.sha256).digest()
    return header + tag + ciphertext


def decrypt_bytes(blob: bytes, password: str) -> bytes:
    if len(blob) < 72 or not blob.startswith(_ENC_MAGIC):
        raise ValueError("Not a valid encrypted TinyASR backup file.")
    salt = blob[8:24]
    nonce = blob[24:40]
    tag = blob[40:72]
    ciphertext = blob[72:]
    enc_key, mac_key = _derive_keys(password, salt)
    expected = hmac.new(mac_key, blob[:40] + ciphertext, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, expected):
        raise ValueError("Incorrect password or corrupted backup file.")
    return _keystream_xor(enc_key, nonce, ciphertext)


def create_encrypted_backup(config_path: Path, user_data_dir: Path, out_path: Path, password: str) -> Path:
    tmp_zip = Path(out_path).with_suffix(".tmp.zip")
    try:
        create_backup(config_path, user_data_dir, tmp_zip)
        enc = encrypt_bytes(tmp_zip.read_bytes(), password)
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        Path(out_path).write_bytes(enc)
        return Path(out_path)
    finally:
        if tmp_zip.exists():
            tmp_zip.unlink()


def restore_encrypted_backup(enc_path: Path, config_path: Path, user_data_dir: Path, password: str) -> list[str]:
    plaintext = decrypt_bytes(Path(enc_path).read_bytes(), password)
    tmp_zip = Path(enc_path).with_suffix(".restore.tmp.zip")
    try:
        tmp_zip.write_bytes(plaintext)
        return restore_backup(tmp_zip, config_path, user_data_dir)
    finally:
        if tmp_zip.exists():
            tmp_zip.unlink()


# ── 3. Capsule Opacity, Mini-Dot Mode & Custom Size ──────────────────────────

@dataclass(frozen=True)
class CapsuleDisplayConfig:
    mode: str = "pill"        # "pill" | "mini_dot"
    size: str = "normal"      # "compact" | "normal" | "large"
    opacity: float = 0.96     # 0.45 .. 1.0

    def dimensions(self) -> tuple[int, int]:
        if self.mode == "mini_dot":
            return (42, 42)
        if self.size == "compact":
            return (248, 40)
        if self.size == "large":
            return (344, 54)
        return (296, 48)

    def clamped_opacity(self) -> float:
        return round(max(0.45, min(1.0, float(self.opacity))), 2)


# ── 4. RAM Auto-Unload Idle Timer ────────────────────────────────────────────

class ModelIdleUnloader:
    """Tracks idle time and invokes `unload_fn` after `idle_minutes` of inactivity."""

    def __init__(self, idle_minutes: int = 15, unload_fn: Optional[Callable[[], None]] = None) -> None:
        self.idle_minutes = max(0, int(idle_minutes))
        self._unload_fn = unload_fn
        self._last_active = time.monotonic()
        self.unloaded = False

    def touch(self, now: Optional[float] = None) -> None:
        self._last_active = time.monotonic() if now is None else float(now)
        self.unloaded = False

    def check(self, now: Optional[float] = None) -> bool:
        """Return True if the model was unloaded on this check."""
        if self.idle_minutes <= 0 or self.unloaded:
            return False
        cur = time.monotonic() if now is None else float(now)
        if (cur - self._last_active) >= self.idle_minutes * 60.0:
            if self._unload_fn is not None:
                self._unload_fn()
            self.unloaded = True
            return True
        return False


# ── 5. Custom Audio Feedback Sound ───────────────────────────────────────────

def synthesize_cue_wave(kind: str = "start", volume: float = 0.35, sample_rate: int = 16000) -> np.ndarray:
    """Synthesize a clean, soft start/stop audio cue with adjustable volume (0.0 - 1.0)."""
    vol = max(0.0, min(1.0, float(volume)))
    dur = 0.085
    t = np.linspace(0, dur, int(sample_rate * dur), endpoint=False, dtype=np.float32)
    freq = 780.0 if kind == "start" else 520.0
    env = np.sin(np.pi * t / dur).astype(np.float32)
    return (np.sin(2.0 * np.pi * freq * t) * env * vol).astype(np.float32)


def play_custom_cue(kind: str = "start", volume: float = 0.35, custom_wav_path: str = "") -> bool:
    """Play either a user-supplied .wav file or synthesized tone with volume control."""
    try:
        import sounddevice as sd
        if custom_wav_path and Path(custom_wav_path).is_file():
            import soundfile as sf
            data, sr = sf.read(custom_wav_path, dtype="float32")
            sd.play(data * max(0.0, min(1.0, float(volume))), samplerate=sr)
            return True
        wave = synthesize_cue_wave(kind=kind, volume=volume)
        sd.play(wave, samplerate=16000)
        return True
    except Exception:
        return False
