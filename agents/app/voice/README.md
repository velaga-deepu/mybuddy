# mybuddy voice agent (M1)

A WebSocket agent for AgentCore Runtime (`/ws`, port 8080). It relays browser audio to Amazon Nova Sonic and speaks the app protocol in [design.md §5](../../../design.md).

## Layout

| File | Purpose |
|---|---|
| `main.py` | `BedrockAgentCoreApp` WebSocket entrypoint |
| `client_protocol.py` | Validates browser messages. Raw Sonic events are rejected. |
| `sonic_session.py` | One Nova Sonic bidirectional stream per conversation; answers tool calls |
| `sonic_events.py` | Builders for Sonic events |
| `tools.py` | `get_user_emotion` (returns "unknown" until M2) and `get_helplines` (empty until M3) |
| `prompts.py` | System prompt (design §6.1) |
| `credentials.py` | Resolves boto3 credentials per conversation (needed for Runtime V2 snapshots) |
| `iam/bedrock-sonic.json` | Extra IAM policy for the runtime role |
| `dev/local_client.py` | Terminal mic and speaker test client |

## Test

```bash
uv sync --group dev
uv run pytest -q
```

## Run locally against Nova Sonic

You need AWS credentials with `bedrock:InvokeModel` access to Nova 2.5 Sonic (this IAM action authorizes the `InvokeModelWithBidirectionalStream` API) in `us-east-1`.

```bash
# terminal 1: the agent binds to 127.0.0.1:8080 only
AWS_PROFILE=<profile> uv run python main.py

# terminal 2: use headphones
uv run python dev/local_client.py
```

Environment variables:
- `SONIC_MODEL_ID`, default `amazon.nova-2-5-sonic`. To use Nova 2 instead, set `amazon.nova-2-sonic-v1:0`.
- `MYBUDDY_REGION`, default `us-east-1`.
- `LOG_LEVEL`.

## Deploy

From `agents/`:

```bash
agentcore deploy
```

The image is built for ARM64 in CodeBuild and pushed to ECR. Inbound auth is `AWS_IAM` until M4, when it switches to the Cognito JWT authorizer.
