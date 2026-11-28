import json

from tools import TOOL_SPECS, ToolRouter


async def test_unknown_emotion_default():
    assert await ToolRouter().run("get_user_emotion", "{}") == {"emotion": "unknown"}


async def test_helplines_empty_until_verified_config():
    out = await ToolRouter().run("get_helplines", '{"urgency":"urgent"}')
    assert out["helplines"] == [] and out["urgency"] == "urgent"


async def test_bad_input_and_unknown_tool_never_raise():
    assert "error" in await ToolRouter().run("nope", None)
    out = await ToolRouter().run("get_helplines", "not json")
    assert "error" in out


def test_tool_specs_are_valid_json_schemas():
    for spec in TOOL_SPECS:
        schema = json.loads(spec["toolSpec"]["inputSchema"]["json"])
        assert schema["type"] == "object"
