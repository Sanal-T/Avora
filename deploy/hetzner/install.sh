#!/usr/bin/env bash
# First use only, on a new Ubuntu 24.04 x86-64 machine.
set -euo pipefail
source /etc/os-release
[[ $EUID = 0 && $ID = ubuntu && $VERSION_ID = 24.04 && $(uname -m) = x86_64 ]]
cd /opt/interext/AVORA/deploy/hetzner
[[ ! -e .env && ! -e data ]]
if id interext-staff >/dev/null 2>&1; then exit 1; fi
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y ca-certificates curl python3
if ! docker compose version >/dev/null 2>&1; then
    install -m 0755 -d /etc/apt/keyrings
    curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
    chmod 0644 /etc/apt/keyrings/docker.asc
    printf '%s\n' "deb [arch=amd64 signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu noble stable" > /etc/apt/sources.list.d/docker.list
    apt-get update
    apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
fi
systemctl enable --now docker
useradd --create-home --shell /usr/sbin/nologin interext-staff
install -d -m 0700 -o interext-staff -g interext-staff /home/interext-staff/.ssh
install -m 0600 -o interext-staff -g interext-staff /dev/null /home/interext-staff/.ssh/authorized_keys
cp -p /etc/ssh/sshd_config /opt/interext/sshd_config.original
cat >>/etc/ssh/sshd_config <<'SSH'


Match User interext-staff
    AuthenticationMethods publickey
    AllowTcpForwarding local
    PermitOpen 127.0.0.1:5173 127.0.0.1:5050 127.0.0.1:7000
    AllowStreamLocalForwarding no
    AllowAgentForwarding no
    X11Forwarding no
    PermitTTY no
    MaxSessions 0
SSH
if ! sshd -t; then
    cp -p /opt/interext/sshd_config.original /etc/ssh/sshd_config
    exit 1
fi
systemctl reload ssh
python3 bootstrap.py prepare
