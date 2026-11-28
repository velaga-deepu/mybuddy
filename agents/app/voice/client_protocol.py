"""App-level protocol between the browser and the voice agent (design.md §5).

The browser never sends raw Nova Sonic events (design decision D1), so it cannot
change the system prompt, tools, or model parameters.
"""

from __future__ import annotations

import base64
import binascii
import json
from dataclasses import dataclass
from typing import Any

# Stricter of the two documented WebSocket frame limits (32 KB guide / 64 KB quotas).
MAX_FRAME_BYTES = 32 * 1024
# Inbound audio chunk ceiling: 1 s of 16 kHz PCM16 mono = 32,000 bytes raw.
MAX_AUDIO_CHUNK_BYTES = 16000 * 2

# English voices from the Nova 2 Sonic voice table:
# https://docs.aws.amazon.com/nova/latest/nova2-userguide/sonic-language-support.html
ALLOWED_VOICES = frozenset({"matthew", "tiffany", "amy", "olivia", "kiara", "arjun"})
DEFAULT_VOICE = "matthew"


class ProtocolError(ValueError):
    """Raised for malformed or disallowed client messages."""


@dataclass(frozen=True)
class StartMsg:
    voice: str


@dataclass(frozen=True)
class AudioMsg:
    pcm: bytes  # raw PCM16 LE mono @ 16 kHz
    pcm_b64: str


@dataclass(frozen=True)
class StopMsg:
    pass


ClientMsg = StartMsg | AudioMsg | StopMsg


def parse_client_message(raw: str) -> ClientMsg:
    if len(raw.encode("utf-8")) > MAX_FRAME_BYTES:
        raise ProtocolError("frame too large")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ProtocolError("invalid json") from exc
    if not isinstance(data, dict):
        raise ProtocolError("message must be an object")

    msg_type = data.get("type")
    if msg_type == "start":
        voice = data.get("voice", DEFAULT_VOICE)
        if voice not in ALLOWED_VOICES:
            raise ProtocolError("unsupported voice")
        return StartMsg(voice=voice)

    if msg_type == "audio":
        pcm_b64 = data.get("pcm_b64")
        if not isinstance(pcm_b64, str) or not pcm_b64:
            raise ProtocolError("audio requires pcm_b64")
        try:
            pcm = base64.b64decode(pcm_b64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ProtocolError("pcm_b64 is not valid base64") from exc
        if len(pcm) > MAX_AUDIO_CHUNK_BYTES:
            raise ProtocolError("audio chunk too large")
        if len(pcm) % 2:
            raise ProtocolError("audio must be 16-bit PCM")
        return AudioMsg(pcm=pcm, pcm_b64=pcm_b64)

    if msg_type == "stop":
        return StopMsg()

    raise ProtocolError("unknown message type")


def server_message(msg_type: str, **payload: Any) -> str:
    return json.dumps({"type": msg_type, **payload}, separators=(",", ":"))


def chunk_b64(b64: str, max_chars: int = 8000) -> list[str]:
    """Split base64 audio on 4-char boundaries so every piece decodes on its own.

    8000 chars keeps each outbound frame well under 10 KB, as in the AWS sample.
    """
    step = max(4, (max_chars // 4) * 4)
    return [b64[i : i + step] for i in range(0, len(b64), step)] or [""]
