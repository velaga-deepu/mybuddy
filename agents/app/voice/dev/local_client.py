"""Terminal mic client for local testing of the voice agent (M1).

Usage (agent running locally on 127.0.0.1:8080):
    uv run python dev/local_client.py [--url ws://127.0.0.1:8080/ws] [--voice matthew]

Use headphones to avoid the agent hearing itself. Press Ctrl+C to stop.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import queue

import sounddevice as sd
import websockets

IN_RATE, OUT_RATE, BLOCK = 16000, 24000, 1024  # 64 ms input chunks


async def main(url: str, voice: str) -> None:
    loop = asyncio.get_running_loop()
    mic_q: asyncio.Queue[bytes] = asyncio.Queue(maxsize=200)
    play_q: queue.Queue[bytes] = queue.Queue()
    play_buf = bytearray()

    def on_mic(indata, frames, t, status):  # PortAudio thread
        loop.call_soon_threadsafe(lambda: mic_q.full() or mic_q.put_nowait(bytes(indata)))

    def on_play(outdata, frames, t, status):  # PortAudio thread
        need = len(outdata)
        while len(play_buf) < need:
            try:
                play_buf.extend(play_q.get_nowait())
            except queue.Empty:
                break
        n = min(need, len(play_buf))
        outdata[:n] = play_buf[:n]
        outdata[n:] = b"\x00" * (need - n)
        del play_buf[:n]

    def flush_playback():
        play_buf.clear()
        while not play_q.empty():
            play_q.get_nowait()

    async with websockets.connect(url, max_size=2**20) as ws:
        await ws.send(json.dumps({"type": "start", "voice": voice}))

        async def sender():
            while True:
                pcm = await mic_q.get()
                await ws.send(json.dumps({"type": "audio", "pcm_b64": base64.b64encode(pcm).decode()}))

        async def receiver():
            async for raw in ws:
                msg = json.loads(raw)
                t = msg.get("type")
                if t == "audio":
                    play_q.put(base64.b64decode(msg["pcm_b64"]))
                elif t == "transcript" and msg.get("final"):
                    print(f"{msg['role']:>9}: {msg['text']}")
                elif t == "interrupted":
                    flush_playback()
                elif t in ("ready", "emotion", "safety_alert", "error"):
                    print(f"[{t}] {json.dumps({k: v for k, v in msg.items() if k != 'type'})}")

        with sd.RawInputStream(samplerate=IN_RATE, channels=1, dtype="int16", blocksize=BLOCK, callback=on_mic), \
             sd.RawOutputStream(samplerate=OUT_RATE, channels=1, dtype="int16", callback=on_play):
            print("Listening... speak now (Ctrl+C to stop)")
            tasks = [asyncio.create_task(sender()), asyncio.create_task(receiver())]
            try:
                await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            finally:
                for task in tasks:
                    task.cancel()
                try:
                    await ws.send(json.dumps({"type": "stop"}))
                except Exception:  # noqa: BLE001
                    pass


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--url", default="ws://127.0.0.1:8080/ws")
    p.add_argument("--voice", default="matthew")
    a = p.parse_args()
    try:
        asyncio.run(main(a.url, a.voice))
    except KeyboardInterrupt:
        pass
