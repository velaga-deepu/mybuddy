"""Tools exposed to Nova Sonic (design.md §4.2).

M1: get_user_emotion returns "unknown" (SER arrives in M2); get_helplines returns
no entries until a verified helpline config exists (M3, open item O1).
"""

from __future__ import annotations

import json
import logging
from typing import Awaitable, Callable

logger = logging.getLogger(__name__)

EmotionProvider = Callable[[], Awaitable[dict]]

TOOL_SPECS: list[dict] = [
    {
        "toolSpec": {
            "name": "get_user_emotion",
            "description": (
                "Returns the emotion estimated from the acoustic features of the user's most recent spoken "
                "turn (tone, energy, pitch, pauses). Call this at the start of every response."
            ),
            "inputSchema": {"json": json.dumps({"type": "object", "properties": {}, "required": []})},
        }
    },
    {
        "toolSpec": {
            "name": "get_helplines",
            "description": (
                "Returns verified human support helplines. Call when the user mentions distress, feeling "
                "unsafe, or asks for someone to talk to."
            ),
            "inputSchema": {
                "json": json.dumps(
                    {
                        "type": "object",
                        "properties": {"urgency": {"type": "string", "enum": ["general", "urgent"]}},
                        "required": ["urgency"],
                    }
                )
            },
        }
    },
]


async def _unknown_emotion() -> dict:
    return {"emotion": "unknown"}


class ToolRouter:
    def __init__(self, emotion_provider: EmotionProvider | None = None, helplines: list[dict] | None = None):
        self._emotion_provider = emotion_provider or _unknown_emotion
        self._helplines = helplines or []

    async def run(self, tool_name: str, raw_input: str | None) -> dict:
        """Execute a tool. Never raises: Sonic must always receive a toolResult."""
        try:
            args = json.loads(raw_input) if raw_input else {}
            if not isinstance(args, dict):
                args = {}
            name = (tool_name or "").lower()
            if name == "get_user_emotion":
                return await self._emotion_provider()
            if name == "get_helplines":
                urgency = args.get("urgency") if args.get("urgency") in ("general", "urgent") else "general"
                if not self._helplines:
                    return {
                        "urgency": urgency,
                        "helplines": [],
                        "note": "No verified helplines configured. Encourage the student to contact a trusted "
                        "person, their campus counselling service, or local emergency services if in danger.",
                    }
                return {"urgency": urgency, "helplines": self._helplines}
            return {"error": f"unknown tool {tool_name}"}
        except Exception:  # noqa: BLE001 - must always return a result to Sonic
            logger.exception("tool failed", extra={"tool": tool_name})
            return {"error": "tool failed"}
