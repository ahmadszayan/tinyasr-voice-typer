"""Real-World Audio Quality, Auto-Reconnect Watchdog & Multi-Language Preset Lexicon Packs.

Includes:
1. Pre-Built Multi-Language Domain Lexicon Packs (Bengali, English, Hindi, Arabic,
   Spanish, French, German — covering Office, Software Dev, Medical & Legal terms)
2. Audio Health & Mic Clipping Warning Monitor (detects clipping, too-quiet, dead mic)
3. Smart Audio Device Watchdog & Auto-Reconnect (recovers from USB mic unplug/driver hang)
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable, Optional

import numpy as np


# ── 1. Multi-Language Preset Lexicon Packs (BN + EN + HI + AR + ES + FR + DE) ─

MULTILANG_LEXICON_PACKS: dict[str, dict[str, dict[str, str]]] = {
    "bn": {
        "office_tech": {
            "গিটহাব": "GitHub",
            "পাইথন": "Python",
            "এপিআই": "API",
            "হোয়াটসঅ্যাপ": "WhatsApp",
            "হোয়াটসঅ্যাপ": "WhatsApp",
            "ভিএস কোড": "VS Code",
            "ডকার": "Docker",
            "এক্সেল": "Excel",
            "পাওয়ারপয়েন্ট": "PowerPoint",
            "পিডিএফ": "PDF",
            "ইউআরএল": "URL",
            "মিটিং লিংক": "meeting link",
            "ডেডলাইন": "ডেডলাইন",
            "ইনভয়েস": "ইনভয়েস",
            "কোয়ার্টারলি": "কোয়ার্টারলি",
        },
        "medical_legal": {
            "প্রেসক্রিপশন": "প্রেসক্রিপশন",
            "অ্যান্টিবায়োটিক": "অ্যান্টিবায়োটিক",
            "ইসিজি": "ECG",
            "এমআরআই": "MRI",
            "এফিডেভিট": "অ্যাফিডেভিট",
            "অ্যাগ্রিমেন্ট": "অ্যাগ্রিমেন্ট",
            "ভ্যাট": "VAT",
            "টিন সার্টিফিকেট": "TIN Certificate",
        },
    },
    "en": {
        "office_tech": {
            "get hub": "GitHub",
            "v s code": "VS Code",
            "a p i": "API",
            "s q l": "SQL",
            "jason": "JSON",
            "pie test": "pytest",
            "kube ctl": "kubectl",
            "type script": "TypeScript",
            "next j s": "Next.js",
            "node j s": "Node.js",
            "q one": "Q1",
            "q two": "Q2",
            "q three": "Q3",
            "q four": "Q4",
        },
        "medical_legal": {
            "n d a": "NDA",
            "s l a": "SLA",
            "m r i": "MRI",
            "e c g": "ECG",
            "hippa": "HIPAA",
            "g d p r": "GDPR",
        },
    },
    "hi": {
        "office_tech": {
            "गिटहब": "GitHub",
            "पायथन": "Python",
            "एपीआई": "API",
            "व्हाट्सएप": "WhatsApp",
            "पीडीएफ": "PDF",
        },
    },
    "ar": {
        "office_tech": {
            "جيت هاب": "GitHub",
            "بايثون": "Python",
            "واتساب": "WhatsApp",
            "بي دي إف": "PDF",
        },
    },
    "es": {
        "office_tech": {
            "git hub": "GitHub",
            "api": "API",
            "pdf": "PDF",
            "whatsapp": "WhatsApp",
        },
    },
    "fr": {
        "office_tech": {
            "git hub": "GitHub",
            "api": "API",
            "pdf": "PDF",
            "courriel": "e-mail",
        },
    },
    "de": {
        "office_tech": {
            "git hub": "GitHub",
            "api": "API",
            "pdf": "PDF",
            "dsgvo": "DSGVO",
        },
    },
}


def list_available_lexicon_languages() -> list[str]:
    return sorted(MULTILANG_LEXICON_PACKS.keys())


def get_lexicon_pack(lang_code: str, domain: str = "all") -> dict[str, str]:
    """Return preset lexicon entries for `lang_code` (or empty dict if not bundled)."""
    packs = MULTILANG_LEXICON_PACKS.get((lang_code or "en").lower(), {})
    if domain == "all":
        merged: dict[str, str] = {}
        for d in packs.values():
            merged.update(d)
        return merged
    return dict(packs.get(domain, {}))


# ── 2. Audio Health & Mic Clipping Warning Monitor ───────────────────────────

@dataclass(frozen=True)
class AudioHealthStatus:
    state: str  # "ok" | "clipping" | "too_quiet" | "silent_device"
    peak: float
    rms: float
    message: str


class AudioHealthMonitor:
    """Monitors live float32 audio frames for mic clipping or dead/silent input."""

    def __init__(self, clip_threshold: float = 0.98, quiet_rms: float = 0.002) -> None:
        self.clip_threshold = float(clip_threshold)
        self.quiet_rms = float(quiet_rms)
        self._zero_frames = 0

    def inspect_frame(self, samples: np.ndarray) -> AudioHealthStatus:
        arr = np.asarray(samples, dtype=np.float32).reshape(-1)
        if arr.size == 0:
            return AudioHealthStatus("silent_device", 0.0, 0.0, "Empty audio frame.")
        peak = float(np.max(np.abs(arr)))
        rms = float(np.sqrt(np.mean(arr * arr)))

        if peak == 0.0:
            self._zero_frames += 1
            if self._zero_frames >= 5:
                return AudioHealthStatus("silent_device", 0.0, 0.0, "Microphone appears muted or disconnected.")
            return AudioHealthStatus("too_quiet", 0.0, 0.0, "Very low mic signal.")

        self._zero_frames = 0
        clipped_ratio = float(np.mean(np.abs(arr) >= self.clip_threshold))
        if clipped_ratio >= 0.02 or peak >= 0.995:
            return AudioHealthStatus(
                "clipping",
                round(peak, 4),
                round(rms, 4),
                "Mic audio is clipping — move slightly back or lower mic gain.",
            )
        if rms < self.quiet_rms:
            return AudioHealthStatus("too_quiet", round(peak, 4), round(rms, 4), "Mic input is very quiet.")
        return AudioHealthStatus("ok", round(peak, 4), round(rms, 4), "Audio level healthy.")


# ── 3. Smart Audio Device Watchdog & Auto-Reconnect ──────────────────────────

class AudioDeviceWatchdog:
    """Detects hung audio streams or unplugged USB mics and triggers auto-reconnect."""

    def __init__(
        self,
        timeout_s: float = 4.0,
        reconnect_fn: Optional[Callable[[], bool]] = None,
    ) -> None:
        self.timeout_s = max(1.0, float(timeout_s))
        self._reconnect_fn = reconnect_fn
        self._last_frame_ts = time.monotonic()
        self.reconnect_count = 0

    def heartbeat(self, now: Optional[float] = None) -> None:
        self._last_frame_ts = time.monotonic() if now is None else float(now)

    def check_and_recover(self, is_recording: bool, now: Optional[float] = None) -> bool:
        """Return True if a stalled stream was detected and reconnect was triggered."""
        if not is_recording:
            return False
        cur = time.monotonic() if now is None else float(now)
        if (cur - self._last_frame_ts) >= self.timeout_s:
            self._last_frame_ts = cur
            self.reconnect_count += 1
            if self._reconnect_fn is not None:
                return bool(self._reconnect_fn())
            return True
        return False
