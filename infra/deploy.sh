#!/usr/bin/env bash
# Deploys the whole mybuddy solution to us-east-1:
#   1. MyBuddyAuth   - Cognito user pool "myBuddy" (username sign-in, admin-created users only)
#   2. MyBuddyAgents - AgentCore SER + voice runtimes (images built locally by Docker for linux/arm64)
#   3. frontend      - Vite build, plus config.json generated from the stack outputs
#   4. MyBuddyWeb    - Amplify Hosting app "myBuddy" serving the build
#
# Run from the mybuddy/ project root:  ./infra/deploy.sh
# Needs: AWS credentials for the target account, Docker running, Node 20+, npm.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
INFRA="$ROOT/infra"
FRONTEND="$ROOT/frontend"
OUTPUTS="$INFRA/cdk-outputs.json"

export AWS_REGION=us-east-1 AWS_DEFAULT_REGION=us-east-1
export CDK_DEFAULT_REGION=us-east-1

aws sts get-caller-identity --query Arn --output text >/dev/null || { echo "AWS credentials are not valid" >&2; exit 1; }
docker info >/dev/null 2>&1 || { echo "Docker is not running; it is needed to build the runtime images" >&2; exit 1; }

echo "==> Installing infra dependencies"
(cd "$INFRA" && npm ci --no-audit --no-fund)

echo "==> Deploying MyBuddyAuth and MyBuddyAgents"
(cd "$INFRA" && npx cdk deploy MyBuddyAuth MyBuddyAgents --require-approval broadening --outputs-file "$OUTPUTS")

echo "==> Writing frontend config from the stack outputs"
python3 - "$OUTPUTS" "$FRONTEND/public/config.json" <<'EOF'
import json, sys
o = json.load(open(sys.argv[1]))
cfg = {
    "region": "us-east-1",
    "userPoolId": o["MyBuddyAuth"]["UserPoolId"],
    "userPoolClientId": o["MyBuddyAuth"]["UserPoolClientId"],
    "voiceRuntimeArn": o["MyBuddyAgents"]["VoiceRuntimeArn"],
}
json.dump(cfg, open(sys.argv[2], "w"), indent=2)
print("wrote", sys.argv[2])
EOF

echo "==> Building the frontend (Vite copies public/config.json into dist/)"
(cd "$FRONTEND" && npm ci --no-audit --no-fund && npm run build)
test -f "$FRONTEND/dist/config.json" || { echo "dist/config.json is missing after the build" >&2; exit 1; }

echo "==> Deploying MyBuddyWeb"
(cd "$INFRA" && npx cdk deploy MyBuddyWeb --require-approval broadening --outputs-file "$OUTPUTS")

URL=$(python3 -c "import json,sys; print(json.load(open(sys.argv[1]))['MyBuddyWeb']['AppUrl'])" "$OUTPUTS")
echo
echo "myBuddy is deployed: $URL"
echo "Create a tester with: ./infra/add-user.sh <username>"
