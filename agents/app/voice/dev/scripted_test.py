"""End-to-end check without a microphone: streams a pre-recorded 16 kHz PCM16 file.

    say -o /tmp/u.aiff "I have exams next week and I feel so tired"
    afconvert -f WAVE -d LEI16@16000 -c 1 /tmp/u.aiff /tmp/u.wav
    uv run python dev/scripted_test.py /tmp/u.wav --out /tmp/reply.wav
    uv run python dev/scripted_test.py /tmp/u.wav --runtime-arn <arn>   # deployed runtime
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import time
import wave

import websockets

CHUNK = 1024 * 2  # 1024 samples, 64 ms


async def main(path: str, url: str, out: str, wait_s: float, runtime_arn: str | None = None) -> int:
    with wave.open(path, "rb") as w:
        assert w.getframerate() == 16000 and w.getnchannels() == 1 and w.getsampwidth() == 2, "need 16k mono PCM16"
        pcm = w.readframes(w.getnframes())

    reply = bytearray()
    seen: dict[str, int] = {}
    t0 = time.monotonic()
    first_audio_at = None

    headers = None
    if runtime_arn:
        from bedrock_agentcore.runtime import AgentCoreRuntimeClient

        url, headers = AgentCoreRuntimeClient(region="us-east-1").generate_ws_connection(runtime_arn=runtime_arn)
    async with websockets.connect(url, max_size=2**20, additional_headers=headers) as ws:
        await ws.send(json.dumps({"type": "start"}))

        async def send_audio():
            silence = b"\x00" * CHUNK
            for i in range(0, len(pcm), CHUNK):
                await ws.send(json.dumps({"type": "audio", "pcm_b64": base64.b64encode(pcm[i : i + CHUNK]).decode()}))
                await asyncio.sleep(0.064)
            end = time.monotonic() + wait_s
            while time.monotonic() < end:  # keep streaming silence like an open mic
                await ws.send(json.dumps({"type": "audio", "pcm_b64": base64.b64encode(silence).decode()}))
                await asyncio.sleep(0.064)

        async def receive():
            nonlocal first_audio_at
            async for raw in ws:
                m = json.loads(raw)
                t = m["type"]
                seen[t] = seen.get(t, 0) + 1
                if t == "audio":
                    if first_audio_at is None:
                        first_audio_at = time.monotonic() - t0
                    reply.extend(base64.b64decode(m["pcm_b64"]))
                elif t == "transcript" and m.get("final"):
                    print(f"{m['role']:>9}: {m['text']}")
                elif t != "audio" and t != "transcript":
                    print(f"[{t}] {json.dumps({k: v for k, v in m.items() if k != 'type'})}")

        rx = asyncio.create_task(receive())
        await send_audio()
        await ws.send(json.dumps({"type": "stop"}))
        try:
            await asyncio.wait_for(rx, 5)
        except (asyncio.TimeoutError, websockets.ConnectionClosed):
            rx.cancel()

    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(24000)
        w.writeframes(bytes(reply))
    print(f"\nmessages: {seen}")
    print(f"reply audio: {len(reply) / 48000:.1f}s -> {out}; first audio at {first_audio_at and round(first_audio_at, 2)}s")
    return 0 if reply else 1


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("wav")
    p.add_argument("--url", default="ws://127.0.0.1:8080/ws")
    p.add_argument("--out", default="/tmp/mybuddy-reply.wav")
    p.add_argument("--wait", type=float, default=12.0)
    p.add_argument("--runtime-arn", help="test the deployed runtime (SigV4-signed WebSocket, us-east-1)")
    a = p.parse_args()
    raise SystemExit(asyncio.run(main(a.wav, a.url, a.out, a.wait, a.runtime_arn)))
