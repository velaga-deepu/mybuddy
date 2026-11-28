"""Per-conversation emotion pipeline: buffer user audio per turn, classify via the SER runtime.

The SER runtime is called with InvokeAgentRuntime (SigV4 with the voice runtime's role).
One SER session ID per conversation keeps the same SER microVM warm (design.md §4.2).
For local development, SER_LOCAL_URL points at a SER server on 127.0.0.1 instead.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import time
import uuid

logger = logging.getLogger(__name__)

SR = 16000
MAX_TURN_BYTES = 15 * SR * 2
UNKNOWN = {"emotion": "unknown"}

class TurnBuffer:
    def __init__(self, max_bytes: int = MAX_TURN_BYTES) -> None:
        self._buf = bytearray()
        self._max = max_bytes

    def append(self, pcm: bytes) -> None:
        self._buf.extend(pcm)
        if len(self._buf) > self._max:
            del self._buf[: len(self._buf) - self._max]

    def take(self) -> bytes:
        data, self._buf = bytes(self._buf), bytearray()
        return data

    def __len__(self) -> int:
        return len(self._buf)


class SerClient:
    """Calls the SER runtime. Blocking boto3/urllib calls run in a worker thread."""

    def __init__(self, runtime_arn: str | None, region: str, local_url: str | None = None) -> None:
        self._arn = runtime_arn
        self._region = region
        self._local_url = local_url
        self._session_id = f"ser-{uuid.uuid4()}"  # >= 33 chars
        self._client = None

    @property
    def enabled(self) -> bool:
        return bool(self._arn or self._local_url)

    async def warmup(self) -> dict:
        return await asyncio.to_thread(self._call, json.dumps({"warmup": True}).encode())

    async def classify(self, pcm: bytes, words: int | None) -> dict:
        body = json.dumps(
            {"audio_b64": base64.b64encode(pcm).decode(), "sample_rate": SR, "transcript_words": words}
        ).encode()
        return await asyncio.to_thread(self._call, body)

    def _call(self, body: bytes) -> dict:
        if self._local_url:
            import urllib.request

            req = urllib.request.Request(self._local_url, data=body, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=90) as resp:  # noqa: S310 - local dev URL only
                return json.loads(resp.read())
        if self._client is None:
            import boto3
            from botocore.config import Config

            # Created per conversation, so credentials are fresh (Runtime V2 snapshot note).
            # No SDK retries: a retried slow call becomes a duplicate SER request queued behind the first.
            self._client = boto3.Session().client(
                "bedrock-agentcore",
                region_name=self._region,
                config=Config(connect_timeout=5, read_timeout=90, retries={"total_max_attempts": 1}),
            )
        for attempt in range(4):
            try:
                resp = self._client.invoke_agent_runtime(
                    agentRuntimeArn=self._arn,
                    runtimeSessionId=self._session_id,
                    contentType="application/json",
                    accept="application/json",
                    payload=body,
                )
                return json.loads(resp["response"].read())
            except self._client.exceptions.RetryableConflictException:
                # Session still being provisioned (documented as transient): short backoff, then retry.
                if attempt == 3:
                    raise
                time.sleep(0.25 * (2**attempt))
        raise RuntimeError("unreachable")


class EmotionTracker:
    """Hooks for SonicSession. Gives get_user_emotion a result for the latest user turn."""

    def __init__(self, client: SerClient, timeout_s: float = 2.0) -> None:
        self._client = client
        self._timeout = timeout_s
        self._buffer = TurnBuffer()
        self._words = 0
        self._pending: asyncio.Task | None = None
        self._last: dict = UNKNOWN
        self._warm_task: asyncio.Task | None = None

    def start_warmup(self) -> None:
        """Provision and warm this conversation's SER microVM in the background (cold start seen ~70 s)."""
        if self._client.enabled:
            self._warm_task = asyncio.create_task(self._warm(), name="ser-warmup")

    async def _warm(self) -> None:
        try:
            r = await self._client.warmup()
            logger.info("SER warm: %s ms", r.get("ms"))
        except Exception as exc:  # noqa: BLE001
            logger.warning("SER warmup failed: %s", type(exc).__name__)

    def on_user_audio(self, pcm: bytes) -> None:
        self._buffer.append(pcm)

    def on_user_text(self, text: str) -> None:
        self._words += len(text.split())

    def on_user_turn_end(self) -> None:
        self._start()

    def _start(self) -> None:
        if not self._client.enabled or len(self._buffer) == 0:
            return
        pcm, words = self._buffer.take(), self._words or None
        self._words = 0
        self._pending = asyncio.create_task(self._run(pcm, words), name="ser-classify")

    async def _run(self, pcm: bytes, words: int | None) -> dict:
        try:
            result = await self._client.classify(pcm, words)
        except Exception as exc:  # noqa: BLE001
            logger.warning("SER call failed: %s", type(exc).__name__)
            return UNKNOWN
        if "error" in result:
            logger.warning("SER rejected request: %s", result["error"])
            return UNKNOWN
        return result

    async def current(self) -> dict:
        """Tool provider for get_user_emotion. Waits for the in-flight turn, up to the timeout."""
        if self._pending is None:
            self._start()
        if self._pending is not None:
            task, self._pending = self._pending, None
            try:
                self._last = await asyncio.wait_for(asyncio.shield(task), self._timeout)
            except asyncio.TimeoutError:
                logger.warning("SER timed out; answering unknown")
                return UNKNOWN
        return _for_model(self._last)


def _for_model(r: dict) -> dict:
    """Only what Sonic needs. Raw scores and features stay out of the prompt."""
    if r.get("emotion") in (None, "unknown"):
        return UNKNOWN
    if r["emotion"] == "uncertain":
        return {"emotion": "uncertain"}
    return {"emotion": r["emotion"], "label": r.get("label"), "confidence": r.get("confidence"), "cues": r.get("cues", [])}


def from_env(region: str) -> EmotionTracker:
    return EmotionTracker(
        SerClient(os.environ.get("SER_RUNTIME_ARN") or None, region, os.environ.get("SER_LOCAL_URL") or None),
        timeout_s=float(os.environ.get("SER_TIMEOUT_S", "2.0")),
    )
