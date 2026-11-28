"""Lightweight prosody features (numpy only) for one user turn of 16 kHz mono audio."""

from __future__ import annotations

import numpy as np

SR = 16000
FRAME = 400  # 25 ms
HOP = 160  # 10 ms
F0_MIN, F0_MAX = 70.0, 400.0


def _frames(x: np.ndarray) -> np.ndarray:
    if len(x) < FRAME:
        x = np.pad(x, (0, FRAME - len(x)))
    n = 1 + (len(x) - FRAME) // HOP
    idx = np.arange(FRAME)[None, :] + HOP * np.arange(n)[:, None]
    return x[idx]


def _f0(frame: np.ndarray) -> float | None:
    frame = frame - frame.mean()
    if not np.any(frame):
        return None
    ac = np.correlate(frame, frame, mode="full")[FRAME - 1 :]
    lo, hi = int(SR / F0_MAX), int(SR / F0_MIN)
    if hi >= len(ac) or ac[0] <= 0:
        return None
    lag = lo + int(np.argmax(ac[lo:hi]))
    if ac[lag] / ac[0] < 0.3:  # weak periodicity: unvoiced
        return None
    return SR / lag


def extract(x: np.ndarray, transcript_words: int | None = None) -> dict:
    """x: float32 in [-1, 1]. Returns a dict of numeric features."""
    frames = _frames(x)
    rms = np.sqrt(np.mean(frames**2, axis=1) + 1e-12)
    db = 20 * np.log10(rms + 1e-9)
    peak = float(np.percentile(db, 95))
    speech = db > max(peak - 25.0, -55.0)
    speech_ratio = float(speech.mean()) if len(speech) else 0.0

    f0s = [f for f in (_f0(fr) for fr in frames[speech]) if f]
    if len(f0s) >= 5:
        semis = 12 * np.log2(np.array(f0s) / 100.0)
        f0_mean = float(np.mean(f0s))
        f0_std_semitones = float(np.std(semis))
    else:
        f0_mean = f0_std_semitones = None

    voiced_s = float(speech.sum() * HOP / SR)
    rate = transcript_words / voiced_s if transcript_words and voiced_s > 0.3 else None
    return {
        "duration_s": round(len(x) / SR, 2),
        "energy_db": round(float(np.mean(db[speech])) if speech.any() else -90.0, 1),
        "pause_ratio": round(1.0 - speech_ratio, 2),
        "f0_mean_hz": round(f0_mean, 1) if f0_mean else None,
        "f0_std_semitones": round(f0_std_semitones, 2) if f0_std_semitones is not None else None,
        "words_per_voiced_s": round(rate, 2) if rate else None,
    }


def cues(f: dict) -> list[str]:
    """Plain-language hints for the model. Thresholds are heuristics for the POC."""
    out = []
    if f["energy_db"] < -35:
        out.append("low energy")
    elif f["energy_db"] > -15:
        out.append("high energy")
    if f["pause_ratio"] > 0.5:
        out.append("long pauses")
    if f["f0_std_semitones"] is not None and f["f0_std_semitones"] < 1.5:
        out.append("flat pitch")
    if f["words_per_voiced_s"] is not None:
        if f["words_per_voiced_s"] < 1.8:
            out.append("slow speech")
        elif f["words_per_voiced_s"] > 3.8:
            out.append("fast speech")
    return out


def speech_bounds(x: np.ndarray, pad_s: float = 0.2) -> tuple[int, int]:
    """Sample range from the first to the last speech frame (plus padding); (0, 0) if no speech."""
    frames = _frames(x)
    db = 20 * np.log10(np.sqrt(np.mean(frames**2, axis=1) + 1e-12) + 1e-9)
    speech = np.flatnonzero(db > max(float(np.percentile(db, 95)) - 25.0, -55.0))
    if speech.size == 0:
        return 0, 0
    pad = int(pad_s * SR)
    return max(0, speech[0] * HOP - pad), min(len(x), speech[-1] * HOP + FRAME + pad)
