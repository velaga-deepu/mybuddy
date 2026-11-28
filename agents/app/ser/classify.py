"""Request validation and the classify() contract (design.md §4.3)."""

from __future__ import annotations

import base64
import binascii
from typing import Protocol

import numpy as np

import prosody

SR = 16000
MIN_SAMPLES = int(0.5 * SR)
MAX_SAMPLES = 15 * SR
MODEL_MAX_SAMPLES = 8 * SR  # inference cost is linear in length; the most recent 8 s of speech is enough
CONFIDENCE_FLOOR = 0.5

# Soft, non-clinical phrasing handed to the voice model.
SOFT_LABELS = {
    "neutral": "sounds calm",
    "happy": "sounds upbeat",
    "angry": "sounds tense or frustrated",
    "sad": "sounds low or tired",
}


class Scorer(Protocol):
    version: str

    def scores(self, x: np.ndarray) -> dict[str, float]: ...


class BadRequest(ValueError):
    pass


def decode(payload: dict) -> tuple[np.ndarray, int | None]:
    if not isinstance(payload, dict):
        raise BadRequest("payload must be an object")
    if payload.get("sample_rate", SR) != SR:
        raise BadRequest("sample_rate must be 16000")
    b64 = payload.get("audio_b64")
    if not isinstance(b64, str) or not b64:
        raise BadRequest("audio_b64 is required")
    try:
        raw = base64.b64decode(b64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise BadRequest("audio_b64 is not valid base64") from exc
    if len(raw) % 2:
        raise BadRequest("audio must be 16-bit PCM")
    x = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    if len(x) > MAX_SAMPLES:
        x = x[-MAX_SAMPLES:]  # keep the most recent 15 s
    words = payload.get("transcript_words")
    words = int(words) if isinstance(words, int) and 0 < words < 1000 else None
    return x, words


def classify(payload: dict, scorer: Scorer) -> dict:
    x, words = decode(payload)
    if len(x) < MIN_SAMPLES:
        return {"emotion": "uncertain", "confidence": 0.0, "label": None, "cues": [], "reason": "too_short",
                "model_version": scorer.version}
    feats = prosody.extract(x, words)
    if feats["pause_ratio"] > 0.95:
        return {"emotion": "uncertain", "confidence": 0.0, "label": None, "cues": [], "reason": "no_speech",
                "model_version": scorer.version}
    start, end = prosody.speech_bounds(x)
    speech = x[start:end][-MODEL_MAX_SAMPLES:]
    scores = scorer.scores(speech if len(speech) >= MIN_SAMPLES else x[-MODEL_MAX_SAMPLES:])
    top, conf = max(scores.items(), key=lambda kv: kv[1])
    uncertain = conf < CONFIDENCE_FLOOR
    return {
        "emotion": "uncertain" if uncertain else top,
        "confidence": round(conf, 3),
        "label": None if uncertain else SOFT_LABELS.get(top),
        "scores": scores,
        "cues": prosody.cues(feats),
        "features": feats,
        "model_version": scorer.version,
    }
