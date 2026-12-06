#!/bin/bash
# One-time setup of everything the lab needs in AWS. Safe to re-run: each step skips what exists.
#
# Creates (all tagged Project=mcp-demo):
#   - SSM SecureString parameters /mcp-demo/ATLAS_REQUEST_STATE_KEY and /mcp-demo/ATLAS_CORE_TOKEN
#   - IAM role + instance profile mcp-demo-instance: SSM management + read /mcp-demo/* parameters only
#   - IAM role mcp-demo-github-deploy: assumable only by GitHub Actions on indiagator/mcp-demo master;
#     may run commands on the lab instance only, and read the core token for the smoke test
#   - Security group mcp-demo-sg: inbound 443 only (no SSH; shell access is SSM Session Manager)
# Then sets the GitHub secret AWS_DEPLOY_ROLE_ARN and variable DEPLOY_ENABLED. These are all free while unused.
# The EC2 instance itself is NOT created here: `make up` launches one per session, `make down` terminates it.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
# shellcheck source=infra/config.sh
source "$ROOT/infra/config.sh"

ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
TAGS="Key=Project,Value=${PROJECT}"
echo "account ${ACCOUNT}, region ${AWS_REGION}"

# ---- 1. Secrets -------------------------------------------------------------------------------
put_secret() {
  local name="${PARAM_PREFIX}/$1"
  if aws ssm get-parameter --name "$name" >/dev/null 2>&1; then
    echo "param   $name exists"
  else
    aws ssm put-parameter --name "$name" --type SecureString --value "$2" --tags "$TAGS" >/dev/null
    echo "param   $name created"
  fi
}
put_secret ATLAS_REQUEST_STATE_KEY "$(openssl rand -hex 32)"
put_secret ATLAS_CORE_TOKEN "$(openssl rand -base64 36 | tr -d '/+=' | cut -c1-43)"

# ---- 2. Instance role ---------------------------------------------------------------------------
if ! aws iam get-role --role-name "$INSTANCE_ROLE" >/dev/null 2>&1; then
  aws iam create-role --role-name "$INSTANCE_ROLE" --tags "$TAGS" \
    --assume-role-policy-document '{"Version":"2012-10-17","Statement":[{"Effect":"Allow",
      "Principal":{"Service":"ec2.amazonaws.com"},"Action":"sts:AssumeRole"}]}' >/dev/null
  aws iam attach-role-policy --role-name "$INSTANCE_ROLE" \
    --policy-arn arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore
  echo "role    $INSTANCE_ROLE created"
else
  echo "role    $INSTANCE_ROLE exists"
fi
aws iam put-role-policy --role-name "$INSTANCE_ROLE" --policy-name read-lab-params --policy-document "{
  \"Version\":\"2012-10-17\",\"Statement\":[{\"Effect\":\"Allow\",\"Action\":[\"ssm:GetParameter\"],
  \"Resource\":\"arn:aws:ssm:${AWS_REGION}:${ACCOUNT}:parameter${PARAM_PREFIX}/*\"}]}"

if ! aws iam get-instance-profile --instance-profile-name "$INSTANCE_ROLE" >/dev/null 2>&1; then
  aws iam create-instance-profile --instance-profile-name "$INSTANCE_ROLE" --tags "$TAGS" >/dev/null
  aws iam add-role-to-instance-profile --instance-profile-name "$INSTANCE_ROLE" --role-name "$INSTANCE_ROLE"
  echo "profile $INSTANCE_ROLE created (waiting for IAM to propagate)"
  sleep 15
fi

# ---- 3. GitHub Actions deploy role --------------------------------------------------------------
OIDC_ARN="arn:aws:iam::${ACCOUNT}:oidc-provider/token.actions.githubusercontent.com"
aws iam get-open-id-connect-provider --open-id-connect-provider-arn "$OIDC_ARN" >/dev/null \
  || { echo "GitHub OIDC provider missing in this account" >&2; exit 1; }
# GitHub may issue immutable subjects (repo:owner@ID/repo@ID:...), which survive renames and cannot be
# claimed by a re-created repo of the same name. Ask GitHub which prefix this repo uses.
SUB_PREFIX=$(gh api "repos/${GITHUB_REPO}/actions/oidc/customization/sub" --jq '.sub_claim_prefix // empty' 2>/dev/null || true)
SUB_PREFIX=${SUB_PREFIX:-repo:${GITHUB_REPO}}
TRUST="{\"Version\":\"2012-10-17\",\"Statement\":[{\"Effect\":\"Allow\",
  \"Principal\":{\"Federated\":\"${OIDC_ARN}\"},\"Action\":\"sts:AssumeRoleWithWebIdentity\",
  \"Condition\":{\"StringEquals\":{\"token.actions.githubusercontent.com:aud\":\"sts.amazonaws.com\",
  \"token.actions.githubusercontent.com:sub\":\"${SUB_PREFIX}:ref:refs/heads/master\"}}}]}"
if ! aws iam get-role --role-name "$DEPLOY_ROLE" >/dev/null 2>&1; then
  aws iam create-role --role-name "$DEPLOY_ROLE" --tags "$TAGS" --assume-role-policy-document "$TRUST" \
    --max-session-duration 3600 >/dev/null
  echo "role    $DEPLOY_ROLE created"
else
  aws iam update-assume-role-policy --role-name "$DEPLOY_ROLE" --policy-document "$TRUST"
  echo "role    $DEPLOY_ROLE exists (trust policy refreshed)"
fi
aws iam put-role-policy --role-name "$DEPLOY_ROLE" --policy-name deploy-lab --policy-document "{
  \"Version\":\"2012-10-17\",\"Statement\":[
   {\"Effect\":\"Allow\",\"Action\":\"ec2:DescribeInstances\",\"Resource\":\"*\"},
   {\"Effect\":\"Allow\",\"Action\":\"ssm:SendCommand\",
    \"Resource\":\"arn:aws:ec2:${AWS_REGION}:${ACCOUNT}:instance/*\",
    \"Condition\":{\"StringEquals\":{\"aws:ResourceTag/Project\":\"${PROJECT}\"}}},
   {\"Effect\":\"Allow\",\"Action\":\"ssm:SendCommand\",
    \"Resource\":\"arn:aws:ssm:${AWS_REGION}::document/AWS-RunShellScript\"},
   {\"Effect\":\"Allow\",\"Action\":\"ssm:GetCommandInvocation\",\"Resource\":\"*\"},
   {\"Effect\":\"Allow\",\"Action\":\"ssm:GetParameter\",
    \"Resource\":\"arn:aws:ssm:${AWS_REGION}:${ACCOUNT}:parameter${PARAM_PREFIX}/ATLAS_CORE_TOKEN\"}]}"

# ---- 4. Security group --------------------------------------------------------------------------
VPC=$(aws ec2 describe-vpcs --filters Name=is-default,Values=true --query 'Vpcs[0].VpcId' --output text)
SG=$(aws ec2 describe-security-groups --filters "Name=group-name,Values=${SECURITY_GROUP}" "Name=vpc-id,Values=${VPC}" \
  --query 'SecurityGroups[0].GroupId' --output text)
if [ "$SG" = "None" ]; then
  SG=$(aws ec2 create-security-group --group-name "$SECURITY_GROUP" --vpc-id "$VPC" \
    --description "mcp-demo lab: HTTPS only" \
    --tag-specifications "ResourceType=security-group,Tags=[{$TAGS}]" --query GroupId --output text)
  aws ec2 authorize-security-group-ingress --group-id "$SG" \
    --ip-permissions 'IpProtocol=tcp,FromPort=443,ToPort=443,IpRanges=[{CidrIp=0.0.0.0/0,Description=MCP over HTTPS}]' >/dev/null
  echo "sg      $SG created (443 only)"
else
  echo "sg      $SG exists"
fi

# ---- 5. Tell GitHub Actions which role to assume -----------------------------------------------
# A secret, not a variable: the ARN holds the account ID, and secrets are masked in (public) logs.
if command -v gh >/dev/null; then
  gh secret set AWS_DEPLOY_ROLE_ARN --repo "$GITHUB_REPO" --body "arn:aws:iam::${ACCOUNT}:role/${DEPLOY_ROLE}"
  gh variable set DEPLOY_ENABLED --repo "$GITHUB_REPO" --body true
  gh variable delete AWS_DEPLOY_ROLE_ARN --repo "$GITHUB_REPO" >/dev/null 2>&1 || true
  echo "github  secret AWS_DEPLOY_ROLE_ARN + variable DEPLOY_ENABLED set"
fi

echo "done. Start a session with: make up"
