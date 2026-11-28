# mybuddy: Deployment Guide

| | |
|---|---|
| **Region** | `us-east-1` only |
| **How** | One CDK app ([infra/](infra/)), deployed with `./infra/deploy.sh` |
| **Stacks** | `MyBuddyAuth` · `MyBuddyAgents` · `MyBuddyWeb` |
| **Last updated** | 2026-11-28 |
| **Related** | [design.md](design.md) · [agents/app/voice/README.md](agents/app/voice/README.md) · [agents/app/ser/README.md](agents/app/ser/README.md) |

> **Status:** sections 1–3 (the CDK deployment) are written and the templates synthesize, but **they haven't been deployed or run end to end yet**. Expected outputs come from the docs and local synthesis. They'll be marked verified after the first deployment.
>
> The earlier AgentCore CLI deployment (stack `AgentCore-mybuddy-default`) still exists in the account. It's kept in [Appendix A](#appendix-a-legacy-agentcore-cli-deployment-superseded) for reference. Remove it with the [Teardown](#teardown) steps.

> **Working directory:** run every command from the `mybuddy/` project root. Commands that need another directory run it in a subshell, `( cd … && … )`, so your shell stays in `mybuddy/`.

| Component | Where | Status |
|---|---|---|
| Voice agent (Nova 2.5 Sonic relay) | `MyBuddyAgents` → runtime `myBuddyVoice` | Code verified on AWS via the CLI deployment; CDK deployment pending |
| Speech emotion recognition | `MyBuddyAgents` → runtime `myBuddySer` | Code verified on AWS via the CLI deployment; CDK deployment pending |
| Cognito user pool `myBuddy` (username sign-in) | `MyBuddyAuth` | Pending first deployment |
| Frontend (React, Amplify JS v6) | `MyBuddyWeb` → Amplify app `myBuddy` | Builds locally; deployment pending |
| Helplines / crisis layer | — | Out of scope for the POC ([Appendix B](#appendix-b-safety-and-helplines-out-of-scope-for-the-poc)) |

---

## 1. Prerequisites (one time)

### 1.1 Tools

| Tool | Version used | Check |
|---|---|---|
| AWS CLI v2 | 2.33+ | `aws --version` |
| Node.js and npm | Node 20+ | `node --version` |
| Docker (running) | any recent; builds the `linux/arm64` runtime images | `docker info --format "{{.ServerVersion}} {{.Architecture}}"` |
| Python | 3.12+ | `python3 --version` |
| uv (for the agent unit tests) | any recent | `uv --version` |

### 1.2 AWS account and access

Bedrock model access must include **Nova 2.5 Sonic** in `us-east-1`. Check it; the output should include `amazon.nova-2-5-sonic | ACTIVE`.

```bash
aws bedrock list-foundation-models --region us-east-1 --query "modelSummaries[?contains(modelId,'sonic')].[modelId,modelLifecycle.status]" --output table
```

Your IAM principal needs permission to deploy CloudFormation, IAM, ECR, S3, Lambda, Logs, Cognito, Amplify, and Bedrock AgentCore resources. The account must be bootstrapped for CDK in `us-east-1`. It already is, from the CLI deployment. If it isn't:

```bash
(cd infra && npm ci --no-audit --no-fund && npx cdk bootstrap "aws://$(aws sts get-caller-identity --query Account --output text)/us-east-1")
```

**Confirm the account is not production.** The stacks create IAM roles and billable resources.

### 1.3 Region and credentials (every terminal)

Shell variables override CLI defaults, so pin the region:

```bash
export AWS_REGION=us-east-1 AWS_DEFAULT_REGION=us-east-1
```

Refresh your credentials, then check the account and role:

```bash
aws sts get-caller-identity
```

If you use a named profile, add `--profile <name>`. The exported credentials expire with your session; repeat this step if a command fails with `ExpiredToken`.

```bash
eval "$(aws configure export-credentials --format env)"
```

### 1.4 Run the tests

Voice agent tests (expect `30 passed`):

```bash
(cd agents/app/voice && uv sync --group dev && uv run pytest -q)
```

SER tests (expect `11 passed`):

```bash
(cd agents/app/ser && uv sync --group dev && uv run pytest -q)
```

---

## 2. Deploy the solution with CDK

![myBuddy deployment with AWS CDK](docs/architecture/mybuddy-deployment.png)

The [infra/](infra/) CDK app (TypeScript, `aws-cdk-lib` 2.278) deploys everything in `us-east-1` with one script.

| Stack | Contents |
|---|---|
| `MyBuddyAuth` | Cognito user pool **`myBuddy`**: username sign-in (no email or phone aliases), self sign-up disabled, Lite feature plan, deletion protection on, retained if the stack is deleted. Web client `myBuddyWeb`: SRP auth, no secret. |
| `MyBuddyAgents` | AgentCore runtimes **`myBuddySer`** (IAM auth, V2, `/warmup` build hook) and **`myBuddyVoice`** (V2, **Cognito JWT authorizer**: only access tokens from `myBuddyWeb` are accepted). Uses the `aws-cdk-lib/aws-bedrockagentcore` L2 `Runtime` construct. Images are built locally with Docker for `linux/arm64`. |
| `MyBuddyWeb` | Amplify Hosting app **`myBuddy`**, branch `main`, deployed from a zipped S3 asset (no git repository), with an SPA rewrite rule. |

The voice role can call only Nova 2.5 Sonic (`bedrock:InvokeModel` on the Sonic model ARN, which is the IAM action that authorizes the `InvokeModelWithBidirectionalStream` API) and SER (`grantInvokeRuntime`, which covers `runtime-endpoint/*`). Its default policies are scoped to logs, X-Ray, metrics, and workload identity. There's no `bedrock:InvokeModel *`.

> These are **new** runtimes (`myBuddyVoice`, `myBuddySer`). The CLI-managed stack from Appendix A (`AgentCore-mybuddy-default`) is left untouched. Remove it after the new stack is verified (see Teardown).

### 2.1 Before you start

Docker must be running (step 1.1), and the region and credentials must be set (step 1.3).

### 2.2 Check before deploying (no changes)

Install the dependencies and synthesize the templates:

```bash
(cd infra && npm ci --no-audit --no-fund && npx cdk synth --quiet)
```

Review the changes CloudFormation will make for the Auth and Agents stacks. On a first deploy, every resource is new:

```bash
(cd infra && npx cdk diff MyBuddyAuth MyBuddyAgents)
```

### 2.3 Deploy everything

The script deploys `MyBuddyAuth` and `MyBuddyAgents`, builds the frontend, writes `frontend/dist/config.json` from the stack outputs, then deploys `MyBuddyWeb`. CDK asks for confirmation before any IAM or security-group broadening. The first run takes about 15–25 minutes: Docker image builds, two V2 runtimes with snapshots, and the Amplify deployment.

```bash
./infra/deploy.sh
```

At the end it prints the app URL: `https://main.<appId>.amplifyapp.com`.

### 2.4 Create a tester

You're prompted for a temporary password (at least 12 characters, with upper case, lower case, and a digit). The user sets a new password at first sign-in.

```bash
./infra/add-user.sh student1
```

### 2.5 Verify the gate (anonymous callers must be denied)

The voice runtime must reject a WebSocket that has no token. Expect `401` with a `WWW-Authenticate` header, which is the JWT authorizer's own denial.

```bash
VOICE_ARN=$(aws cloudformation describe-stacks --region us-east-1 --stack-name MyBuddyAgents --query "Stacks[0].Outputs[?OutputKey=='VoiceRuntimeArn'].OutputValue | [0]" --output text)
(cd agents/app/voice && uv run python -c "
import asyncio, sys, urllib.parse, websockets
url = 'wss://bedrock-agentcore.us-east-1.amazonaws.com/runtimes/' + urllib.parse.quote(sys.argv[1], safe='') + '/ws'
async def t():
    try:
        async with websockets.connect(url): print('UNEXPECTED: connected without a token')
    except websockets.exceptions.InvalidStatus as e:
        print(e.response.status_code, 'WWW-Authenticate:', e.response.headers.get('WWW-Authenticate', '<missing>')[:80])
asyncio.run(t())" "$VOICE_ARN")
```

**Stop** and fix it if it connects. Don't share the URL until anonymous access is denied.

### 2.6 Test in the browser

1. Open the app URL and sign in with the step 2.4 username and temporary password, then set a new password.
2. Accept the notice, then choose **Start talking** and allow microphone access. Use headphones.
3. Speak. Expect your transcript, a short spoken reply, and after a turn or two an emotion chip (for example *sounds tense or frustrated*).

Check the runtime logs:

```bash
VOICE_ID=$(aws cloudformation describe-stacks --region us-east-1 --stack-name MyBuddyAgents --query "Stacks[0].Outputs[?OutputKey=='VoiceRuntimeId'].OutputValue | [0]" --output text)
aws logs filter-log-events --region us-east-1 --log-group-name "/aws/bedrock-agentcore/runtimes/${VOICE_ID}-DEFAULT" --start-time $(( ($(date +%s) - 900) * 1000 )) --filter-pattern '?WARNING ?ERROR ?"connection opened" ?"SER warm"' --query "events[].message" --output text
```

### 2.7 Run the frontend locally (optional)

Create `frontend/public/config.json` from [config.example.json](frontend/public/config.example.json), using the step 2.3 outputs, then start the dev server. It binds to `127.0.0.1:5173` only.

```bash
(cd frontend && npm run dev)
```

---

## 3. Operate

### 3.1 Update after a code change

Run the tests (step 1.4), then review the change set. Expect in-place updates; runtime image changes rebuild the containers.

```bash
(cd infra && npx cdk diff MyBuddyAuth MyBuddyAgents)
```

Redeploy everything. This also rebuilds the frontend and regenerates `config.json`.

```bash
./infra/deploy.sh
```

### 3.2 Logs

Voice runtime, last 30 minutes:

```bash
VOICE_ID=$(aws cloudformation describe-stacks --region us-east-1 --stack-name MyBuddyAgents --query "Stacks[0].Outputs[?OutputKey=='VoiceRuntimeId'].OutputValue | [0]" --output text)
aws logs filter-log-events --region us-east-1 --log-group-name "/aws/bedrock-agentcore/runtimes/${VOICE_ID}-DEFAULT" --start-time $(( ($(date +%s) - 1800) * 1000 )) --query "events[].message" --output text
```

SER runtime, last 30 minutes. Expect `warmup ms=…` and `classified emotion=…` lines.

```bash
SER_ID=$(aws cloudformation describe-stacks --region us-east-1 --stack-name MyBuddyAgents --query "Stacks[0].Outputs[?OutputKey=='SerRuntimeId'].OutputValue | [0]" --output text)
aws logs filter-log-events --region us-east-1 --log-group-name "/aws/bedrock-agentcore/runtimes/${SER_ID}-DEFAULT" --start-time $(( ($(date +%s) - 1800) * 1000 )) --query "events[].message" --output text
```

By design, logs contain event types, tool names, emotion labels, and errors. They **never** contain transcripts or audio.

---

## Teardown

> ⚠️ This deletes runtimes, images, IAM roles, and the Amplify app. Run it only when you mean to remove what it targets. CloudWatch Transaction Search stays enabled; turn it off in the CloudWatch console if you no longer need it.

Set the region and credentials as in step 1.3:

```bash
export AWS_REGION=us-east-1 AWS_DEFAULT_REGION=us-east-1
eval "$(aws configure export-credentials --format env)"
```

### Remove the old CLI-managed stack (Appendix A)

Do this before or after deploying the CDK solution; they're independent. Remove both runtimes from the CLI project config. This changes the config only.

```bash
(cd agents && agentcore remove agent --name mybuddy_voice)
```

```bash
(cd agents && agentcore remove agent --name mybuddy_ser)
```

Review the change set. It should show `[-]` for the `AgentCore-mybuddy-default` resources only.

```bash
(cd agents && agentcore deploy --diff --yes)
```

```bash
(cd agents && agentcore deploy --yes)
```

### Leftovers after removing the CLI stack

Deleting `AgentCore-mybuddy-default` leaves these behind:

| Leftover | Why | Remove with |
|---|---|---|
| Log groups `/aws/lambda/AgentCore-mybuddy-default-ApplicationAgentMybuddyS-…` and `…MybuddyV-…` | The template sets `DeletionPolicy: Retain` | `aws logs delete-log-group` |
| Log groups `/aws/bedrock-agentcore/runtimes/mybuddy_mybuddy_{voice,ser}-…-DEFAULT` | Created by the AgentCore service, not by the stack | `aws logs delete-log-group` |
| Two KMS keys (ECR encryption) | CloudFormation schedules key deletion; it isn't immediate | Nothing; they're deleted when the waiting period ends |
| `CDKToolkit` stack and CloudWatch Transaction Search | Shared with other CDK apps / account-level setting | Keep. The CDK deployment (section 2) uses the same bootstrap. |

Find the retained log groups:

```bash
aws logs describe-log-groups --region us-east-1 --log-group-name-prefix /aws/lambda/AgentCore-mybuddy-default --query "logGroups[].logGroupName" --output text
```

```bash
aws logs describe-log-groups --region us-east-1 --log-group-name-prefix /aws/bedrock-agentcore/runtimes/mybuddy_mybuddy --query "logGroups[].logGroupName" --output text
```

Delete each one listed:

```bash
aws logs delete-log-group --region us-east-1 --log-group-name "<log group name>"
```

### Remove the CDK solution (section 2)

```bash
(cd infra && npx cdk destroy MyBuddyWeb MyBuddyAgents)
```

The `myBuddy` user pool has deletion protection and is retained, so `MyBuddyAuth` doesn't delete it. To delete the pool, first turn deletion protection off in the Cognito console, then:

```bash
(cd infra && npx cdk destroy MyBuddyAuth)
```

---

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `ExpiredToken` / `ExpiredTokenException` | Session credentials expired | Refresh credentials, then repeat step 1.3 |
| `The security token included in the request is expired` **during** `agentcore deploy` | The session ran out mid-deploy. CloudFormation keeps running on AWS's side, but the CLI loses track and doesn't save its state. | Refresh credentials (use a longer session if you can), repeat step 1.3, check `aws cloudformation describe-stacks --region us-east-1 --stack-name AgentCore-mybuddy-default --query "Stacks[0].StackStatus"`, wait until it isn't `*_IN_PROGRESS`, then run `agentcore deploy --yes` again so the CLI saves its state |
| `SER call failed: AccessDeniedException` in the voice logs, no `[emotion]` events | The voice role can invoke the SER `runtime` ARN but not its `runtime-endpoint` ARN | Make sure [invoke-ser.json](agents/app/voice/iam/invoke-ser.json) is in `additionalPolicies` and has the current SER ARN, then redeploy (B5–B6) |
| `SER timed out; answering unknown` in the voice logs, and SER `classified … ms=` in the tens of seconds | SER cold start on a freshly restored microVM | Expected on the first turn of a conversation. Check that `warmup ms=` appears in the SER logs at conversation start; later turns should be about 100–200 ms. |
| `404 UnknownOperationException` from `InvokeAgentRuntime` | The runtime ARN variable is empty, usually because the lookup failed with expired credentials | Repeat A2, then re-run the ARN lookup |
| `No AWS credentials configured` from `agentcore deploy --yes` | `--yes` reads only environment variables | Repeat step 1.3 (`eval "$(aws configure export-credentials --format env)"`) |
| Resources or calls land in the wrong region | Shell `AWS_REGION` overrides defaults | Repeat step 1.3 |
| `Couldn't find agentcore.json` or similar | Command ran outside `agents/` | Use the `( cd agents && … )` form shown above |
| `[error] could not start conversation` | No credentials, no Sonic access, or a wrong model ID | Check the logs (step 3.2); check model access (0.2) and `SONIC_MODEL_ID` |
| `cannot pickle 'SSLContext' object` | Old build without the credentials fix | Redeploy current code ([credentials.py](agents/app/voice/credentials.py) has `__deepcopy__`) |
| WebSocket handshake `403 AccessDeniedException` | Caller lacks `bedrock-agentcore:InvokeAgentRuntimeWithWebSocketStream` | Add the permission to the caller's IAM principal |
| `424 RuntimeClientError` | The container returned an error | Check the logs (step 3.2) |
| `409 RetryableConflictException` | Session is being provisioned or torn down | Retry with backoff |
| `./infra/deploy.sh` stops with `Docker is not running` | The runtime images are built locally | Start Docker Desktop, then re-run |
| `npm` `EACCES` under `~/.npm` | The npm cache has files owned by root | Use a separate cache, for example `npm ci --cache /tmp/npm-cache-mybuddy`, or fix the ownership of `~/.npm` |
| Browser shows `Could not connect to myBuddy` | Expired or missing token, wrong runtime ARN in `config.json`, or the handshake was rejected | Sign out and in again; check `config.json` against the `MyBuddyAgents` outputs; check the voice logs (step 3.2) |
| Browser shows `model_stream_error`; voice logs show `sonic receive failed: AccessDeniedException` | The voice role lacks `bedrock:InvokeModel` on the Sonic model. There's no `bedrock:InvokeModelWithBidirectionalStream` IAM action; the API is authorized by `bedrock:InvokeModel`. | Make sure [agents-stack.ts](infra/lib/agents-stack.ts) grants `bedrock:InvokeModel` on `foundation-model/amazon.nova-2-5-sonic*`, then redeploy (step 3.1) |
| Close codes `1008` / `1009` | Frame rate or frame size limit exceeded | Keep frames under 32 KB (already enforced) |

---

## Appendix A: Legacy AgentCore CLI deployment (superseded)

> This is how M1 and M2 were first deployed and verified, using the AgentCore CLI (stack `AgentCore-mybuddy-default`, runtimes `mybuddy_mybuddy_voice` and `mybuddy_mybuddy_ser`). **Section 2 replaces it.** Kept for reference and for the measurements it records.

### A. Voice agent runtime (M1)

#### A1. Pin the region to us-east-1

Shell variables override CLI defaults. If `AWS_REGION` is set to another region (for example `us-west-2`), AWS calls can go to the wrong region. Run this in **every** terminal you deploy from:

```bash
export AWS_REGION=us-east-1 AWS_DEFAULT_REGION=us-east-1
```

#### A2. Refresh credentials and export them to the environment

`agentcore deploy --yes` reads credentials **only from environment variables**. Refresh your credentials, then check that the account and role are the ones you expect:

```bash
aws sts get-caller-identity
```

Export the credentials into the current shell. Nothing is written to disk. If you use a named profile, add `--profile <name>`.

```bash
eval "$(aws configure export-credentials --format env)"
```

The exported credentials expire with your session. If a later step fails with `ExpiredToken`, repeat A2.

#### A3. Check the deployment target

[agents/agentcore/aws-targets.json](agents/agentcore/aws-targets.json) must contain exactly one target in `us-east-1`:

```json
[
  { "name": "default", "description": "mybuddy POC - us-east-1 only",
    "account": "<your 12-digit account id>", "region": "us-east-1" }
]
```

To regenerate it for the account you're signed in to:

```bash
ACCT=$(aws sts get-caller-identity --query Account --output text)
cat > agents/agentcore/aws-targets.json <<EOF
[ { "name": "default", "description": "mybuddy POC - us-east-1 only", "account": "$ACCT", "region": "us-east-1" } ]
EOF
```

#### A4. Validate the configuration

Expect `Valid`.

```bash
(cd agents && agentcore validate)
```

The runtime definition is in [agents/agentcore/agentcore.json](agents/agentcore/agentcore.json):

| Field | Value |
|---|---|
| `name` | `mybuddy_voice`. **Don't rename it**: a rename destroys and recreates the runtime. |
| `build` | `Container`, built from [agents/app/voice/Dockerfile](agents/app/voice/Dockerfile) for ARM64 in CodeBuild |
| `protocol` / auth | `HTTP` (serves `/ws` and `/ping`) / `AWS_IAM` until M4 |
| `lifecycleConfiguration` | idle 300 s, max lifetime 3600 s |
| `envVars` | `SONIC_MODEL_ID=amazon.nova-2-5-sonic`, `MYBUDDY_REGION=us-east-1`, `LOG_LEVEL=INFO` |
| `additionalPolicies` | [agents/app/voice/iam/bedrock-sonic.json](agents/app/voice/iam/bedrock-sonic.json): `bedrock:InvokeModel` on Nova 2.5 Sonic in us-east-1 only |

#### A5. Dry run (no changes)

```bash
(cd agents && agentcore deploy --dry-run --yes)
```

Expected checks, all marked ✓:
- Load deployment target
- Validate project
- Sync CDK dependencies
- Build CDK project
- Synthesize CloudFormation
- Check bootstrap status
- Check stack status

If **Check bootstrap status** fails, bootstrap CDK once for this account and region:

```bash
(cd agents/agentcore/cdk && npx cdk bootstrap "aws://$(aws sts get-caller-identity --query Account --output text)/us-east-1")
```

#### A6. Review the change set

```bash
(cd agents && agentcore deploy --diff --yes)
```

Every line should be an addition (`[+]`) and every ARN should be in `us-east-1`. On a first deploy, expect:

| Resource | Purpose |
|---|---|
| `AWS::ECR::Repository` and `AWS::KMS::Key` | Image repository, encrypted with its own KMS key |
| `AWS::CodeBuild::Project` and its IAM role | Builds the ARM64 container image |
| `AWS::Lambda::Function`, `AWS::Logs::LogGroup`, `AWS::CloudFormation::CustomResource` | Starts the image build during the deploy |
| `AWS::IAM::Role` and policies (Runtime execution role) | Runtime permissions: Sonic invoke and its own logs |
| `AWS::BedrockAgentCore::Runtime` | The `mybuddy_voice` runtime |

**Stop** if the diff shows `[-]` (removal) or `[~]` (replacement) on a resource you didn't intend to change.

#### A7. Deploy

This takes a few minutes: the CDK deploys, CodeBuild builds the image, and the runtime is created. The log path is printed at the end, under `agents/agentcore/.cli/logs/deploy/`.

```bash
(cd agents && agentcore deploy --yes)
```

> On the first deploy, the CLI also enables **CloudWatch Transaction Search** for the account and region, for AgentCore observability. This is an account-level setting, not part of the stack, so teardown doesn't turn it off. Traces take about 10 minutes to start being indexed.

#### A8. Check the deployment

```bash
(cd agents && agentcore status --runtime mybuddy_voice)
```

Save the Runtime ARN to a variable for the next steps. It looks like `arn:aws:bedrock-agentcore:us-east-1:<account>:runtime/mybuddy_mybuddy_voice-<suffix>`. The current deployment's runtime ID is `mybuddy_mybuddy_voice-p0iw05Esm3`.

```bash
RUNTIME_ARN=$(aws cloudformation describe-stacks --region us-east-1 --stack-name AgentCore-mybuddy-default --query "Stacks[0].Outputs[?contains(OutputKey,'RuntimeArn')].OutputValue | [0]" --output text)
echo "$RUNTIME_ARN"
```

#### A9. Smoke test the deployed runtime (SigV4)

While auth is IAM, only signed callers in your account can connect. The caller needs `bedrock-agentcore:InvokeAgentRuntimeWithWebSocketStream` on the runtime.

Create a test utterance as 16 kHz mono PCM16:

```bash
say -o /tmp/u.aiff "Hi. I have exams next week and I feel so tired and stressed."
afconvert -f WAVE -d LEI16@16000 -c 1 /tmp/u.aiff /tmp/u.wav
```

Stream it to the deployed runtime and save the spoken reply:

```bash
(cd agents/app/voice && uv run python dev/scripted_test.py /tmp/u.wav --runtime-arn "$RUNTIME_ARN" --out /tmp/reply.wav)
```

A pass looks like this:
- `[ready]`
- a `user:` transcript and a short, supportive `assistant:` reply
- `reply audio: N s` with N > 0

Listen to the reply:

```bash
afplay /tmp/reply.wav
```

**Check that unsigned callers are rejected.** A WebSocket connection to the runtime URL without SigV4 must fail with **HTTP 403**. This was confirmed on 2026-11-27.

#### A10. Logs

Recent logs:

```bash
(cd agents && agentcore logs --runtime mybuddy_voice --since 30m)
```

Errors only:

```bash
(cd agents && agentcore logs --runtime mybuddy_voice --level error --since 1h)
```

By design, logs contain event types, tool names, and errors. They **never** contain transcripts or audio.

#### A11. Update after a code change

Run the tests:

```bash
(cd agents/app/voice && uv run pytest -q)
```

Review the change set. Expect in-place updates only.

```bash
(cd agents && agentcore deploy --diff --yes)
```

Deploy, then repeat A9:

```bash
(cd agents && agentcore deploy --yes)
```

---

### B. SER runtime and connection (M2)

The SER runtime (`mybuddy_ser`) classifies the emotion in each user turn. It uses IAM auth only. The voice runtime calls it with `InvokeAgentRuntime`, reusing one SER session per conversation so the same microVM stays warm.

Before each AWS step, set the region and export credentials as in A1 and A2.

#### B1. Test the SER code

Expect `10 passed`.

```bash
(cd agents/app/ser && uv sync --group dev && uv run pytest -q)
```

The voice agent tests now include the emotion pipeline. Expect `29 passed`.

```bash
(cd agents/app/voice && uv run pytest -q)
```

#### B2. Optional: run SER locally with the real model

Download the pinned model weights once (`superb/wav2vec2-base-superb-er`, revision `441a759`, Apache-2.0):

```bash
mkdir -p /tmp/ser-model
(cd agents/app/ser && uv run python download_model.py /tmp/ser-model)
```

Start SER on `127.0.0.1:8081`. There's no output until a request is classified.

```bash
(cd agents/app/ser && MODEL_DIR=/tmp/ser-model PORT=8081 HF_HUB_OFFLINE=1 uv run python main.py)
```

In a second terminal, start the voice agent pointed at the local SER:

```bash
(cd agents/app/voice && SER_LOCAL_URL=http://127.0.0.1:8081/invocations MYBUDDY_REGION=us-east-1 uv run python main.py)
```

In a third terminal, run the scripted test (A9 shows how to create `/tmp/u.wav`). Expect an `[emotion]` line, for example `{"label": "sounds tense or frustrated", "confidence": 0.6}`.

```bash
(cd agents/app/voice && uv run python dev/scripted_test.py /tmp/u.wav --out /tmp/reply.wav)
```

#### B3. Register the SER runtime

This was done once already. `mybuddy_ser` is in [agents/agentcore/agentcore.json](agents/agentcore/agentcore.json). The command is shown for reference: re-running it on an existing project fails because the name is taken.

```bash
(cd agents && agentcore add agent --name mybuddy_ser --type byo --build Container --language Python --framework Strands --model-provider Bedrock --code-location app/ser --entrypoint main.py --protocol HTTP --authorizer-type AWS_IAM --idle-timeout 900 --max-lifetime 3600 --json)
```

| Field | Value |
|---|---|
| `build` | `Container`. [agents/app/ser/Dockerfile](agents/app/ser/Dockerfile) installs CPU-only PyTorch and bakes the pinned weights into `/opt/model` at build time, so the runtime runs offline. |
| auth | `AWS_IAM`. No public or JWT access. |
| `lifecycleConfiguration` | idle 900 s, max lifetime 3600 s |
| `envVars` | `LOG_LEVEL=INFO`, `TORCH_THREADS=2` |

#### B4. Deploy the SER runtime

Review the change set. Expect `[+]` for the `mybuddy_ser` resources and two in-place `[~]` updates: a voice image rebuild, and the shared CodeBuild role gaining access to the new ECR repository. **Stop** if anything shows `[-]`.

```bash
(cd agents && agentcore deploy --diff --yes)
```

Deploy. This takes about 10 minutes, because the image build downloads PyTorch and the model.

```bash
(cd agents && agentcore deploy --yes)
```

If the deploy fails with `The security token included in the request is expired`, see Troubleshooting. Save the SER Runtime ARN:

```bash
SER_ARN=$(aws cloudformation describe-stacks --region us-east-1 --stack-name AgentCore-mybuddy-default --query "Stacks[0].Outputs[?contains(OutputKey,'MybuddySerRuntimeArn')].OutputValue | [0]" --output text)
echo "$SER_ARN"
```

The current deployment's SER runtime ID is `mybuddy_mybuddy_ser-4vOZGkDDmp`.

#### B5. Connect the voice runtime to SER

In [agents/agentcore/agentcore.json](agents/agentcore/agentcore.json), the `mybuddy_voice` runtime needs:
- a `connections` entry for the SER ARN. The CDK grants `bedrock-agentcore:InvokeAgentRuntime` and `InvokeAgentRuntimeForUser` on the SER **runtime** ARN only, with no shell (`exec`) access.
- an extra policy, [agents/app/voice/iam/invoke-ser.json](agents/app/voice/iam/invoke-ser.json), that also grants `InvokeAgentRuntime` on the SER **runtime-endpoint** ARNs (`…/runtime-endpoint/*`). Per the [IAM service reference](https://servicereference.us-east-1.amazonaws.com/v1/bedrock-agentcore/bedrock-agentcore.json), `InvokeAgentRuntime` is authorized against both the `runtime` and the `runtime-endpoint` resource, and calls go through the `DEFAULT` endpoint. Without this policy, every SER call fails with `AccessDeniedException`.
- the env vars `SER_RUNTIME_ARN` and `SER_TIMEOUT_S=3.0`.

```json
"envVars": [
  { "name": "SONIC_MODEL_ID", "value": "amazon.nova-2-5-sonic" },
  { "name": "MYBUDDY_REGION", "value": "us-east-1" },
  { "name": "LOG_LEVEL", "value": "INFO" },
  { "name": "SER_RUNTIME_ARN", "value": "<SER Runtime ARN>" },
  { "name": "SER_TIMEOUT_S", "value": "3.0" }
],
"additionalPolicies": ["iam/bedrock-sonic.json", "iam/invoke-ser.json"],
"connections": [
  { "id": "ser", "to": { "type": "runtime", "arn": "<SER Runtime ARN>" },
    "description": "voice agent invokes SER runtime per user turn" }
]
```

If you redeploy SER under a new ARN, update both ARNs in [invoke-ser.json](agents/app/voice/iam/invoke-ser.json) as well.

Validate. Expect `Valid`.

```bash
(cd agents && agentcore validate)
```

Check the permission before deploying. This uses the IAM policy simulator, which is read-only. Expect `allowed` for both resources.

```bash
SER_ARN=$(aws cloudformation describe-stacks --region us-east-1 --stack-name AgentCore-mybuddy-default --query "Stacks[0].Outputs[?contains(OutputKey,'MybuddySerRuntimeArn')].OutputValue | [0]" --output text)
aws iam simulate-custom-policy --policy-input-list "$(cat agents/app/voice/iam/invoke-ser.json)" --action-names bedrock-agentcore:InvokeAgentRuntime --resource-arns "$SER_ARN" "$SER_ARN/runtime-endpoint/DEFAULT" --query "EvaluationResults[].EvalDecision" --output text
```

#### B6. Redeploy the voice runtime

Review the change set. Expect in-place `[~]` updates to the voice runtime and `[+]` for the new `AdditionalCustomPolicy1`. **Stop** if anything shows `[-]`.

```bash
(cd agents && agentcore deploy --diff --yes)
```

```bash
(cd agents && agentcore deploy --yes)
```

Check that the deployed voice role now allows the endpoint. Expect `allowed`.

```bash
VOICE_ROLE_ARN=$(aws cloudformation describe-stacks --region us-east-1 --stack-name AgentCore-mybuddy-default --query "Stacks[0].Outputs[?contains(OutputKey,'MybuddyVoiceRoleArn')].OutputValue | [0]" --output text)
aws iam simulate-principal-policy --policy-source-arn "$VOICE_ROLE_ARN" --action-names bedrock-agentcore:InvokeAgentRuntime --resource-arns "$SER_ARN/runtime-endpoint/DEFAULT" --query "EvaluationResults[0].EvalDecision" --output text
```

#### B7. Test end to end

```bash
RUNTIME_ARN=$(aws cloudformation describe-stacks --region us-east-1 --stack-name AgentCore-mybuddy-default --query "Stacks[0].Outputs[?contains(OutputKey,'MybuddyVoiceRuntimeArn')].OutputValue | [0]" --output text)
(cd agents/app/voice && uv run python dev/scripted_test.py /tmp/u3.wav --runtime-arn "$RUNTIME_ARN" --out /tmp/reply-m2.wav)
```

A pass looks like this (verified 2026-11-28):
- `[ready]`
- an `[emotion]` line, for example `{"label": "sounds tense or frustrated", "confidence": 0.6}`
- `messages:` includes `'emotion': 1`

Check the SER logs. Expect a `warmup ms=…` line when the conversation starts, then `classified emotion=… confidence=… ms=…` lines, and no `AccessDeniedException` in the voice logs.

> **Cold start:** each conversation uses its own SER session, so the first call restores a fresh microVM. The first measurement on AWS stalled for about 70 s. The voice agent fires a `{"warmup": true}` request as soon as the conversation starts, and SER runs PyTorch single-threaded with one inference at a time. Until SER is warm, `get_user_emotion` answers `unknown` after `SER_TIMEOUT_S` (3 s), so the conversation is never blocked.

```bash
(cd agents && agentcore logs --runtime mybuddy_ser --since 15m)
```

```bash
(cd agents && agentcore logs --runtime mybuddy_voice --since 15m --query "SER call failed")
```

#### B8. SER cold start: the build warmup hook

On Runtime V2, each session starts from a snapshot, and files are read in lazily. Without warmup, the first SER inference in a new session stalled for 50–70 s on AWS. The fix uses the documented [build warmup hook](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-lifecycle-hooks.html). AgentCore calls `POST /warmup` during create and update: first with `memory` (before the snapshot), then with `disk` (after it). Both calls share a 120 s limit.

| Where | What |
|---|---|
| [agents/app/ser/main.py](agents/app/ser/main.py) | `BedrockAgentCoreApp(warmup_hook=HookConfig(path="/warmup"))`. The `memory` handler runs one inference. The `disk` handler reads the model files and PyTorch's shared libraries, then runs one inference. |
| [agents/agentcore/cdk/lib/cdk-stack.ts](agents/agentcore/cdk/lib/cdk-stack.ts) | Property override `HooksConfiguration.Build.Warmup.Action.HttpPost.Path = /warmup` on the SER runtime only, because aws-cdk-lib 2.261 doesn't model the field yet. Updates apply without interruption. |
| [agents/app/voice/emotion.py](agents/app/voice/emotion.py) | Sends a background `{"warmup": true}` call at conversation start. No SDK retries, so a slow call isn't duplicated. Backs off and retries on `RetryableConflictException`. |

The runtime must be on platform V2 to use this hook. Check it (read-only):

AWS CLI 2.33.2 doesn't return these fields yet, so the check uses boto3 from the voice project's environment:

```bash
(cd agents/app/voice && uv run python -c "import boto3,json; d=boto3.client('bedrock-agentcore-control',region_name='us-east-1').get_agent_runtime(agentRuntimeId='mybuddy_mybuddy_ser-4vOZGkDDmp'); print(json.dumps([d.get('platformVersion'), d.get('hooksConfiguration')]))")
```

Expected output: `"V2"` and `{"build": {"warmup": {"action": {"httpPost": {"path": "/warmup", "port": 8080}}}}}`.

The hook logs go to log streams whose names start with `build-logs-`. Expect `warmup(memory) ms=…` and `warmup(disk) read_mb=… ms=…`, and no `[ERROR]` lines:

```bash
aws logs filter-log-events --region us-east-1 --log-group-name /aws/bedrock-agentcore/runtimes/mybuddy_mybuddy_ser-4vOZGkDDmp-DEFAULT --log-stream-name-prefix build-logs- --query "events[].message" --output text
```

Measured on 2026-11-28:
- The `disk` phase succeeded in 19–21 s, with 99 s of the 120 s budget left.
- The in-session warmup dropped from 66 s to **0.3 s**.
- Classification dropped from 51–70 s to 2.4–3.2 s. Most of that was silence in the 15 s turn buffer.

SER now trims the silence before and after the speech, and gives the model at most the last 8 s. Using both vCPUs (`TORCH_THREADS=2`) and a 3 s voice timeout, turn 2 classified in 0.8 s and the emotion reached Sonic. Turn 1 took 2.1 s, because it was the first inference on 8 s of input. The warmups now run on 8 s of audio to cover that.

**If a warmup handler fails, or both calls take more than 120 s, the runtime update fails** (`UPDATE_FAILED`). If that happens, check the `build-logs-` stream first.

---

## Appendix B: Safety and helplines (out of scope for the POC)

Verified helpline numbers are **not part of the POC** (decision of 2026-11-28). Nothing extra needs deploying. What's in place:
- The system prompt ([agents/app/voice/prompts.py](agents/app/voice/prompts.py)) forbids diagnosis and clinical labels, and forbids inventing phone numbers, websites, or organisations.
- `get_helplines` returns no entries. It returns guidance to contact a trusted person, campus counselling, or local emergency services if the student is in danger.

A production version would need verified, region-specific helplines (each with `verified_on` and `source_url`), plus the deterministic crisis-phrase check from design.md §6.2.

---

## References

- AgentCore WebSocket guide: https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-get-started-websocket.html
- AgentCore inbound auth (JWT): https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-oauth.html
- AgentCore quotas: https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/bedrock-agentcore-limits.html
- AgentCore CLI: https://github.com/aws/agentcore-cli
- Nova 2.5 Sonic model card: https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-amazon-nova-2-5-sonic.html
