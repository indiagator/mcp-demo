# Shared settings for the infra scripts. Sourced, not executed.

export AWS_REGION="${AWS_REGION:-ap-south-1}"
export AWS_DEFAULT_REGION="$AWS_REGION"

PROJECT="mcp-demo"
GITHUB_REPO="indiagator/mcp-demo"
INSTANCE_NAME="mcp-demo-lab"
INSTANCE_TYPE="t4g.micro"          # arm64, 2 vCPU burst, 1 GB RAM (+1 GB swap)
ROOT_VOLUME_GB=8
AMI_PARAM="/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-arm64"

PARAM_PREFIX="/${PROJECT}"         # SSM Parameter Store: secrets for the box and for CI
INSTANCE_ROLE="${PROJECT}-instance"
DEPLOY_ROLE="${PROJECT}-github-deploy"
SECURITY_GROUP="${PROJECT}-sg"
REPO_DIR="/opt/${PROJECT}"         # checkout on the instance

# Find the lab instance, if one is up. Prints the id or nothing.
lab_instance_id() {
  aws ec2 describe-instances \
    --filters "Name=tag:Project,Values=${PROJECT}" "Name=instance-state-name,Values=pending,running" \
    --query 'Reservations[].Instances[].InstanceId | [0]' --output text | grep -v '^None$' || true
}
