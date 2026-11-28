"""Builders for Amazon Nova Sonic bidirectional-stream events.

Event shapes follow the Nova 2 Sonic docs and the AWS AgentCore Sonic WebSocket sample:
https://docs.aws.amazon.com/nova/latest/nova2-userguide/sonic-getting-started.html
https://docs.aws.amazon.com/nova/latest/nova2-userguide/sonic-tool-configuration.html
"""

from __future__ import annotations

from typing import Any

INPUT_SAMPLE_RATE = 16000
OUTPUT_SAMPLE_RATE = 24000

AUDIO_INPUT_CONFIG = {
    "mediaType": "audio/lpcm",
    "sampleRateHertz": INPUT_SAMPLE_RATE,
    "sampleSizeBits": 16,
    "channelCount": 1,
    "audioType": "SPEECH",
    "encoding": "base64",
}


def audio_output_config(voice_id: str) -> dict[str, Any]:
    return {
        "mediaType": "audio/lpcm",
        "sampleRateHertz": OUTPUT_SAMPLE_RATE,
        "sampleSizeBits": 16,
        "channelCount": 1,
        "voiceId": voice_id,
        "encoding": "base64",
        "audioType": "SPEECH",
    }


def session_start(max_tokens: int = 1024, top_p: float = 0.9, temperature: float = 0.7) -> dict:
    return {
        "event": {
            "sessionStart": {
                "inferenceConfiguration": {
                    "maxTokens": max_tokens,
                    "topP": top_p,
                    "temperature": temperature,
                }
            }
        }
    }


def prompt_start(prompt_name: str, voice_id: str, tools: list[dict]) -> dict:
    body: dict[str, Any] = {
        "promptName": prompt_name,
        "textOutputConfiguration": {"mediaType": "text/plain"},
        "audioOutputConfiguration": audio_output_config(voice_id),
    }
    if tools:
        body["toolUseOutputConfiguration"] = {"mediaType": "application/json"}
        body["toolConfiguration"] = {"tools": tools, "toolChoice": {"auto": {}}}
    return {"event": {"promptStart": body}}


def content_start_text(prompt_name: str, content_name: str, role: str, interactive: bool = False) -> dict:
    return {
        "event": {
            "contentStart": {
                "promptName": prompt_name,
                "contentName": content_name,
                "type": "TEXT",
                "interactive": interactive,
                "role": role,
                "textInputConfiguration": {"mediaType": "text/plain"},
            }
        }
    }


def text_input(prompt_name: str, content_name: str, content: str) -> dict:
    return {"event": {"textInput": {"promptName": prompt_name, "contentName": content_name, "content": content}}}


def content_start_audio(prompt_name: str, content_name: str) -> dict:
    return {
        "event": {
            "contentStart": {
                "promptName": prompt_name,
                "contentName": content_name,
                "type": "AUDIO",
                "interactive": True,
                "role": "USER",
                "audioInputConfiguration": AUDIO_INPUT_CONFIG,
            }
        }
    }


def audio_input(prompt_name: str, content_name: str, pcm_b64: str) -> dict:
    return {"event": {"audioInput": {"promptName": prompt_name, "contentName": content_name, "content": pcm_b64}}}


def content_start_tool(prompt_name: str, content_name: str, tool_use_id: str) -> dict:
    return {
        "event": {
            "contentStart": {
                "promptName": prompt_name,
                "contentName": content_name,
                "interactive": False,
                "type": "TOOL",
                "role": "TOOL",
                "toolResultInputConfiguration": {
                    "toolUseId": tool_use_id,
                    "type": "TEXT",
                    "textInputConfiguration": {"mediaType": "text/plain"},
                },
            }
        }
    }


def tool_result(prompt_name: str, content_name: str, content: str) -> dict:
    return {"event": {"toolResult": {"promptName": prompt_name, "contentName": content_name, "content": content}}}


def content_end(prompt_name: str, content_name: str) -> dict:
    return {"event": {"contentEnd": {"promptName": prompt_name, "contentName": content_name}}}


def prompt_end(prompt_name: str) -> dict:
    return {"event": {"promptEnd": {"promptName": prompt_name}}}


def session_end() -> dict:
    return {"event": {"sessionEnd": {}}}
