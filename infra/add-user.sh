#!/usr/bin/env bash
# Creates a tester in the "myBuddy" user pool with a temporary password.
# The user must choose a new password at first sign-in.
# Usage (from mybuddy/): ./infra/add-user.sh <username>
set -euo pipefail

USERNAME="${1:?usage: add-user.sh <username>}"
export AWS_REGION=us-east-1

POOL_ID=$(aws cloudformation describe-stacks --region us-east-1 --stack-name MyBuddyAuth \
  --query "Stacks[0].Outputs[?OutputKey=='UserPoolId'].OutputValue | [0]" --output text)

read -r -s -p "Temporary password for $USERNAME (min 12 chars, upper, lower, digit): " TEMP_PW
echo

aws cognito-idp admin-create-user --region us-east-1 --user-pool-id "$POOL_ID" --username "$USERNAME" \
  --temporary-password "$TEMP_PW" --message-action SUPPRESS --query "User.[Username,UserStatus]" --output text
