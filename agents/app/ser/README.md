# mybuddy SER runtime (M2)

An AgentCore Runtime with an HTTP entrypoint at `POST /invocations` on port 8080. It classifies the emotion in one user turn of 16 kHz PCM16 mono audio.

Only the voice runtime's IAM role is allowed to invoke it (design.md §4.3). Audio is processed in memory and never logged or stored.

| File | Purpose |
|---|---|
| `main.py` | `BedrockAgentCoreApp` entrypoint. Loads the model once at startup. |
| `classify.py` | Request validation, the confidence floor (0.5 → `uncertain`), and soft labels |
| `ser_model.py` | `superb/wav2vec2-base-superb-er` (Apache-2.0) pinned to revision `441a759`. Labels: neu, hap, ang, sad. |
| `prosody.py` | numpy-only features (energy, pause ratio, F0 mean and variability, speaking rate) and plain-language cues |
| `download_model.py` | Build-time download of the pinned weights to `/opt/model`. The image runs with `HF_HUB_OFFLINE=1`. |

## Request and response

Request:

```json
{ "audio_b64": "<PCM16 LE mono>", "sample_rate": 16000, "transcript_words": 14 }
```

Response:

```json
{ "emotion": "sad", "confidence": 0.71, "label": "sounds low or tired",
  "scores": { "neutral": 0.12, "happy": 0.05, "angry": 0.12, "sad": 0.71 },
  "cues": ["low energy", "long pauses"], "features": { }, "model_version": "superb/wav2vec2-base-superb-er@441a759" }
```

The voice agent passes only `emotion`, `label`, `confidence`, and `cues` on to Nova Sonic.

## Test

Run from the `mybuddy/` root:

```bash
(cd agents/app/ser && uv sync --group dev && uv run pytest -q)
```

## Run locally

Download the pinned weights once:

```bash
mkdir -p /tmp/ser-model
(cd agents/app/ser && uv run python download_model.py /tmp/ser-model)
```

Start the server. It binds to 127.0.0.1:8081 only.

```bash
(cd agents/app/ser && MODEL_DIR=/tmp/ser-model PORT=8081 HF_HUB_OFFLINE=1 uv run python main.py)
```

To point a local voice agent at it, start the voice agent with `SER_LOCAL_URL=http://127.0.0.1:8081/invocations`.
