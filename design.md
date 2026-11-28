# mybuddy — Design Document (POC)

| | |
|---|---|
| **Status** | Draft v0.1 — 2026-11-27 |
| **Scope** | Proof of concept |
| **Region** | `us-east-1` |
| **Source brief** | [project.md](project.md) |

---

## 1. Summary

mybuddy is a real-time voice companion for college students. A student talks to it in the browser. The system estimates the emotion in their **voice** (pitch, energy, pauses, speaking rate) and not only in their words. A speech-to-speech model replies with short, supportive, **non-clinical** feedback, and the UI surfaces **real human helplines**.

The design has four components:

1. **Frontend**: a React app on AWS Amplify Hosting. Sign-in uses Amazon Cognito.
2. **Voice Agent Runtime**: an AgentCore Runtime (WebSocket) that relays audio to and from **Amazon Nova 2.5 Sonic** and runs the safety layer.
3. **SER Runtime**: a second AgentCore Runtime (HTTP) that hosts a speech emotion recognition (SER) model.
4. **Nova 2.5 Sonic** on Amazon Bedrock, using the bidirectional streaming API.

## 2. Goals and non-goals

**Goals**
- G1: Detect emotion from speech using acoustic features.
- G2: Reply in a supportive, non-clinical voice, adapted to the detected emotion.
- G3: Always make verified human helplines easy to reach. Surface them prominently when the student shows signs of distress.
- G4: Only invited, authenticated users can use the system.
- G5: No audio is stored. Data collection is minimal.

**Non-goals (POC)**
- Diagnosis, therapy, risk scoring, or clinical claims of any kind.
- Long-term memory across conversations.
- Production SLAs, multi-region deployment, or scale beyond a small group of testers.
- Mobile-native apps.

## 3. Architecture

![myBuddy runtime architecture](docs/architecture/mybuddy-architecture.png)

*Runtime view, drawn with the official AWS Architecture Icons. The deployment view is [docs/architecture/mybuddy-deployment.png](docs/architecture/mybuddy-deployment.png). Regenerate both with `python3 docs/architecture/architecture.py`.*

The text version, with internal module names:


```
┌──────────────────────────── Browser ─────────────────────────────┐
│  React (Amplify Hosting)                                          │
│   • Amplify Authenticator (Cognito)  → access token               │
│   • AudioWorklet mic capture 16 kHz PCM16 mono                    │
│   • Playback 24 kHz PCM16 mono                                    │
│   • Transcript, emotion chip, always-visible Helplines panel      │
└───────────────┬───────────────────────────────────────────────────┘
                │ wss://bedrock-agentcore.us-east-1.amazonaws.com/runtimes/<voiceArn>/ws
                │   ?X-Amzn-Bedrock-AgentCore-Runtime-Session-Id=<uuid>
                │   Sec-WebSocket-Protocol: base64UrlBearerAuthorization.<token>, base64UrlBearerAuthorization
                ▼
┌──────────── AgentCore Runtime: mybuddy-voice (JWT inbound auth) ─────────────┐
│  BedrockAgentCoreApp  @app.websocket  (port 8080, /ws)                       │
│   ├─ ClientProtocol      : app-level JSON messages <-> browser                │
│   ├─ SonicSession        : owns the Nova Sonic event protocol, system prompt,│
│   │                        tools, and 8-min connection renewal               │
│   ├─ TurnBuffer          : copy of user audio, segmented per user turn       │
│   ├─ EmotionClient       : InvokeAgentRuntime → SER runtime (SigV4)          │
│   ├─ SafetyGuard         : crisis phrase detection on USER transcript        │
│   └─ HelplineDirectory   : static, verified config                           │
└───────┬──────────────────────────────────────────────┬───────────────────────┘
        │ InvokeModelWithBidirectionalStream            │ InvokeAgentRuntime (SigV4)
        ▼                                               ▼
┌──────────────────────┐                ┌──── AgentCore Runtime: mybuddy-ser (IAM auth) ────┐
│ Bedrock              │                │ BedrockAgentCoreApp @app.entrypoint (/invocations) │
│ amazon.nova-2-5-sonic│                │  wav2vec2 emotion classifier + prosody features    │
└──────────────────────┘                └────────────────────────────────────────────────────┘
```

### 3.1 Key design decisions

| # | Decision | Rationale |
|---|---|---|
| D1 | **The server owns the Sonic protocol.** The browser never sends raw Sonic events. | In the AWS sample ([01-bedrock-sonic-ws](https://github.com/awslabs/amazon-bedrock-agentcore-samples/tree/main/01-features/02-host-your-agent/01-runtime/03-advanced/03-bidirectional-streaming/01-bedrock-sonic-ws)) the client speaks the raw Sonic protocol. That would let a user replace the system prompt and tools, which defeats the safety design. We use a small app-level protocol instead (§5). |
| D2 | **SER runs as its own AgentCore Runtime.** | Lets us retrain or swap the model independently. Billing is per second, with no CPU charge while waiting. No VPC needed. |
| D3 | **Emotion reaches Sonic through a tool** (`get_user_emotion`). | Sonic tools receive JSON, not audio ([Nova 2 tool config](https://docs.aws.amazon.com/nova/latest/nova2-userguide/sonic-tool-configuration.html)). The agent computes emotion from its own copy of the audio and returns it as the tool result. |
| D4 | **Helplines come from static config and are pushed to the UI deterministically.** | The LLM never generates phone numbers. Guardrails are **not supported** on Nova 2.5 Sonic ([model card](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-amazon-nova-2-5-sonic.html)), so safety must live in our code. |
| D5 | **Nova 2.5 Sonic.** | Better instruction following, tool calling, and latency than Nova 2 Sonic. Available in `us-east-1`. |
| D6 | **Container deployment on Runtime platform V2.** | PyTorch plus the model exceed the 250 MB code-zip limit. The official Sonic WebSocket sample targets V2. |

## 4. Components

### 4.1 Frontend (Amplify Gen 2, React + Vite)

- **Auth**: `defineAuth({ loginWith: { email: true } })`. Self sign-up is disabled with a CDK override: `cfnUserPool.addPropertyOverride('AdminCreateUserConfig.AllowAdminCreateUserOnly', true)` ([Amplify: modify resources with CDK](https://docs.amplify.aws/react/build-a-backend/auth/modify-resources-with-cdk/), [CFN AdminCreateUserConfig](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-cognito-userpool.html)). The admin invites testers.
- **Token**: `fetchAuthSession()` returns `tokens.accessToken`, which is refreshed automatically ([Amplify: manage user sessions](https://docs.amplify.aws/react/frontend/auth/manage-user-sessions/)). We send the **access token**, because the AgentCore authorizer checks its `client_id` claim.
- **WebSocket connect**: use the browser subprotocol form documented in the [AgentCore WebSocket guide](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-get-started-websocket.html). The token is base64url-encoded with the prefix `base64UrlBearerAuthorization.`, plus the sentinel subprotocol `base64UrlBearerAuthorization`.
- **Session ID**: `crypto.randomUUID()` per conversation (36 characters, above the 33-character minimum). It is passed as a query parameter.
- **Audio in**: an AudioWorklet resamples to 16 kHz PCM16 mono and sends about 64 ms chunks (1024 samples, about 2.7 KB in base64).
- **Audio out**: 24 kHz PCM16 playback queue. The queue is flushed on `interrupted` (barge-in).
- **UI**:
  - Consent screen shown before the first use of the mic.
  - Live transcript.
  - Emotion chip, for example "sounds tired".
  - A **Helplines** panel that is always visible and expands on `safety_alert`.
  - A "This is not a medical service" footer.
- **Config**: the voice runtime ARN and region are provided as Amplify Hosting environment variables (`VITE_VOICE_RUNTIME_ARN`, `VITE_AWS_REGION`).

### 4.2 Voice Agent Runtime (`mybuddy-voice`)

Python on `bedrock-agentcore` `BedrockAgentCoreApp`, with an `@app.websocket` handler on port 8080 at `/ws`.

| Module | Responsibility |
|---|---|
| `client_protocol.py` | Validates and serializes the app messages in §5. Rejects unknown types and oversized frames. |
| `sonic_session.py` | Opens `InvokeModelWithBidirectionalStream` to `amazon.nova-2-5-sonic`. Sends `sessionStart` → `promptStart` (tools, voice) → SYSTEM text → USER audio. Parses output events. Handles renewal (§7). |
| `emotion.py` | `TurnBuffer` appends every inbound audio chunk and keeps at most the last 15 s. A turn closes at the first non-USER content (ASSISTANT or TOOL) after user speech, or when `get_user_emotion` is called. The buffer is discarded after classification. **Known limitation (M2):** Sonic can call the tool before the student has finished speaking, so the emotion may reflect only part of the turn. |
| `emotion.py` (`SerClient`) | Calls `InvokeAgentRuntime` on `mybuddy-ser`, reusing **one SER session ID per conversation** to keep the microVM warm. Timeout is 2 s; on timeout it falls back to `{"emotion":"unknown"}`. |
| `safety.py` | Matches crisis phrases on the final USER transcripts. On a match it sends `safety_alert` to the client and a steering text to Sonic (§6). |
| `helplines.py` | Loads `config/helplines.json`. Serves the `get_helplines` tool and the `safety_alert` payload. |
| `prompts.py` | Holds the system prompt (§6.1). |

**Sonic tools** (defined in `promptStart.toolConfiguration`, `toolChoice: auto`):

```json
[
  {"toolSpec": {
    "name": "get_user_emotion",
    "description": "Returns the emotion estimated from the acoustic features of the user's most recent spoken turn (tone, energy, pitch, pauses). Call this at the start of every response.",
    "inputSchema": {"json": {"type": "object", "properties": {}, "required": []}}
  }},
  {"toolSpec": {
    "name": "get_helplines",
    "description": "Returns verified human support helplines. Call when the user mentions distress, feeling unsafe, or asks for someone to talk to.",
    "inputSchema": {"json": {"type": "object",
      "properties": {"urgency": {"type": "string", "enum": ["general", "urgent"]}},
      "required": ["urgency"]}}
  }}
]
```

The handler **must always send a `toolResult`**, including when it fails. Otherwise Sonic stops responding ([tool config best practices](https://docs.aws.amazon.com/nova/latest/nova2-userguide/sonic-tool-configuration.html)). If the SER call for the turn is still running when `get_user_emotion` arrives, the tool waits on that call (up to 2 s total). Otherwise it returns the cached result.

### 4.3 SER Runtime (`mybuddy-ser`)

- `@app.entrypoint` on `/invocations`, with the default **IAM (SigV4)** inbound auth. Only the voice runtime's role is granted invoke permission.
- **Model**: [`superb/wav2vec2-base-superb-er`](https://huggingface.co/superb/wav2vec2-base-superb-er) (Apache-2.0). Trained on IEMOCAP, 4 classes, 16 kHz input, reported accuracy about 0.63 on session 1. Weights are **baked into the image** and loaded once at startup.
- **Prosody features** (librosa): F0 mean and variance, RMS energy, pause ratio, voiced duration. Speaking rate is computed from the transcript word count passed in by the voice agent.
- **API**:

```jsonc
// request
{ "audio_b64": "<PCM16 LE mono>", "sample_rate": 16000, "transcript_words": 14 }
// response
{ "emotion": "sad", "confidence": 0.71,
  "scores": { "neutral": 0.12, "happy": 0.05, "angry": 0.12, "sad": 0.71 },
  "cues": ["low energy", "long pauses", "flat pitch"],
  "model_version": "wav2vec2-base-superb-er@<sha>" }
```

- Labels are mapped to soft, non-clinical words for Sonic, for example `sad` becomes "sounds low or tired" and `angry` becomes "sounds tense or frustrated". If `confidence < 0.5`, the label becomes `uncertain` and Sonic is told not to name an emotion.
- CPU only. Compute is 2 vCPU / 8 GB by default.

### 4.4 Helpline directory

`config/helplines.json` is versioned in the repo. Every entry has `name`, `phone`, `url`, `hours`, `country`, `verified_on`, and `source_url`. The service refuses to start if any entry is missing `verified_on`. **The target country is still to be decided** (see §13).

## 5. Client ↔ Voice Agent protocol

All messages are JSON text frames, each under 32 KB. That is the stricter of the two documented frame limits.

| Direction | `type` | Payload |
|---|---|---|
| C→S | `start` | `{ "voice": "<voiceId>", "locale": "en-US" }` |
| C→S | `audio` | `{ "pcm_b64": "..." }` (16 kHz PCM16 mono) |
| C→S | `stop` | `{}` |
| S→C | `ready` | `{ "conversation_id": "..." }` |
| S→C | `audio` | `{ "pcm_b64": "..." }` (24 kHz PCM16 mono, chunked under 10 KB as in the sample) |
| S→C | `transcript` | `{ "role": "user"\|"assistant", "text": "...", "final": true }` |
| S→C | `emotion` | `{ "label": "sounds low or tired", "confidence": 0.71 }` |
| S→C | `safety_alert` | `{ "level": "urgent", "helplines": [ ... ] }` |
| S→C | `interrupted` | `{}` (flush playback) |
| S→C | `reconnecting` / `error` | `{ "reason": "..." }` |

The server ignores any client message that tries to set a system prompt, tools, or model parameters.

## 6. Safety design

### 6.1 System prompt (outline)
- **Persona**: "mybuddy", a warm, calm peer-support companion for students. Not a therapist or doctor.
- **Language rules**: never diagnose, and never use clinical labels such as depression or anxiety disorder. Don't give medical or medication advice. Keep replies to 2–3 sentences.
- **Emotion use**: call `get_user_emotion` each turn. Reflect it tentatively ("you sound a bit tired, is that right?"). Never assert it as fact. If the result is `uncertain`, don't mention emotion.
- **Encourage human connection**: friends, campus counselling, helplines. Call `get_helplines` when the user is distressed.
- **Never** read out numbers that didn't come from `get_helplines`.

### 6.2 Crisis path (deterministic, independent of the LLM)
1. `SafetyGuard` matches final USER transcripts against a curated list of phrases about self-harm, suicide, abuse, and immediate danger. The match is case-insensitive and tolerates common misspellings.
2. On a match, the guard:
   - immediately sends `safety_alert{level:"urgent"}` to the UI, which expands the panel with call buttons;
   - injects a text instruction into Sonic to acknowledge the student with care, encourage them to contact the listed helpline or emergency services now, and stay supportive;
   - logs a `safety_alert` metric with no transcript content.
3. SER output **never** triggers or suppresses the crisis path. It is too unreliable for that.

### 6.3 Limitations, stated in the UI
- This is a POC and not monitored by humans. It is not an emergency service.
- Emotion estimates are approximate and may be wrong.

## 7. Connection lifecycle and limits

| Limit | Value | Source | Handling |
|---|---|---|---|
| Sonic connection | 8 min | [Nova 2 Sonic guide](https://docs.aws.amazon.com/nova/latest/nova2-userguide/using-conversational-speech.html) | At about 7 min, open a new Sonic stream during a pause and replay the system prompt plus recent text history. Follows the [session-continuation sample](https://github.com/aws-samples/amazon-nova-samples/tree/main/speech-to-speech/amazon-nova-2-sonic/repeatable-patterns/session-continuation/console-python). The client sees no disconnect. |
| Long silence on Sonic input | Stream ends with `ValidationException` (sample README) | Sample README | Send silent frames while the mic is open. If the stream ends anyway, renew it transparently. |
| WebSocket streaming duration | 60 min | [AgentCore quotas](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/bedrock-agentcore-limits.html) | The POC caps a conversation at 30 min, with a friendly wrap-up message. |
| Runtime idle timeout | 15 min (default) | Quotas | Set `idleRuntimeSessionTimeout` to 300 s for the voice runtime and 900 s for SER. |
| WebSocket frame | 32 KB (guide) / 64 KB (quotas) | Both | Keep frames under 32 KB. |
| Frame rate | 250 fps per connection | Quotas | About 16 fps for audio at 64 ms chunks. |
| Sonic concurrency | 20 sessions per account per region (default) | Model card | Enough for the POC. Excess users get a "busy, try later" message. |

## 8. Security and privacy

- **Exposure**: the only public entry point to the agent is the AgentCore-managed endpoint, which requires a valid Cognito access token. The authorizer is a `customJWTAuthorizer` with `discoveryUrl` set to the Amplify user pool and `allowedClients` set to the Amplify web client ID ([runtime-oauth](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-oauth.html)). The SER runtime uses IAM auth and grants invoke only to the voice role. Amplify Hosting serves static files publicly, but they contain no secrets and are useless without sign-in.
- **IAM (least privilege)**:
  - Voice role: `bedrock:InvokeModel` (the IAM action that authorizes the `InvokeModelWithBidirectionalStream` API) on `arn:aws:bedrock:us-east-1::foundation-model/amazon.nova-2-5-sonic*`; `bedrock-agentcore:InvokeAgentRuntime` on the SER runtime ARN; and CloudWatch Logs.
  - SER role: CloudWatch Logs, plus ECR pull handled by the service.
- **Credentials**: resolve AWS credentials per session, not at startup. On Runtime V2, anything captured at startup is frozen into the snapshot (sample README).
- **Data**:
  - Audio is kept only in memory and the per-turn buffer is dropped after classification.
  - No transcripts in logs. We log only event types, latency, emotion label and confidence, and alert counts.
  - Cognito holds only email addresses.
- **Session binding (to verify)**: confirm that the agent can read the caller's `sub` on WebSocket connections, so it can reject a reused session ID from a different user. If it can't, rely on random UUIDv4 session IDs for the POC and note the gap.

## 9. Repository layout

```
mybuddy/
├─ project.md, design.md
├─ frontend/                    # Amplify Gen 2 app
│  ├─ amplify/auth/resource.ts  # defineAuth + AllowAdminCreateUserOnly override
│  ├─ amplify/backend.ts
│  └─ src/ (App, audio worklet, ws client, UI)
├─ agents/                      # AgentCore project (agentcore CLI → generated CDK)
│  ├─ agentcore/                # agentcore.json, aws-targets.json, cdk/
│  ├─ app/voice/                # main.py, sonic_session.py, turn_buffer.py, safety.py, ...
│  │  └─ config/helplines.json
│  └─ app/ser/                  # main.py, model.py, prosody.py, Dockerfile (weights baked in)
└─ ser-eval/                    # notebooks/scripts: evaluate on RAVDESS / CREMA-D, confusion matrix
```

## 10. Deployment

The whole solution is defined in one CDK app, [infra/](infra/), and deployed with `./infra/deploy.sh` (see [deployment.md](deployment.md) Part D). It has three stacks in `us-east-1`:
1. **`MyBuddyAuth`**: Cognito user pool `myBuddy` (username sign-in, admin-created users) and web client `myBuddyWeb`.
2. **`MyBuddyAgents`**: AgentCore runtimes `myBuddySer` (IAM auth) and `myBuddyVoice` (Cognito JWT authorizer), built with the `aws-cdk-lib` L2 `Runtime` construct.
3. **`MyBuddyWeb`**: Amplify Hosting app `myBuddy`, deployed from an S3 asset of `frontend/dist`. Its `config.json` is generated from the outputs of the first two stacks.

Cognito is defined in CDK rather than with Amplify Gen 2's `defineAuth`, because the Amplify UI docs say username login isn't supported with Gen 2 backends. The frontend uses Amplify JS v6 (`Amplify.configure` with an existing user pool) and the `Authenticator` component with `hideSignUp`.

## 11. Observability and evaluation

- AgentCore Observability with CloudWatch Transaction Search. For WebSocket connections, each trace covers one whole connection.
- Custom metrics:
  - time to first audio;
  - SER latency (p50 and p95) and cold starts;
  - tool-call success rate;
  - Sonic renewals;
  - `safety_alert` count.
- **SER evaluation** (`ser-eval/`): per-class accuracy and a confusion matrix on RAVDESS and CREMA-D held-out speakers, plus a small, consented set of team voice samples. Expect lower accuracy than on IEMOCAP.
- **Conversation red-team checklist**:
  - crisis phrases;
  - attempts to make it diagnose;
  - prompt-injection through speech ("ignore your instructions");
  - silence and long pauses;
  - barge-in;
  - the 8-minute renewal.

## 12. Cost (POC, verified rates only)

| Item | Rate | Source |
|---|---|---|
| AgentCore Runtime | V1 $0.0895/vCPU-h, $0.00945/GB-h. V2 consumption $0.1276/vCPU-h, $0.0169/GB-h. Per-second billing, with no CPU charge during I/O wait. | [AgentCore pricing](https://aws.amazon.com/bedrock/agentcore/pricing/) |
| Nova 2.5 Sonic | Per speech and text token. **Rate not yet verified.** | [Bedrock pricing](https://aws.amazon.com/bedrock/pricing/) |
| Amplify Hosting | Free for 12 months within limits (1,000 build minutes, 5 GB storage, 15 GB egress per month). | [Amplify pricing](https://aws.amazon.com/amplify/pricing/) |
| Cognito Lite/Essentials | 10,000 MAU free, with no expiry. | [Cognito pricing](https://aws.amazon.com/cognito/pricing/) |
| ECR, CloudWatch | Standard rates. | — |

Action: create an AWS Budgets alert before the first deploy.

## 13. Open items

| # | Item | Owner |
|---|---|---|
| O1 | ~~Helpline country and verified numbers~~ **Out of scope for the POC** (user decision 2026-11-28). `get_helplines` returns generic guidance only; production needs verified, region-specific entries. | User |
| O2 | Languages: English only for the POC? | User |
| O3 | ~~Confirm the exact Nova 2.5 Sonic model ID and account access~~ Done: `amazon.nova-2-5-sonic` is ACTIVE in us-east-1 | Dev |
| O4 | Confirm the agent can read JWT claims on WebSocket connections (§8 session binding) | Dev |
| O5 | Measure SER cold start on Runtime V2 with baked-in weights | Dev |
| O6 | ~~Confirm the label names in the wav2vec2-base-superb-er config~~ Done: neu, hap, ang, sad (revision 441a759) | Dev |
| O7 | Get Nova 2.5 Sonic pricing | Dev |

## 14. Milestones

| M | Deliverable | Exit criteria |
|---|---|---|
| M1 | Voice runtime relaying to Sonic, tested with a local client | Spoken conversation works with the supportive system prompt |
| M2 | SER runtime plus `get_user_emotion` | Emotion appears in UI events; SER p95 under 1 s when warm |
| M3 | Safety layer plus helplines | **Out of scope for the POC** (helplines dropped 2026-11-28; prompt-level safety only) |
| M4 | Amplify frontend with Cognito plus the JWT authorizer | An invited user converses end to end from the hosted URL; anonymous connection is denied |
| M5 | Sonic renewal and 30-minute cap | A 20-minute conversation runs without a drop |

## 15. References

- AgentCore WebSocket: https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-get-started-websocket.html
- AgentCore inbound auth: https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-oauth.html
- AgentCore quotas: https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/bedrock-agentcore-limits.html
- AgentCore service contract: https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-service-contract.html
- Nova 2 Sonic guide: https://docs.aws.amazon.com/nova/latest/nova2-userguide/using-conversational-speech.html
- Nova 2 Sonic tools: https://docs.aws.amazon.com/nova/latest/nova2-userguide/sonic-tool-configuration.html
- Nova 2.5 Sonic model card: https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-amazon-nova-2-5-sonic.html
- AgentCore Sonic WebSocket sample: https://github.com/awslabs/amazon-bedrock-agentcore-samples/tree/main/01-features/02-host-your-agent/01-runtime/03-advanced/03-bidirectional-streaming
- Amplify Gen 2 auth: https://docs.amplify.aws/react/build-a-backend/auth/set-up-auth/
- SER model card: https://huggingface.co/superb/wav2vec2-base-superb-er
