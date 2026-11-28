FROM --platform=linux/arm64 public.ecr.aws/docker/library/python:3.12-slim

WORKDIR /app

RUN pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu "torch>=2.6" \
 && pip install --no-cache-dir "bedrock-agentcore>=1.28,<2" "numpy>=2.0" "transformers>=4.51,<5" "huggingface_hub>=0.30"

COPY ser_model.py download_model.py ./
ENV MODEL_DIR=/opt/model
RUN python download_model.py /opt/model

COPY *.py ./

ENV DOCKER_CONTAINER=1 \
    HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1 \
    TORCH_THREADS=2 \
    LOG_LEVEL=INFO \
    PYTHONUNBUFFERED=1

EXPOSE 8080

RUN useradd -r -m -u 1001 appuser && chown -R appuser /app
USER appuser

CMD ["python", "main.py"]
