"""mybuddy SER runtime: AgentCore HTTP entrypoint (POST /invocations, port 8080).

Only the voice runtime's IAM role may invoke it (design.md §4.3). Audio is processed in
memory and never logged or stored.
"""

from __future__ import annotations

import logging
import os
import time

from pathlib import Path

from bedrock_agentcore import HookConfig, WarmupType
from bedrock_agentcore.runtime import BedrockAgentCoreApp

from classify import BadRequest, classify
from ser_model import EmotionModel

logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO").upper(), format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("mybuddy.ser")

# Loaded once at startup. On Runtime V2 the loaded model is part of the deploy-time snapshot.
MODEL = EmotionModel()
# Build warmup hook (Runtime V2): AgentCore POSTs /warmup during create/update, first "memory"
# (before the snapshot), then "disk" (after it). Both calls share a 120 s limit.
# https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-lifecycle-hooks.html
app = BedrockAgentCoreApp(warmup_hook=HookConfig(path="/warmup"))


def _startup_files() -> list[Path]:
    import torch

    files = [p for p in Path(os.environ.get("MODEL_DIR", "/opt/model")).glob("*") if p.is_file()]
    files += sorted(Path(torch.__file__).parent.joinpath("lib").glob("*.so*"))
    return files


@app.warmup(WarmupType.MEMORY)
def warm_memory():
    """Initialise kernels and caches so every session starts with a warmed model."""
    logger.info("warmup(memory) ms=%d", MODEL.warmup())


@app.warmup(WarmupType.DISK)
def warm_disk():
    """Read the files the first inference touches so they're fast in new sessions."""
    total = 0
    for path in _startup_files():
        with open(path, "rb") as f:
            while chunk := f.read(1 << 20):
                total += len(chunk)
    logger.info("warmup(disk) read_mb=%d ms=%d", total >> 20, MODEL.warmup())


@app.entrypoint
def invoke(payload, context):
    if isinstance(payload, dict) and payload.get("warmup") is True:
        ms = MODEL.warmup()
        logger.info("warmup ms=%d", ms)
        return {"warmed": True, "ms": ms, "model_version": MODEL.version}
    t0 = time.perf_counter()
    try:
        result = classify(payload, MODEL)
    except BadRequest as exc:
        return {"error": str(exc)}
    logger.info(
        "classified emotion=%s confidence=%s ms=%d",
        result["emotion"], result["confidence"], int((time.perf_counter() - t0) * 1000),
    )
    return result


if __name__ == "__main__":
    app.run(port=int(os.environ.get("PORT", "8080")))
