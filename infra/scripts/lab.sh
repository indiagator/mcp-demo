#!/bin/bash
# Day-to-day lab control, run from your machine or from CI (needs AWS credentials).
#
#   lab.sh up             launch a fresh instance, deploy latest, smoke-test, register with Claude Code
#   lab.sh down           terminate the instance; its EBS volume is deleted with it (nothing left to bill)
#   lab.sh deploy [TAG]   deploy an image tag (default latest) if an instance is up; no-op otherwise
#   lab.sh smoke          run clients/smoke.py against the live server
#   lab.sh status | url
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
# shellcheck source=infra/config.sh
source "$ROOT/infra/config.sh"

die() { echo "error: $*" >&2; exit 1; }

instance() {
  local id; id=$(lab_instance_id)
  [ -n "$id" ] || die "no lab instance is up (run: make up)"
  echo "$id"
}

# Launch a new lab instance. Uses what provision.sh created: instance profile + security group.
launch() {
  local ami sg
  ami=$(aws ssm get-parameter --name "$AMI_PARAM" --query Parameter.Value --output text)
  sg=$(aws ec2 describe-security-groups --filters "Name=group-name,Values=${SECURITY_GROUP}" \
    --query 'SecurityGroups[0].GroupId' --output text)
  [ "$sg" != None ] || die "security group ${SECURITY_GROUP} missing: run 'make provision' first"
  aws ec2 run-instances --image-id "$ami" --instance-type "$INSTANCE_TYPE" \
    --iam-instance-profile "Name=${INSTANCE_ROLE}" --security-group-ids "$sg" \
    --metadata-options HttpTokens=required,HttpEndpoint=enabled,HttpPutResponseHopLimit=1 \
    --credit-specification CpuCredits=standard \
    --block-device-mappings "DeviceName=/dev/xvda,Ebs={VolumeSize=${ROOT_VOLUME_GB},VolumeType=gp3,Encrypted=true,DeleteOnTermination=true}" \
    --instance-initiated-shutdown-behavior terminate \
    --user-data "file://${ROOT}/infra/scripts/user-data.sh" \
    --tag-specifications "ResourceType=instance,Tags=[{Key=Project,Value=${PROJECT}},{Key=Name,Value=${INSTANCE_NAME}}]" \
                         "ResourceType=volume,Tags=[{Key=Project,Value=${PROJECT}}]" \
    --query 'Instances[0].InstanceId' --output text
}

state() { aws ec2 describe-instances --instance-ids "$1" --query 'Reservations[0].Instances[0].State.Name' --output text; }

public_url() {
  local ip; ip=$(aws ec2 describe-instances --instance-ids "$1" \
    --query 'Reservations[0].Instances[0].PublicIpAddress' --output text)
  [ "$ip" != "None" ] || die "instance has no public IP (is it running?)"
  echo "https://${ip//./-}.sslip.io"
}

token() {
  aws ssm get-parameter --name "${PARAM_PREFIX}/ATLAS_CORE_TOKEN" --with-decryption \
    --query Parameter.Value --output text
}

wait_for_ssm() {
  echo "waiting for SSM agent on $1 ..."
  for _ in $(seq 1 60); do
    [ "$(aws ssm describe-instance-information --filters "Key=InstanceIds,Values=$1" \
          --query 'InstanceInformationList[0].PingStatus' --output text)" = "Online" ] && return 0
    sleep 5
  done
  die "SSM agent did not come online"
}

# Run shell commands on the instance via SSM; stream nothing, print output at the end.
run_on_box() {
  local id=$1 script=$2 cmd status
  cmd=$(aws ssm send-command --instance-ids "$id" --document-name AWS-RunShellScript \
    --comment "${PROJECT} deploy" --timeout-seconds 600 \
    --parameters "$(jq -cn --arg s "$script" '{commands: [$s], executionTimeout: ["600"]}')" \
    --query Command.CommandId --output text)
  for _ in $(seq 1 120); do
    status=$(aws ssm get-command-invocation --command-id "$cmd" --instance-id "$id" \
      --query Status --output text 2>/dev/null || echo Pending)
    case "$status" in Pending|InProgress|Delayed) sleep 5 ;; *) break ;; esac
  done
  aws ssm get-command-invocation --command-id "$cmd" --instance-id "$id" \
    --query '[StandardOutputContent, StandardErrorContent]' --output text
  [ "$status" = "Success" ] || die "remote command $cmd ended with status $status"
}

deploy() {
  local id=$1 tag=${2:-latest} ref
  # Check out the same commit as the image when deploying a sha; master for "latest".
  ref=$([ "$tag" = latest ] && echo origin/master || echo "$tag")
  # cloud-init: on the very first boot, wait for user-data (Docker install, clone) to finish.
  run_on_box "$id" "set -e; cloud-init status --wait >/dev/null || true; cd ${REPO_DIR}; git fetch -q origin master; git reset -q --hard ${ref}; \
bash infra/scripts/deploy-on-box.sh ${tag}"
}

smoke() {
  local id=$1
  MCP_BASE_URL=$(public_url "$id") ATLAS_CORE_TOKEN=$(token) uv run -q "$ROOT/clients/smoke.py"
}

register_with_claude() {
  command -v claude >/dev/null || return 0
  local url; url="$(public_url "$1")/core/mcp"
  claude mcp remove atlas-core >/dev/null 2>&1 || true
  claude mcp add --transport http atlas-core "$url" --header "Authorization: Bearer $(token)" >/dev/null
  echo "registered with Claude Code as 'atlas-core' -> $url"
}

cmd=${1:-status}
case "$cmd" in
  up)
    id=$(lab_instance_id)
    if [ -z "$id" ]; then
      id=$(launch)
      echo "launched $id ($INSTANCE_TYPE); first boot installs Docker, ~2-3 min ..."
    else
      echo "reusing running instance $id"
    fi
    aws ec2 wait instance-running --instance-ids "$id"
    wait_for_ssm "$id"
    deploy "$id" latest
    smoke "$id"
    register_with_claude "$id"
    echo "lab is up: $(public_url "$id")/core/mcp   (run 'make down' when you finish)"
    ;;
  down)
    id=$(lab_instance_id)
    [ -n "$id" ] || { echo "no lab instance is up."; exit 0; }
    echo "terminating $id (its volume is deleted with it) ..."
    aws ec2 terminate-instances --instance-ids "$id" >/dev/null
    aws ec2 wait instance-terminated --instance-ids "$id"
    claude mcp remove atlas-core >/dev/null 2>&1 || true
    echo "terminated. Nothing is running or billed until the next 'make up'."
    ;;
  deploy)
    id=$(lab_instance_id)
    if [ -z "$id" ]; then
      echo "no lab instance is up: skipping deploy (the next 'make up' deploys latest)"
      exit 0
    fi
    deploy "$id" "${2:-latest}"
    ;;
  smoke)  smoke "$(instance)" ;;
  url)    echo "$(public_url "$(instance)")/core/mcp" ;;
  status)
    id=$(lab_instance_id)
    if [ -z "$id" ]; then echo "down (no instance)"; else echo "$id $(state "$id") $(public_url "$id")"; fi
    ;;
  *) die "unknown command: $cmd (up|down|deploy|smoke|url|status)" ;;
esac
