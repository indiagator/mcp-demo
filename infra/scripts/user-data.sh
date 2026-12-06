#!/bin/bash
# EC2 user data: every lab instance is new, so this runs at the start of every session.
# Installs Docker + Compose, adds swap, clones the repo.
set -euxo pipefail

# Safety net against a forgotten `make down`: power off after 8 hours. The instance is launched
# with shutdown behaviour "terminate", so this deletes it and its volume.
shutdown -h +480 "mcp-demo lab: 8 h limit reached"

dnf install -y docker git
systemctl enable --now docker

mkdir -p /usr/local/lib/docker/cli-plugins
curl -fsSL -o /usr/local/lib/docker/cli-plugins/docker-compose \
  https://github.com/docker/compose/releases/latest/download/docker-compose-linux-aarch64
chmod +x /usr/local/lib/docker/cli-plugins/docker-compose

# 1 GB swap: the t4g.micro has 1 GB RAM.
if [ ! -f /swapfile ]; then
  dd if=/dev/zero of=/swapfile bs=1M count=1024
  chmod 600 /swapfile
  mkswap /swapfile
  echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi
swapon -a

git clone https://github.com/indiagator/mcp-demo.git /opt/mcp-demo
