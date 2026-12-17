#!/usr/bin/env bash
# Trigger one run immediately (same settings as the schedule) and print the task ARN.
set -euo pipefail
export MSYS_NO_PATHCONV=1  # Git Bash on Windows: do not rewrite /kbsync/... into a file path
REGION="${AWS_REGION:-$(aws configure get region)}"
out() { aws cloudformation describe-stacks --region "$REGION" --stack-name kbsync --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text; }
VPC=$(aws ec2 describe-vpcs --region "$REGION" --filters Name=isDefault,Values=true --query 'Vpcs[0].VpcId' --output text)
SUBNETS=$(aws ec2 describe-subnets --region "$REGION" --filters Name=vpc-id,Values="$VPC" Name=map-public-ip-on-launch,Values=true --query 'Subnets[].SubnetId' --output text | tr '\t' ',')
aws ecs run-task --region "$REGION" --cluster kbsync --launch-type FARGATE --task-definition "$(out TaskDefinitionArn)" \
  --network-configuration "awsvpcConfiguration={subnets=[$SUBNETS],securityGroups=[$(out SecurityGroupId)],assignPublicIp=ENABLED}" \
  --query 'tasks[0].taskArn' --output text
