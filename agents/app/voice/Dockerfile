# AgentCore Runtime containers run on ARM64 (built in CodeBuild by `agentcore deploy`).
FROM --platform=linux/arm64 public.ecr.aws/docker/library/python:3.12-slim

WORKDIR /app

# Keep in sync with pyproject.toml [project].dependencies
RUN pip install --no-cache-dir "bedrock-agentcore>=1.28,<2" "aws_sdk_bedrock_runtime>=0.3.0,<0.8.0" "boto3>=1.43.95"

COPY *.py ./

# BedrockAgentCoreApp binds 0.0.0.0 only when it detects a container; outside one it binds 127.0.0.1.
ENV DOCKER_CONTAINER=1 \
    LOG_LEVEL=INFO \
    PYTHONUNBUFFERED=1

EXPOSE 8080

RUN useradd -r -m -u 1001 appuser && chown -R appuser /app
USER appuser

CMD ["python", "main.py"]
