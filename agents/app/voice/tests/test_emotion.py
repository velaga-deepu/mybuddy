import asyncio

from emotion import EmotionTracker, TurnBuffer


class FakeClient:
    def __init__(self, result=None, delay=0.0, fail=False):
        self.calls = []
        self._result = result or {"emotion": "sad", "label": "sounds low or tired", "confidence": 0.8,
                                  "cues": ["low energy"], "scores": {"sad": 0.8}, "features": {}}
        self._delay = delay
        self._fail = fail
        self.enabled = True

    async def classify(self, pcm, words):
        self.calls.append((len(pcm), words))
        await asyncio.sleep(self._delay)
        if self._fail:
            raise RuntimeError("boom")
        return self._result


def test_turn_buffer_keeps_most_recent_bytes():
    b = TurnBuffer(max_bytes=4)
    b.append(b"abc")
    b.append(b"def")
    assert b.take() == b"cdef" and len(b) == 0


async def test_turn_end_classifies_and_tool_gets_trimmed_result():
    c = FakeClient()
    t = EmotionTracker(c)
    t.on_user_audio(b"\x00" * 3200)
    t.on_user_text("i feel tired")
    t.on_user_turn_end()
    out = await t.current()
    assert c.calls == [(3200, 3)]
    assert out == {"emotion": "sad", "label": "sounds low or tired", "confidence": 0.8, "cues": ["low energy"]}


async def test_tool_before_turn_end_starts_classification():
    c = FakeClient()
    t = EmotionTracker(c)
    t.on_user_audio(b"\x00" * 3200)
    assert (await t.current())["emotion"] == "sad"
    assert len(c.calls) == 1


async def test_timeout_and_failure_return_unknown():
    slow = EmotionTracker(FakeClient(delay=0.5), timeout_s=0.05)
    slow.on_user_audio(b"\x00" * 3200)
    assert await slow.current() == {"emotion": "unknown"}
    bad = EmotionTracker(FakeClient(fail=True))
    bad.on_user_audio(b"\x00" * 3200)
    assert await bad.current() == {"emotion": "unknown"}


async def test_uncertain_hides_details_and_no_audio_is_unknown():
    t = EmotionTracker(FakeClient(result={"emotion": "uncertain", "confidence": 0.3}))
    assert await t.current() == {"emotion": "unknown"}
    t.on_user_audio(b"\x00" * 3200)
    assert await t.current() == {"emotion": "uncertain"}


async def test_warmup_runs_in_background_and_never_raises():
    class C(FakeClient):
        async def warmup(self):
            self.calls.append("warm")
            raise RuntimeError("cold")

    c = C()
    t = EmotionTracker(c)
    t.start_warmup()
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert c.calls == ["warm"]
