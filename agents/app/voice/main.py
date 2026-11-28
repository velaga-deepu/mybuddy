"""mybuddy voice agent: AgentCore Runtime WebSocket entrypoint (/ws on port 8080).

Run locally:  uv run python main.py   (binds 127.0.0.1:8080 outside Docker)
"""

from __future__ import annotations

import asyncio
import json
import logging
import os

from bedrock_agentcore.runtime import BedrockAgentCoreApp
from starlette.websockets import WebSocketDisconnect

import emotion
from client_protocol import AudioMsg, ProtocolError, StartMsg, StopMsg, parse_client_message
from prompts import SYSTEM_PROMPT
from sonic_session import SonicSession, open_bedrock_stream
from tools import TOOL_SPECS, ToolRouter

logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO").upper(), format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("mybuddy.voice")

REGION = os.environ.get("MYBUDDY_REGION") or os.environ.get("AWS_REGION", "us-east-1")
SONIC_MODEL_ID = os.environ.get("SONIC_MODEL_ID", "amazon.nova-2-5-sonic")
START_TIMEOUT_S = float(os.environ.get("SONIC_START_TIMEOUT_S", "15"))
BROWSER_AUTH_SUBPROTOCOL = "base64UrlBearerAuthorization"

app = BedrockAgentCoreApp()


@app.websocket
async def websocket_handler(websocket, context):
    # Browsers send the Cognito token as a WebSocket subprotocol plus the sentinel
    # "base64UrlBearerAuthorization" (AgentCore browser OAuth form). If the sentinel reaches us,
    # echo it (never the token) so the browser completes the handshake. AgentCore has already
    # validated the token before the connection reaches the container.
    offered = websocket.scope.get("subprotocols") or []
    await websocket.accept(subprotocol=BROWSER_AUTH_SUBPROTOCOL if BROWSER_AUTH_SUBPROTOCOL in offered else None)
    send_lock = asyncio.Lock()
    session: SonicSession | None = None

    async def emit(msg: dict) -> None:
        async with send_lock:
            await websocket.send_text(json.dumps(msg, separators=(",", ":")))

    logger.info("connection opened", extra={"session": getattr(context, "session_id", None)})
    close_reason = "server"
    try:
        while True:
            frame = await websocket.receive()
            if frame.get("type") == "websocket.disconnect":
                close_reason = f"client_disconnect code={frame.get('code')}"
                break
            raw = frame.get("text")
            if raw is None:
                await emit({"type": "error", "reason": "binary frames not supported"})
                continue
            try:
                msg = parse_client_message(raw)
            except ProtocolError as exc:
                await emit({"type": "error", "reason": str(exc)})
                continue

            if isinstance(msg, StartMsg):
                if session is not None:
                    await emit({"type": "error", "reason": "conversation already started"})
                    continue
                tracker = emotion.from_env(REGION)
                session = SonicSession(
                    open_stream=lambda: open_bedrock_stream(SONIC_MODEL_ID, REGION),
                    voice_id=msg.voice,
                    system_prompt=SYSTEM_PROMPT,
                    tool_specs=TOOL_SPECS,
                    tools=ToolRouter(emotion_provider=tracker.current),
                    emit=emit,
                    on_user_audio=tracker.on_user_audio,
                    on_user_text=tracker.on_user_text,
                    on_user_turn_end=tracker.on_user_turn_end,
                )
                try:
                    await asyncio.wait_for(session.start(), timeout=START_TIMEOUT_S)
                except Exception as exc:  # noqa: BLE001 - includes TimeoutError
                    logger.error("failed to start Sonic session: %s: %s", type(exc).__name__, exc)
                    await session.close()
                    await emit({"type": "error", "reason": "could not start conversation"})
                    session = None
                    continue
                tracker.start_warmup()
                await emit({"type": "ready"})

            elif isinstance(msg, AudioMsg):
                if session is None or not session.active:
                    continue
                session.send_audio(msg.pcm, msg.pcm_b64)

            elif isinstance(msg, StopMsg):
                close_reason = "client_stop"
                break
    except WebSocketDisconnect as exc:
        close_reason = f"client_disconnect code={exc.code}"
    finally:
        if session is not None:
            await session.close()
        try:
            await websocket.close()
        except Exception:  # noqa: BLE001
            pass
        logger.info("connection closed reason=%s stats=%s", close_reason, session.stats if session else None)


if __name__ == "__main__":
    app.run()
