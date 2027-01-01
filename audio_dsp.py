"""Balanced Offline Audio DSP & Live Pre-Roll Buffer for TinyASR Voice Typer.

Designed specifically to reduce steady fan/AC/street hum WITHOUT cutting off
quiet speech or word starts:
  1. Gentle 1st-order 75 Hz High-Pass Filter (removes DC offset & fan rumble,
     leaving human speech fundamentals 85-255 Hz and consonants 1-8 kHz intact).
  2. Soft-Knee Adaptive Noise Attenuator (NOT a hard zero-mute gate):
     - Tracks quietest background noise floor smoothly.
     - Fast 5 ms attack so the very first syllable passes cleanly.
     - 320 ms hold/hangover so natural pauses between words stay wide open.
     - Maximum attenuation capped at ~0.42 (-7.5 dB) in 'balanced' mode,
       so even quiet speech in noisy rooms is NEVER dropped!
  3. PreRollBuffer: Keeps the initial ~1.2 s of PCM16 audio so Live TinyLID
     can auto-switch languages mid-start and replay the audio with zero word loss.
"""

from __future__ import annotations

import math
from collections import deque
from typing import Literal, Optional

import numpy as np

FilterPreset = Literal["off", "light", "balanced"]


class BalancedNoiseFilter:
    """Gentle 75 Hz high-pass + soft-knee adaptive noise attenuator for 16 kHz PCM16."""

    def __init__(
        self,
        sample_rate: int = 16000,
        preset: FilterPreset = "balanced",
    ) -> None:
        self.sample_rate = sample_rate
        self.preset: FilterPreset = preset
        # 1st-order RC high-pass at 75 Hz: y[n] = alpha * (y[n-1] + x[n] - x[n-1])
        rc = 1.0 / (2.0 * math.pi * 75.0)
        dt = 1.0 / float(sample_rate)
        self._hp_alpha = rc / (rc + dt)
        self._prev_x = 0.0
        self._prev_y = 0.0

        # Adaptive noise floor & soft-knee envelope state
        self._noise_floor = 0.008  # initial normalized RMS estimate
        self._gain = 1.0
        self._hangover_samples = int(0.32 * sample_rate)  # 320 ms speech hold
        self._hold_counter = 0

    def reset(self) -> None:
        self._prev_x = 0.0
        self._prev_y = 0.0
        self._noise_floor = 0.008
        self._gain = 1.0
        self._hold_counter = 0

    def process_pcm16(self, pcm16_bytes: bytes) -> bytes:
        """Process a 16 kHz mono PCM16 chunk and return filtered PCM16 bytes."""
        if not pcm16_bytes or self.preset == "off":
            return pcm16_bytes

        samples = np.frombuffer(pcm16_bytes, dtype="<i2").astype(np.float32) / 32768.0
        if samples.size == 0:
            return pcm16_bytes

        # 1. Gentle 75 Hz High-Pass Filter (strips fan rumble & DC hum only)
        alpha = self._hp_alpha
        out = np.empty_like(samples)
        prev_x = self._prev_x
        prev_y = self._prev_y
        for i in range(samples.size):
            x = float(samples[i])
            y = alpha * (prev_y + x - prev_x)
            out[i] = y
            prev_x = x
            prev_y = y
        self._prev_x = prev_x
        self._prev_y = prev_y

        # 2. Soft-Knee Adaptive Floor Attenuation (NEVER hard-mutes to zero)
        rms = float(np.sqrt(np.mean(out * out) + 1e-12))

        # Slowly track ambient noise floor downward, very slowly upward when quiet
        if rms < self._noise_floor:
            self._noise_floor = 0.85 * self._noise_floor + 0.15 * rms
        elif rms < self._noise_floor * 1.35:
            self._noise_floor = 0.985 * self._noise_floor + 0.015 * rms
        self._noise_floor = max(0.002, min(0.08, self._noise_floor))

        min_gain = 0.65 if self.preset == "light" else 0.42  # Never drops below -7.5 dB
        speech_thresh = self._noise_floor * (1.35 if self.preset == "light" else 1.50)

        if rms >= speech_thresh:
            self._hold_counter = self._hangover_samples
            target_gain = 1.0
        elif self._hold_counter > 0:
            self._hold_counter = max(0, self._hold_counter - samples.size)
            target_gain = 1.0
        else:
            # Smooth soft-knee ratio between noise_floor and speech_thresh
            ratio = (rms - self._noise_floor) / max(1e-6, speech_thresh - self._noise_floor)
            ratio = max(0.0, min(1.0, ratio))
            target_gain = min_gain + (1.0 - min_gain) * ratio

        # Fast attack (opens immediately on speech), gentle release (no pumping)
        smooth = 0.85 if target_gain > self._gain else 0.25
        self._gain = self._gain + smooth * (target_gain - self._gain)

        out = np.clip(out * self._gain * 32768.0, -32768.0, 32767.0).astype("<i2")
        return out.tobytes()


class StreamResampler:
    """Converts microphone blocks to 16 kHz PCM16 without clicks between blocks.

    Sound above 8 kHz is removed first. Skipping that folds it back into the speech
    range as noise, which makes the engine mishear words.
    """

    def __init__(self, src_rate: int, dst_rate: int = 16000, taps: int = 127) -> None:
        self._step = src_rate / float(dst_rate)
        self._pos = 0.0
        self._last = np.zeros(1, dtype=np.float32)
        self._kernel: Optional[np.ndarray] = None
        if src_rate > dst_rate:
            k = np.arange(taps) - (taps - 1) / 2
            cutoff = 0.45 * dst_rate / src_rate
            h = np.sinc(2 * cutoff * k) * np.blackman(taps)
            self._kernel = (h / h.sum()).astype(np.float32)
            self._tail = np.zeros(taps - 1, dtype=np.float32)

    def process(self, samples: np.ndarray) -> bytes:
        x = np.asarray(samples, dtype=np.float32).reshape(-1)
        if x.size == 0:
            return b""
        if self._kernel is not None:
            joined = np.concatenate((self._tail, x))
            self._tail = joined[-self._tail.size:]
            x = np.convolve(joined, self._kernel, mode="valid").astype(np.float32)
        # self._last is the final sample of the previous block, so positions carry across blocks.
        buf = np.concatenate((self._last, x))
        at = np.arange(self._pos, buf.size - 1, self._step)
        out = np.interp(at, np.arange(buf.size), buf)
        self._pos = (at[-1] + self._step if at.size else self._pos) - (buf.size - 1)
        self._last = buf[-1:]
        return (np.clip(out, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()


class PreRollBuffer:
    """Stores the opening ~1.2 seconds of a dictation session for Live TinyLID switching.

    When TinyLID detects a different language after ~1.2 s of speech, the app switches
    to that language pack and replays `get_bytes()` so zero opening words are lost.
    """

    def __init__(self, sample_rate: int = 16000, max_seconds: float = 1.5) -> None:
        self.sample_rate = sample_rate
        self.max_bytes = int(sample_rate * 2 * max_seconds)
        self._chunks: deque[bytes] = deque()
        self._total_bytes = 0
        self.lid_checked = False

    def clear(self) -> None:
        self._chunks.clear()
        self._total_bytes = 0
        self.lid_checked = False

    def append(self, pcm16_bytes: bytes) -> None:
        if not pcm16_bytes:
            return
        self._chunks.append(pcm16_bytes)
        self._total_bytes += len(pcm16_bytes)
        while self._total_bytes > self.max_bytes and self._chunks:
            dropped = self._chunks.popleft()
            self._total_bytes -= len(dropped)

    @property
    def duration_seconds(self) -> float:
        return self._total_bytes / float(self.sample_rate * 2)

    def get_bytes(self) -> bytes:
        return b"".join(self._chunks)
