"""5-Second Ambient Mic Calibration & Auto-Threshold Recommender.

Measures background noise floor (fan, AC, traffic) over a short silent sample
and computes the safest Hands-Free RMS threshold and Noise Filter preset
without cutting off normal speech.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Optional

import numpy as np


@dataclass(frozen=True)
class CalibrationResult:
    ambient_rms: float
    peak_rms: float
    recommended_threshold: float
    recommended_noise_filter: str  # "off" | "balanced" | "strong"
    summary: str


def compute_calibration_from_rms(rms_samples: Iterable[float]) -> CalibrationResult:
    """Compute recommended hands-free speech threshold & noise filter from ambient RMS values."""
    vals = [max(0.0, float(v)) for v in rms_samples]
    if not vals:
        return CalibrationResult(
            ambient_rms=0.006,
            peak_rms=0.010,
            recommended_threshold=0.022,
            recommended_noise_filter="balanced",
            summary="No audio samples captured; kept balanced defaults (threshold 0.022).",
        )

    arr = np.asarray(vals, dtype=np.float64)
    # Use 75th percentile as steady ambient floor so brief coughs/clicks don't skew it
    ambient = float(np.percentile(arr, 75))
    peak = float(np.max(arr))

    # Speech threshold safely above ambient floor, clamped to [0.015, 0.085]
    threshold = round(max(0.015, min(0.085, ambient * 2.6 + 0.006)), 4)

    if ambient < 0.004:
        preset = "off"
        env_label = "Quiet room"
    elif ambient < 0.018:
        preset = "balanced"
        env_label = "Moderate ambient noise (fan/AC)"
    else:
        preset = "strong"
        env_label = "Noisy environment"

    return CalibrationResult(
        ambient_rms=round(ambient, 5),
        peak_rms=round(peak, 5),
        recommended_threshold=threshold,
        recommended_noise_filter=preset,
        summary=f"{env_label}: ambient RMS {ambient:.4f} -> threshold {threshold:.4f}, filter '{preset}'.",
    )


def run_live_mic_calibration(
    duration_s: float = 5.0,
    sample_rate: int = 16000,
    device: Optional[object] = None,
) -> CalibrationResult:
    """Capture `duration_s` seconds of silence from the active mic and calibrate."""
    import sounddevice as sd

    frames = max(1, int(sample_rate * max(1.0, float(duration_s))))
    dev_arg = None if device in (None, "", "default") else device
    recording = sd.rec(frames, samplerate=sample_rate, channels=1, dtype="float32", device=dev_arg)
    sd.wait()
    mono = recording.reshape(-1)
    chunk = max(160, int(sample_rate * 0.1))  # 100ms chunks
    rms_vals: list[float] = []
    for i in range(0, len(mono), chunk):
        seg = mono[i : i + chunk]
        if len(seg) > 0:
            rms_vals.append(float(np.sqrt(np.mean(seg * seg))))
    return compute_calibration_from_rms(rms_vals)
