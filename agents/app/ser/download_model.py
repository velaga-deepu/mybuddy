"""Build-time download of the pinned SER model revision into MODEL_DIR."""

import os
import sys

from huggingface_hub import snapshot_download

from ser_model import MODEL_ID, MODEL_REVISION

target = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("MODEL_DIR", "/opt/model")
snapshot_download(
    repo_id=MODEL_ID,
    revision=MODEL_REVISION,
    local_dir=target,
    allow_patterns=["config.json", "preprocessor_config.json", "pytorch_model.bin"],
)
print(f"downloaded {MODEL_ID}@{MODEL_REVISION} to {target}")
