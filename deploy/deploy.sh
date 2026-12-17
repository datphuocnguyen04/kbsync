#!/usr/bin/env bash
# Deploy / update the daily job. Needs: AWS CLI (logged in), Docker running, API_KEY in env or .env.
set -euo pipefail
export MSYS_NO_PATHCONV=1  # Git Bash on Windows: do not rewrite /kbsync/... into a file path
cd "$(dirname "$0")/.."

REGION="${AWS_REGION:-$(aws configure get region)}"
STACK=kbsync
PARAM=/kbsync/api-key
[ -z "${API_KEY:-}" ] && [ -f .env ] && API_KEY="$(grep -E '^(API_KEY|GEMINI_API_KEY)=' .env | head -1 | cut -d= -f2-)"
: "${API_KEY:?set API_KEY (or GEMINI_API_KEY in .env)}"

echo "== region $REGION"
VPC=$(aws ec2 describe-vpcs --region "$REGION" --filters Name=isDefault,Values=true --query 'Vpcs[0].VpcId' --output text)
SUBNETS=$(aws ec2 describe-subnets --region "$REGION" --filters Name=vpc-id,Values="$VPC" Name=map-public-ip-on-launch,Values=true \
          --query 'Subnets[].SubnetId' --output text | tr '\t' ',')

echo "== ensuring CloudFormation deploy role"
bash deploy/bootstrap.sh >/dev/null

echo "== storing API key as SecureString $PARAM"
aws ssm put-parameter --region "$REGION" --name "$PARAM" --type SecureString --value "$API_KEY" --overwrite >/dev/null

STATUS=$(aws cloudformation describe-stacks --region "$REGION" --stack-name "$STACK" --query 'Stacks[0].StackStatus' --output text 2>/dev/null || true)
if [ "$STATUS" = "ROLLBACK_COMPLETE" ]; then  # a failed first create can only be deleted, not updated
  echo "== removing failed (empty) stack $STACK"
  aws cloudformation delete-stack --region "$REGION" --stack-name "$STACK"
  aws cloudformation wait stack-delete-complete --region "$REGION" --stack-name "$STACK"
fi

echo "== deploying stack $STACK"
aws cloudformation deploy --region "$REGION" --stack-name "$STACK" --template-file deploy/aws.yaml \
  --capabilities CAPABILITY_IAM --no-fail-on-empty-changeset \
  --role-arn "arn:aws:iam::$(aws sts get-caller-identity --query Account --output text):role/kbsync-cfn-deployer" \
  --parameter-overrides VpcId="$VPC" SubnetIds="$SUBNETS" ApiKeyParameterName="$PARAM"

REPO=$(aws cloudformation describe-stacks --region "$REGION" --stack-name "$STACK" \
       --query "Stacks[0].Outputs[?OutputKey=='RepositoryUri'].OutputValue" --output text)

echo "== building and pushing $REPO:latest"
# Throwaway Docker config: the short-lived ECR token never touches the OS credential store
# (also avoids Docker Desktop's Windows helper failing on long tokens).
export DOCKER_CONFIG="$(mktemp -d ./.docker.XXXX)"
trap 'rm -rf "$DOCKER_CONFIG"' EXIT
# Write the ECR auth directly (no `docker login`): a config that already holds auths makes Docker use
# this file instead of auto-selecting the OS credential helper.
AUTH=$(printf 'AWS:%s' "$(aws ecr get-login-password --region "$REGION")" | base64 | tr -d '\n')
printf '{"auths":{"%s":{"auth":"%s"}}}' "${REPO%%/*}" "$AUTH" > "$DOCKER_CONFIG/config.json"
unset AUTH
docker build --platform linux/amd64 -t "$REPO:latest" .
docker push "$REPO:latest"

aws cloudformation describe-stacks --region "$REGION" --stack-name "$STACK" --query 'Stacks[0].Outputs' --output table
