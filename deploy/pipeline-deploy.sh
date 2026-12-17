#!/usr/bin/env bash
# Deploy/update the CI/CD pipeline stack. Usage: bash deploy/pipeline-deploy.sh [--enable-pr-builds]
# Needs: AWS CLI (logged in), GitHub CLI (logged in), repo already pushed to GitHub.
set -euo pipefail
export MSYS_NO_PATHCONV=1
cd "$(dirname "$0")/.."
REGION="${AWS_REGION:-$(aws configure get region)}"
ACCT=$(aws sts get-caller-identity --query Account --output text)
PR=false; [ "${1:-}" = "--enable-pr-builds" ] && PR=true

REPO="${GITHUB_REPO:-$(gh repo view --json nameWithOwner -q .nameWithOwner)}"
ACTOR_ID="${GITHUB_ACTOR_ID:-$(gh api user -q .id)}"
VPC=$(aws ec2 describe-vpcs --region "$REGION" --filters Name=isDefault,Values=true --query 'Vpcs[0].VpcId' --output text)
SUBNETS=$(aws ec2 describe-subnets --region "$REGION" --filters Name=vpc-id,Values="$VPC" Name=map-public-ip-on-launch,Values=true \
          --query 'Subnets[].SubnetId' --output text | tr '\t' ',')

bash deploy/bootstrap.sh >/dev/null   # make sure the deploy role has the pipeline permissions
STATUS=$(aws cloudformation describe-stacks --region "$REGION" --stack-name kbsync-pipeline --query 'Stacks[0].StackStatus' --output text 2>/dev/null || true)
if [ "$STATUS" = "ROLLBACK_COMPLETE" ]; then  # a failed first create can only be deleted
  echo "== removing failed (empty) stack kbsync-pipeline"
  aws cloudformation delete-stack --region "$REGION" --stack-name kbsync-pipeline \
    --role-arn "arn:aws:iam::$ACCT:role/kbsync-cfn-deployer"
  aws cloudformation wait stack-delete-complete --region "$REGION" --stack-name kbsync-pipeline
fi
echo "== deploying kbsync-pipeline for $REPO (PR builds: $PR)"
aws cloudformation deploy --region "$REGION" --stack-name kbsync-pipeline --template-file deploy/pipeline.yaml \
  --capabilities CAPABILITY_IAM --no-fail-on-empty-changeset \
  --role-arn "arn:aws:iam::$ACCT:role/kbsync-cfn-deployer" \
  --parameter-overrides GitHubRepo="$REPO" GitHubActorId="$ACTOR_ID" VpcId="$VPC" SubnetIds="$SUBNETS" EnablePrBuilds="$PR"

CONN=$(aws cloudformation describe-stacks --region "$REGION" --stack-name kbsync-pipeline \
       --query "Stacks[0].Outputs[?OutputKey=='ConnectionArn'].OutputValue" --output text)
STATUS=$(aws codeconnections get-connection --region "$REGION" --connection-arn "$CONN" --query Connection.ConnectionStatus --output text)
echo "== GitHub connection: $STATUS"
[ "$STATUS" = "AVAILABLE" ] || echo "   Approve it: AWS Console > Developer Tools > Settings > Connections > kbsync-github > Update pending connection"
