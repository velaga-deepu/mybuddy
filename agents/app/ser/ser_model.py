"""wav2vec2 speech emotion classifier (superb/wav2vec2-base-superb-er, Apache-2.0).

Labels from the model's config.json: 0 neu, 1 hap, 2 ang, 3 sad.
Weights are baked into the image at a pinned revision (see Dockerfile).
"""

from __future__ import annotations

import os
import threading
import time
import warnings

import numpy as np

MODEL_ID = "superb/wav2vec2-base-superb-er"
MODEL_REVISION = "441a7599c3b22107314dcbd9166621c5c83f2cc5"
LABELS = {"neu": "neutral", "hap": "happy", "ang": "angry", "sad": "sad"}


class EmotionModel:
    def __init__(self, model_dir: str | None = None) -> None:
        import torch
        from transformers import Wav2Vec2FeatureExtractor, Wav2Vec2ForSequenceClassification

        torch.set_num_threads(int(os.environ.get("TORCH_THREADS", "1")))
        try:
            torch.set_num_interop_threads(1)
        except RuntimeError:  # already set in this process
            pass
        self._lock = threading.Lock()  # one inference at a time; concurrent calls only contend for 2 vCPUs
        src = model_dir or os.environ.get("MODEL_DIR") or MODEL_ID
        kwargs = {} if os.path.isdir(src) else {"revision": MODEL_REVISION}
        self._torch = torch
        self._fx = Wav2Vec2FeatureExtractor.from_pretrained(src, **kwargs)
        with warnings.catch_warnings():
            # The model's config.json carries a legacy `gradient_checkpointing` key; harmless for inference.
            warnings.filterwarnings("ignore", message="Passing `gradient_checkpointing`")
            self._model = Wav2Vec2ForSequenceClassification.from_pretrained(src, **kwargs).eval()
        self._id2label = self._model.config.id2label
        self.version = f"{MODEL_ID}@{MODEL_REVISION[:7]}"

    def warmup(self) -> int:
        """Run one short inference so kernels are initialised after a (snapshot) restore. Returns ms."""
        t0 = time.perf_counter()
        rng = np.random.default_rng(0)
        # Warm at the largest input the model gets (classify.MODEL_MAX_SAMPLES = 8 s), so the first real
        # turn doesn't pay one-time allocation for a larger shape (measured 2.1 s vs 0.8 s on AWS).
        self.scores((0.01 * rng.standard_normal(8 * 16000)).astype(np.float32))
        return int((time.perf_counter() - t0) * 1000)

    def scores(self, x: np.ndarray) -> dict[str, float]:
        inputs = self._fx(x, sampling_rate=16000, return_tensors="pt")
        with self._lock, self._torch.inference_mode():
            logits = self._model(**inputs).logits[0]
        probs = self._torch.softmax(logits, dim=-1).tolist()
        return {LABELS.get(self._id2label[i], self._id2label[i]): round(p, 4) for i, p in enumerate(probs)}
