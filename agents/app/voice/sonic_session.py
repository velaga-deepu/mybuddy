"""One Nova Sonic bidirectional stream per conversation (design.md §4.2).

The agent owns the Sonic protocol end to end. It sends the system prompt and tools,
relays user audio, answers tool calls, and turns Sonic output events into
app-level messages for the browser.
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from typing import Any, Awaitable, Callable, Protocol

import sonic_events as ev
from client_protocol import chunk_b64
from tools import ToolRouter

logger = logging.getLogger(__name__)

Emit = Callable[[dict], Awaitable[None]]


class BidiStream(Protocol):
    """Subset of smithy DuplexEventStream used here (lets tests inject a fake)."""

    input_stream: Any

    async def await_output(self) -> tuple[Any, Any]: ...


StreamOpener = Callable[[], Awaitable[BidiStream]]


async def open_bedrock_stream(model_id: str, region: str) -> BidiStream:
    # Imported lazily so unit tests don't need the AWS SDK on the path.
    from aws_sdk_bedrock_runtime.client import (
        BedrockRuntimeClient,
        InvokeModelWithBidirectionalStreamOperationInput,
    )
    from aws_sdk_bedrock_runtime.config import Config

    import boto3

    from credentials import Boto3CredentialsResolver

    session = boto3.Session()
    if session.get_credentials() is None:
        # Fail fast: without this the SDK can wait indefinitely on the stream handshake.
        raise RuntimeError("no AWS credentials available")

    config = Config(
        endpoint_uri=f"https://bedrock-runtime.{region}.amazonaws.com",
        region=region,
        aws_credentials_identity_resolver=Boto3CredentialsResolver(session),
    )
    client = BedrockRuntimeClient(config=config)
    return await client.invoke_model_with_bidirectional_stream(
        InvokeModelWithBidirectionalStreamOperationInput(model_id=model_id)
    )


def _encode(event: dict) -> Any:
    from aws_sdk_bedrock_runtime.models import (
        BidirectionalInputPayloadPart,
        InvokeModelWithBidirectionalStreamInputChunk,
    )

    return InvokeModelWithBidirectionalStreamInputChunk(
        value=BidirectionalInputPayloadPart(bytes_=json.dumps(event).encode("utf-8"))
    )


class SonicSession:
    AUDIO_QUEUE_MAX = 100  # ~6 s of 64 ms chunks; drop on overflow rather than add latency

    def __init__(
        self,
        *,
        open_stream: StreamOpener,
        voice_id: str,
        system_prompt: str,
        tool_specs: list[dict],
        tools: ToolRouter,
        emit: Emit,
        encode: Callable[[dict], Any] = _encode,
        on_user_audio: Callable[[bytes], None] | None = None,
        on_user_turn_end: Callable[[], None] | None = None,
        on_user_text: Callable[[str], None] | None = None,
    ) -> None:
        self._open_stream = open_stream
        self._voice_id = voice_id
        self._system_prompt = system_prompt
        self._tool_specs = tool_specs
        self._tools = tools
        self._emit = emit
        self._encode = encode
        self._on_user_audio = on_user_audio
        self._on_user_turn_end = on_user_turn_end
        self._on_user_text = on_user_text

        self._prompt_name = str(uuid.uuid4())
        self._audio_content_name = str(uuid.uuid4())
        self._stream: BidiStream | None = None
        self._send_lock = asyncio.Lock()
        self._audio_q: asyncio.Queue[str] = asyncio.Queue(maxsize=self.AUDIO_QUEUE_MAX)
        self._tasks: set[asyncio.Task] = set()
        self.active = False

        # Output-side state
        self._role: str | None = None
        self._stage: str | None = None
        self._last_text_role: str | None = None
        self._pending_tool: dict | None = None
        # Counters only (no content), logged when the connection closes, for diagnosis.
        self.stats = {"audio_in": 0, "audio_out": 0, "text_out": 0, "tool_use": 0}

    # ------------------------------------------------------------------ lifecycle
    async def start(self) -> None:
        self._stream = await self._open_stream()
        self.active = True
        await self._send(ev.session_start())
        await self._send(ev.prompt_start(self._prompt_name, self._voice_id, self._tool_specs))
        sys_name = str(uuid.uuid4())
        await self._send(ev.content_start_text(self._prompt_name, sys_name, role="SYSTEM"))
        await self._send(ev.text_input(self._prompt_name, sys_name, self._system_prompt))
        await self._send(ev.content_end(self._prompt_name, sys_name))
        await self._send(ev.content_start_audio(self._prompt_name, self._audio_content_name))
        self._spawn(self._receive_loop(), "sonic-rx")
        self._spawn(self._audio_send_loop(), "sonic-tx")

    async def close(self) -> None:
        if not self.active:
            await self._cancel_tasks()
            return
        self.active = False
        try:
            await self._send(ev.content_end(self._prompt_name, self._audio_content_name), force=True)
            await self._send(ev.prompt_end(self._prompt_name), force=True)
            await self._send(ev.session_end(), force=True)
        except Exception:  # noqa: BLE001
            logger.debug("error sending close events", exc_info=True)
        try:
            if self._stream is not None:
                await self._stream.input_stream.close()
        except Exception:  # noqa: BLE001
            logger.debug("error closing input stream", exc_info=True)
        # Let the receive loop drain to end-of-stream before cancelling. Cancelling a
        # pending CRT read makes the CRT log an InvalidStateError on teardown.
        rx = [t for t in self._tasks if t.get_name() == "sonic-rx" and not t.done()]
        if rx:
            await asyncio.wait(rx, timeout=3)
        await self._cancel_tasks()

    # ------------------------------------------------------------------ input
    def send_audio(self, pcm: bytes, pcm_b64: str) -> None:
        if not self.active:
            return
        self.stats["audio_in"] += 1
        if self._on_user_audio is not None:
            self._on_user_audio(pcm)
        try:
            self._audio_q.put_nowait(pcm_b64)
        except asyncio.QueueFull:
            logger.warning("audio queue full; dropping chunk")

    async def _audio_send_loop(self) -> None:
        while self.active:
            chunk = await self._audio_q.get()
            await self._send(ev.audio_input(self._prompt_name, self._audio_content_name, chunk))

    async def _send(self, event: dict, *, force: bool = False) -> None:
        if self._stream is None or (not self.active and not force):
            return
        async with self._send_lock:
            await self._stream.input_stream.send(self._encode(event))

    # ------------------------------------------------------------------ output
    async def _receive_loop(self) -> None:
        assert self._stream is not None
        try:
            _, output = await self._stream.await_output()
            while True:  # runs until end-of-stream; close() waits for that before cancelling
                result = await output.receive()
                if result is None:
                    if self.active:
                        # Sonic ended the stream on its own (not via close()): tell the client.
                        logger.warning("sonic output stream ended unexpectedly")
                        await self._safe_emit({"type": "error", "reason": "model_stream_ended"})
                    else:
                        logger.info("sonic output stream ended")
                    break
                payload = getattr(getattr(result, "value", None), "bytes_", None)
                if payload is None:
                    # Modeled stream exceptions (ValidationException, ThrottlingException, ...)
                    logger.error("sonic stream error event: %s", type(result).__name__)
                    await self._emit({"type": "error", "reason": "model_stream_error"})
                    break
                await self._handle_event(json.loads(payload.decode("utf-8")))
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.error("sonic receive failed: %s", type(exc).__name__)
            await self._safe_emit({"type": "error", "reason": "model_stream_error"})
        finally:
            self.active = False

    async def _handle_event(self, data: dict) -> None:
        event = data.get("event") or {}
        if not event:
            return
        name, body = next(iter(event.items()))

        if name == "contentStart":
            role = body.get("role")
            # First non-USER content after USER speech closes the user's turn (ASSISTANT or TOOL).
            if role != "USER" and self._role == "USER" and self._on_user_turn_end:
                self._on_user_turn_end()
            self._role = role
            self._stage = None
            extra = body.get("additionalModelFields")
            if extra:
                try:
                    self._stage = json.loads(extra).get("generationStage")
                except (ValueError, AttributeError):
                    self._stage = None

        elif name == "textOutput":
            text = body.get("content", "")
            self.stats["text_out"] += 1
            role = body.get("role") or self._role
            # Barge-in marker, e.g. '{ "interrupted" : true }' (format to confirm in live testing).
            if role == "ASSISTANT" and text.lstrip().startswith("{") and '"interrupted"' in text:
                await self._emit({"type": "interrupted"})
                return
            if role == "USER" and self._on_user_text:
                self._on_user_text(text)
            if role in ("USER", "ASSISTANT"):
                final = role == "USER" or self._stage == "FINAL"
                await self._emit(
                    {"type": "transcript", "role": role.lower(), "text": text, "final": final}
                )

        elif name == "audioOutput":
            self.stats["audio_out"] += 1
            for piece in chunk_b64(body.get("content", "")):
                await self._emit({"type": "audio", "pcm_b64": piece})

        elif name == "toolUse":
            self.stats["tool_use"] += 1
            self._pending_tool = {
                "name": body.get("toolName", ""),
                "id": body.get("toolUseId", ""),
                "content": body.get("content"),
            }

        elif name == "contentEnd":
            if body.get("type") == "TOOL" and self._pending_tool:
                tool, self._pending_tool = self._pending_tool, None
                self._spawn(self._answer_tool(tool), "sonic-tool")
            if body.get("stopReason") == "INTERRUPTED":
                await self._emit({"type": "interrupted"})

    async def _answer_tool(self, tool: dict) -> None:
        result = await self._tools.run(tool["name"], tool["content"])
        logger.info("tool answered", extra={"tool": tool["name"]})
        if tool["name"].lower() == "get_user_emotion" and result.get("emotion") not in (None, "unknown", "uncertain"):
            await self._safe_emit(
                {"type": "emotion", "label": result.get("label", result["emotion"]), "confidence": result.get("confidence")}
            )
        content_name = str(uuid.uuid4())
        try:
            # Hold the lock across the three events so they reach Sonic contiguously.
            async with self._send_lock:
                for e in (
                    ev.content_start_tool(self._prompt_name, content_name, tool["id"]),
                    ev.tool_result(self._prompt_name, content_name, json.dumps(result)),
                    ev.content_end(self._prompt_name, content_name),
                ):
                    if self._stream is not None:
                        await self._stream.input_stream.send(self._encode(e))
        except Exception:  # noqa: BLE001
            logger.exception("failed to send toolResult")

    # ------------------------------------------------------------------ helpers
    async def _safe_emit(self, msg: dict) -> None:
        try:
            await self._emit(msg)
        except Exception:  # noqa: BLE001
            logger.debug("emit failed", exc_info=True)

    def _spawn(self, coro: Awaitable[None], name: str) -> None:
        task = asyncio.create_task(coro, name=name)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _cancel_tasks(self) -> None:
        current = asyncio.current_task()
        tasks = [t for t in self._tasks if t is not current and not t.done()]
        for t in tasks:
            t.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
