#!/usr/bin/env bash
# Post-deploy smoke test: run the freshly deployed task once and require exit code 0.
set -euo pipefail
out() { aws cloudformation describe-stacks --stack-name kbsync --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text; }
TASKDEF=$(out TaskDefinitionArn)
SG=$(out SecurityGroupId)
echo "running $TASKDEF"
TASK=$(aws ecs run-task --cluster kbsync --launch-type FARGATE --task-definition "$TASKDEF" \
  --network-configuration "awsvpcConfiguration={subnets=[$SUBNETS],securityGroups=[$SG],assignPublicIp=ENABLED}" \
  --query 'tasks[0].taskArn' --output text)
echo "started $TASK"
aws ecs wait tasks-stopped --cluster kbsync --tasks "$TASK"
CODE=$(aws ecs describe-tasks --cluster kbsync --tasks "$TASK" --query 'tasks[0].containers[0].exitCode' --output text)
echo "task exit code: $CODE"
test "$CODE" = "0"
