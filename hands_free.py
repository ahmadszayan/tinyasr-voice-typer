"""Optional Hands-Free Auto-Pause & Wake-Word Controller (Zero Extra Models).

Uses lightweight RMS speech energy hysteresis to automatically start dictation
when you speak and auto-commit after configurable silence, with optional
TinyASR text-based wake-word gating (e.g. "start typing", "dictate").
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional


DEFAULT_WAKE_WORDS = ("start typing", "dictate", "টাইপ করো")


@dataclass(frozen=True)
class HandsFreeEvent:
    action: str  # "none" | "start" | "commit"
    rms: float
    state: str


class HandsFreeController:
    """Deterministic VAD-style energy state machine for hands-free dictation."""

    def __init__(
        self,
        speech_rms_threshold: float = 0.022,
        speech_onset_ms: int = 240,
        silence_pause_s: float = 1.8,
        wake_word_enabled: bool = False,
        wake_words: tuple[str, ...] = DEFAULT_WAKE_WORDS,
    ) -> None:
        self.speech_rms_threshold = max(0.005, float(speech_rms_threshold))
        self.speech_onset_ms = max(80, int(speech_onset_ms))
        self.silence_pause_s = max(0.6, float(silence_pause_s))
        self.wake_word_enabled = bool(wake_word_enabled)
        self.wake_words = tuple(w.strip().lower() for w in wake_words if w.strip())
        self.state = "idle"  # "idle" | "listening"
        self._speech_ms = 0.0
        self._silence_ms = 0.0

    def reset(self) -> None:
        self.state = "idle"
        self._speech_ms = 0.0
        self._silence_ms = 0.0

    def feed_rms(self, rms: float, frame_ms: float) -> HandsFreeEvent:
        """Process one audio frame's RMS energy and return any state transition."""
        rms = max(0.0, float(rms))
        frame_ms = max(1.0, float(frame_ms))
        is_speech = rms >= self.speech_rms_threshold

        if self.state == "idle":
            if is_speech:
                self._speech_ms += frame_ms
                if self._speech_ms >= self.speech_onset_ms:
                    self.state = "listening"
                    self._silence_ms = 0.0
                    return HandsFreeEvent(action="start", rms=rms, state=self.state)
            else:
                self._speech_ms = 0.0
            return HandsFreeEvent(action="none", rms=rms, state=self.state)

        # state == "listening"
        if is_speech:
            self._silence_ms = 0.0
            return HandsFreeEvent(action="none", rms=rms, state=self.state)

        self._silence_ms += frame_ms
        if self._silence_ms >= self.silence_pause_s * 1000.0:
            self.reset()
            return HandsFreeEvent(action="commit", rms=rms, state=self.state)
        return HandsFreeEvent(action="none", rms=rms, state=self.state)

    def strip_wake_word(self, text: str) -> Optional[str]:
        """If wake-word gating is enabled, require a leading wake word and return remaining text.

        Returns None when wake-word gating is enabled and no wake word matched.
        When wake-word gating is disabled, returns the text unchanged.
        """
        raw = (text or "").strip()
        if not self.wake_word_enabled:
            return raw
        if not raw:
            return None
        lower = raw.lower()
        for ww in self.wake_words:
            if lower == ww:
                return ""
            m = re.match(rf"^{re.escape(ww)}[\s,:\-–—]+(.*)$", raw, flags=re.IGNORECASE)
            if m:
                return m.group(1).strip()
        return None
