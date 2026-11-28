import base64

import numpy as np
import pytest

import prosody
from classify import BadRequest, classify

SR = 16000


class FakeScorer:
    version = "fake@0"

    def __init__(self, scores):
        self._scores = scores

    def scores(self, x):
        return self._scores


def _tone(seconds=2.0, f0=150.0, amp=0.3, gap_every=None):
    t = np.arange(int(seconds * SR)) / SR
    x = amp * np.sin(2 * np.pi * f0 * t)
    if gap_every:
        x[(t % gap_every) > gap_every / 2] = 0
    return x.astype(np.float32)


def _payload(x, **extra):
    pcm = (np.clip(x, -1, 1) * 32767).astype("<i2").tobytes()
    return {"audio_b64": base64.b64encode(pcm).decode(), "sample_rate": SR, **extra}


def test_confident_result_has_soft_label_and_cues():
    out = classify(_payload(_tone(), transcript_words=4), FakeScorer({"sad": 0.8, "neutral": 0.2}))
    assert out["emotion"] == "sad" and out["label"] == "sounds low or tired"
    assert out["confidence"] == 0.8 and isinstance(out["cues"], list)


def test_low_confidence_is_uncertain():
    out = classify(_payload(_tone()), FakeScorer({"sad": 0.4, "neutral": 0.35, "happy": 0.25}))
    assert out["emotion"] == "uncertain" and out["label"] is None


def test_too_short_and_silence_are_uncertain():
    assert classify(_payload(_tone(0.2)), FakeScorer({"sad": 1.0}))["reason"] == "too_short"
    assert classify(_payload(np.zeros(SR * 2, np.float32)), FakeScorer({"sad": 1.0}))["reason"] == "no_speech"


@pytest.mark.parametrize(
    "payload",
    [{}, {"audio_b64": "!!"}, {"audio_b64": "AAA=", "sample_rate": 8000}, {"audio_b64": base64.b64encode(b"\x00").decode()}, []],
)
def test_bad_requests(payload):
    with pytest.raises(BadRequest):
        classify(payload, FakeScorer({"sad": 1.0}))


def test_prosody_pitch_and_pauses():
    steady = prosody.extract(_tone(f0=150.0))
    assert steady["f0_mean_hz"] == pytest.approx(150, rel=0.05)
    assert steady["pause_ratio"] < 0.1
    gappy = prosody.extract(_tone(gap_every=0.5))
    assert gappy["pause_ratio"] > 0.35
    assert "flat pitch" in prosody.cues(steady)


def test_long_audio_is_truncated_not_rejected():
    out = classify(_payload(_tone(20.0)), FakeScorer({"neutral": 0.9}))
    assert out["features"]["duration_s"] == 15.0



def test_model_sees_trimmed_speech_only():
    seen = {}

    class Spy(FakeScorer):
        def scores(self, x):
            seen["n"] = len(x)
            return {"neutral": 0.9}

    x = np.concatenate([np.zeros(SR * 4, np.float32), _tone(3.0), np.zeros(SR * 6, np.float32)])
    classify(_payload(x), Spy({}))
    assert 3.0 * SR <= seen["n"] <= 3.6 * SR

    long_speech = _tone(12.0)
    classify(_payload(long_speech), Spy({}))
    assert seen["n"] == 8 * SR
