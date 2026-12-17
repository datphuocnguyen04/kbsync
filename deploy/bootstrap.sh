#!/usr/bin/env bash
# One-time: create the role CloudFormation uses to deploy the kbsync stack (idempotent).
# Needed because this AWS project doesn't let CloudFormation act with the caller's own session.
set -euo pipefail
export MSYS_NO_PATHCONV=1
REGION="${AWS_REGION:-$(aws configure get region)}"
ACCT=$(aws sts get-caller-identity --query Account --output text)
ROLE=kbsync-cfn-deployer
TMP=$(mktemp -d ./.bootstrap.XXXX)  # relative path: works for Windows aws.exe and Linux alike

cat > "$TMP/trust.json" <<JSON
{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"cloudformation.amazonaws.com"},
 "Action":"sts:AssumeRole","Condition":{"StringEquals":{"aws:SourceAccount":"$ACCT"}}}]}
JSON

cat > "$TMP/policy.json" <<JSON
{"Version":"2012-10-17","Statement":[
 {"Sid":"Ecr","Effect":"Allow","Action":["ecr:CreateRepository","ecr:DeleteRepository","ecr:DescribeRepositories",
   "ecr:PutLifecyclePolicy","ecr:GetLifecyclePolicy","ecr:DeleteLifecyclePolicy","ecr:PutImageScanningConfiguration",
   "ecr:TagResource","ecr:UntagResource","ecr:ListTagsForResource"],
  "Resource":"arn:aws:ecr:$REGION:$ACCT:repository/kbsync"},
 {"Sid":"S3","Effect":"Allow","Action":["s3:CreateBucket","s3:DeleteBucket","s3:ListBucket","s3:GetBucket*","s3:PutBucket*",
   "s3:PutEncryptionConfiguration","s3:GetEncryptionConfiguration","s3:PutBucketOwnershipControls","s3:GetBucketOwnershipControls"],
  "Resource":"arn:aws:s3:::kbsync-*"},
 {"Sid":"Logs","Effect":"Allow","Action":["logs:CreateLogGroup","logs:DeleteLogGroup","logs:PutRetentionPolicy",
   "logs:DeleteRetentionPolicy","logs:TagResource","logs:UntagResource","logs:ListTagsForResource"],
  "Resource":"arn:aws:logs:$REGION:$ACCT:log-group:/kbsync/*"},
 {"Sid":"LogsDescribe","Effect":"Allow","Action":"logs:DescribeLogGroups","Resource":"*"},
 {"Sid":"EcsCluster","Effect":"Allow","Action":["ecs:CreateCluster","ecs:DeleteCluster","ecs:DescribeClusters",
   "ecs:PutClusterCapacityProviders","ecs:UpdateCluster","ecs:TagResource","ecs:UntagResource"],
  "Resource":"arn:aws:ecs:$REGION:$ACCT:cluster/kbsync"},
 {"Sid":"EcsTaskDefNoResourceScope","Effect":"Allow","Action":["ecs:RegisterTaskDefinition","ecs:DeregisterTaskDefinition",
   "ecs:DescribeTaskDefinition","ecs:TagResource"],"Resource":"*"},
 {"Sid":"Ec2SecurityGroupNoResourceScope","Effect":"Allow","Action":["ec2:CreateSecurityGroup","ec2:DeleteSecurityGroup",
   "ec2:DescribeSecurityGroups","ec2:AuthorizeSecurityGroupEgress","ec2:RevokeSecurityGroupEgress","ec2:CreateTags","ec2:DescribeVpcs"],
  "Resource":"*"},
 {"Sid":"IamKbsyncRolesOnly","Effect":"Allow","Action":["iam:CreateRole","iam:DeleteRole","iam:GetRole","iam:TagRole","iam:UntagRole",
   "iam:PutRolePolicy","iam:DeleteRolePolicy","iam:GetRolePolicy","iam:ListRolePolicies","iam:ListAttachedRolePolicies",
   "iam:UpdateAssumeRolePolicy","iam:PassRole"],
  "Resource":"arn:aws:iam::$ACCT:role/kbsync-*"},
 {"Sid":"IamAttachOnlyEcsExecutionPolicy","Effect":"Allow","Action":["iam:AttachRolePolicy","iam:DetachRolePolicy"],
  "Resource":"arn:aws:iam::$ACCT:role/kbsync-*",
  "Condition":{"ArnEquals":{"iam:PolicyARN":"arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy"}}},
 {"Sid":"Scheduler","Effect":"Allow","Action":["scheduler:CreateSchedule","scheduler:UpdateSchedule","scheduler:DeleteSchedule",
   "scheduler:GetSchedule"],"Resource":"arn:aws:scheduler:$REGION:$ACCT:schedule/default/kbsync-*"},
 {"Sid":"PipelineStack","Effect":"Allow","Action":["codepipeline:CreatePipeline","codepipeline:UpdatePipeline",
   "codepipeline:DeletePipeline","codepipeline:GetPipeline","codepipeline:GetPipelineState","codepipeline:TagResource",
   "codepipeline:UntagResource","codepipeline:ListTagsForResource"],
  "Resource":"arn:aws:codepipeline:$REGION:$ACCT:kbsync-*"},
 {"Sid":"CodeBuildProjects","Effect":"Allow","Action":["codebuild:CreateProject","codebuild:UpdateProject",
   "codebuild:DeleteProject","codebuild:BatchGetProjects","codebuild:CreateWebhook","codebuild:UpdateWebhook",
   "codebuild:DeleteWebhook"],"Resource":"arn:aws:codebuild:$REGION:$ACCT:project/kbsync-*"},
 {"Sid":"CodeConnectionsNoNameScope","Effect":"Allow","Action":["codeconnections:CreateConnection",
   "codeconnections:DeleteConnection","codeconnections:GetConnection","codeconnections:TagResource",
   "codeconnections:ListTagsForResource","codeconnections:UseConnection","codeconnections:PassConnection",
   "codeconnections:GetConnectionToken","codestar-connections:PassConnection","codestar-connections:UseConnection",
   "codestar-connections:GetConnection","codestar-connections:GetConnectionToken"],"Resource":"arn:aws:codeconnections:$REGION:$ACCT:*"},
 {"Sid":"PipelineLogs","Effect":"Allow","Action":["logs:CreateLogGroup","logs:DeleteLogGroup","logs:PutRetentionPolicy",
   "logs:DeleteRetentionPolicy","logs:TagResource","logs:UntagResource","logs:ListTagsForResource"],
  "Resource":"arn:aws:logs:$REGION:$ACCT:log-group:/aws/codebuild/kbsync-*"},
 {"Sid":"ArtifactBucketLifecycle","Effect":"Allow","Action":["s3:PutLifecycleConfiguration","s3:GetLifecycleConfiguration"],
  "Resource":"arn:aws:s3:::kbsync-*"}
]}
JSON

if aws iam get-role --role-name "$ROLE" >/dev/null 2>&1; then
  aws iam update-assume-role-policy --role-name "$ROLE" --policy-document "file://$TMP/trust.json"
else
  aws iam create-role --role-name "$ROLE" --assume-role-policy-document "file://$TMP/trust.json" \
    --description "CloudFormation deploys the kbsync stack with this role" >/dev/null
fi
aws iam put-role-policy --role-name "$ROLE" --policy-name kbsync-stack --policy-document "file://$TMP/policy.json"
rm -rf "$TMP"
# First ECS use in an account: ECS needs its AWS-managed service-linked role.
aws iam get-role --role-name AWSServiceRoleForECS >/dev/null 2>&1 || \
  aws iam create-service-linked-role --aws-service-name ecs.amazonaws.com >/dev/null
aws iam get-role --role-name "$ROLE" --query Role.Arn --output text
