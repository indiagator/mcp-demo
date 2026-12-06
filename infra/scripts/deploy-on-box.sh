#!/bin/bash
# Runs ON the instance (as root, via SSM Run Command). Pulls the image for one commit and
# (re)starts the stack. The caller has already updated /opt/mcp-demo to that commit.
#
#   deploy-on-box.sh [IMAGE_TAG]     # default: latest
#
# Prints MCP_URL=... on success.
set -euo pipefail

TAG="${1:-latest}"
cd /opt/mcp-demo

# Public name: the instance's current public IP, as an sslip.io hostname (it changes on every start).
IMDS_TOKEN=$(curl -fsS -X PUT http://169.254.169.254/latest/api/token -H 'X-aws-ec2-metadata-token-ttl-seconds: 60')
IP=$(curl -fsS -H "X-aws-ec2-metadata-token: $IMDS_TOKEN" http://169.254.169.254/latest/meta-data/public-ipv4)
REGION=$(curl -fsS -H "X-aws-ec2-metadata-token: $IMDS_TOKEN" http://169.254.169.254/latest/meta-data/placement/region)
MCP_HOST="${IP//./-}.sslip.io"

param() { aws ssm get-parameter --region "$REGION" --name "/mcp-demo/$1" --with-decryption --query Parameter.Value --output text; }

umask 077
cat > .env <<EOF
MCP_HOST=$MCP_HOST
CORE_IMAGE=ghcr.io/indiagator/mcp-demo-core:$TAG
ATLAS_REQUEST_STATE_KEY=$(param ATLAS_REQUEST_STATE_KEY)
ATLAS_CORE_TOKEN=$(param ATLAS_CORE_TOKEN)
EOF

docker compose -p mcp-demo pull --quiet core caddy redis
docker compose -p mcp-demo up -d --no-build --remove-orphans
docker image prune -f >/dev/null

# Wait until Caddy has a certificate and a replica answers (first start on a new IP takes ~10-30 s).
for _ in $(seq 1 45); do
  if curl -fsS --max-time 5 --resolve "$MCP_HOST:443:127.0.0.1" "https://$MCP_HOST/core/healthz" >/dev/null 2>&1; then
    echo "MCP_URL=https://$MCP_HOST/core/mcp"
    exit 0
  fi
  sleep 4
done
echo "core did not become healthy over HTTPS" >&2
docker compose -p mcp-demo ps >&2
docker compose -p mcp-demo logs --tail 30 caddy core >&2
exit 1
