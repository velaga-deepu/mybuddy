import asyncio
import json
from dataclasses import dataclass

import pytest

from sonic_session import SonicSession
from tools import TOOL_SPECS, ToolRouter


@dataclass
class _Payload:
    bytes_: bytes


@dataclass
class _Chunk:
    value: _Payload


class FakeInput:
    def __init__(self, on_close=None):
        self.sent: list[dict] = []
        self.closed = False
        self._on_close = on_close

    async def send(self, event: dict):
        self.sent.append(event)

    async def close(self):
        self.closed = True
        if self._on_close:
            self._on_close()  # like Bedrock: closing input ends the output stream


class FakeOutput:
    def __init__(self):
        self.q: asyncio.Queue = asyncio.Queue()

    def push(self, event: dict):
        self.q.put_nowait(_Chunk(_Payload(json.dumps({"event": event}).encode())))

    def end(self):
        self.q.put_nowait(None)

    async def receive(self):
        return await self.q.get()


class FakeStream:
    def __init__(self):
        self.out = FakeOutput()
        self.input_stream = FakeInput(on_close=self.out.end)

    async def await_output(self):
        return None, self.out


def _names(events):
    return [next(iter(e["event"])) for e in events]


async def _make(emotion=None):
    stream = FakeStream()
    emitted: list[dict] = []
    turns: list[int] = []

    async def emit(m):
        emitted.append(m)

    async def opener():
        return stream

    router = ToolRouter(emotion_provider=emotion) if emotion else ToolRouter()
    s = SonicSession(
        open_stream=opener,
        voice_id="matthew",
        system_prompt="SYS",
        tool_specs=TOOL_SPECS,
        tools=router,
        emit=emit,
        encode=lambda e: e,  # keep plain dicts for assertions
        on_user_turn_end=lambda: turns.append(1),
    )
    await s.start()
    return s, stream, emitted, turns


async def _drain():
    for _ in range(20):
        await asyncio.sleep(0)


async def test_start_sends_events_in_documented_order():
    s, stream, _, _ = await _make()
    assert _names(stream.input_stream.sent) == [
        "sessionStart",
        "promptStart",
        "contentStart",
        "textInput",
        "contentEnd",
        "contentStart",
    ]
    prompt = stream.input_stream.sent[1]["event"]["promptStart"]
    assert prompt["toolConfiguration"]["tools"] == TOOL_SPECS
    assert stream.input_stream.sent[2]["event"]["contentStart"]["role"] == "SYSTEM"
    assert stream.input_stream.sent[3]["event"]["textInput"]["content"] == "SYS"
    assert stream.input_stream.sent[5]["event"]["contentStart"]["type"] == "AUDIO"
    await s.close()


async def test_audio_is_relayed():
    s, stream, _, _ = await _make()
    s.send_audio(b"\x00\x00", "AAA=")
    await _drain()
    assert stream.input_stream.sent[-1]["event"]["audioInput"]["content"] == "AAA="
    await s.close()


async def test_tool_use_always_gets_tool_result():
    async def emotion():
        return {"emotion": "sad", "label": "sounds low or tired", "confidence": 0.7}

    s, stream, emitted, _ = await _make(emotion)
    stream.out.push({"toolUse": {"toolName": "get_user_emotion", "toolUseId": "t1", "content": "{}"}})
    stream.out.push({"contentEnd": {"type": "TOOL"}})
    await _drain()
    names = _names(stream.input_stream.sent)
    i = names.index("toolResult")
    assert names[i - 1] == "contentStart" and names[i + 1] == "contentEnd"
    start = stream.input_stream.sent[i - 1]["event"]["contentStart"]
    assert start["toolResultInputConfiguration"]["toolUseId"] == "t1"
    assert json.loads(stream.input_stream.sent[i]["event"]["toolResult"]["content"])["emotion"] == "sad"
    assert {"type": "emotion", "label": "sounds low or tired", "confidence": 0.7} in emitted
    await s.close()


async def test_failing_tool_still_returns_result():
    async def boom():
        raise RuntimeError("x")

    s, stream, _, _ = await _make(boom)
    stream.out.push({"toolUse": {"toolName": "get_user_emotion", "toolUseId": "t2", "content": "{}"}})
    stream.out.push({"contentEnd": {"type": "TOOL"}})
    await _drain()
    results = [e for e in stream.input_stream.sent if "toolResult" in e["event"]]
    assert results and "error" in json.loads(results[0]["event"]["toolResult"]["content"])
    await s.close()


async def test_transcripts_audio_interrupt_and_turn_end():
    s, stream, emitted, turns = await _make()
    stream.out.push({"contentStart": {"role": "USER", "type": "TEXT"}})
    stream.out.push({"textOutput": {"role": "USER", "content": "i feel tired"}})
    stream.out.push(
        {"contentStart": {"role": "ASSISTANT", "type": "TEXT", "additionalModelFields": '{"generationStage":"FINAL"}'}}
    )
    stream.out.push({"textOutput": {"role": "ASSISTANT", "content": "That sounds hard."}})
    stream.out.push({"audioOutput": {"content": "A" * 20000}})
    stream.out.push({"textOutput": {"role": "ASSISTANT", "content": '{ "interrupted" : true }'}})
    await _drain()
    assert {"type": "transcript", "role": "user", "text": "i feel tired", "final": True} in emitted
    assert {"type": "transcript", "role": "assistant", "text": "That sounds hard.", "final": True} in emitted
    audio = [m for m in emitted if m["type"] == "audio"]
    assert len(audio) == 3 and "".join(m["pcm_b64"] for m in audio) == "A" * 20000
    assert {"type": "interrupted"} in emitted
    assert turns == [1]
    await s.close()


async def test_stream_error_marks_inactive_and_notifies():
    s, stream, emitted, _ = await _make()
    stream.out.q.put_nowait(object())  # modeled exception event: no .value.bytes_
    await _drain()
    assert not s.active
    assert {"type": "error", "reason": "model_stream_error"} in emitted
    await s.close()


async def test_close_sends_end_events():
    s, stream, _, _ = await _make()
    await s.close()
    assert _names(stream.input_stream.sent)[-3:] == ["contentEnd", "promptEnd", "sessionEnd"]
    assert stream.input_stream.closed
