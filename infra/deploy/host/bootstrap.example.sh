#!/usr/bin/env bash
# BRAIN NEXUS host bootstrap TEMPLATE for Ubuntu Server 24.04 LTS. PREPARED, NEVER EXECUTED BY THE PROJECT.
# Production HOLD. Plan: docs/operations/VPS_DEPLOYMENT_PLAN.md §5, §6, §11.
#
# Purpose: first-boot hardening of a freshly purchased VPS (any role: core | data | media | staging | watchdog):
# non-root admin user with SSH keys only, root and password login disabled, ufw default-deny, unattended security
# upgrades, time sync, Docker Engine from Docker's official apt repository at a PINNED version, Docker daemon
# defaults, and the /etc/brain-nexus layout for the out-of-repository config and secret files.
#
# It does NOT: create accounts at any provider, buy anything, deploy the application, write any secret, or open the
# database or Temporal to the network. Review a copy, fill every placeholder, then run it as root on the new host:
#   sudo BN_BOOTSTRAP_CONFIRM=I-HAVE-WRITTEN-AUTHORIZATION ADMIN_USER=... ADMIN_SSH_PUBKEY_FILE=... \
#        ADMIN_CIDR=... HOST_ROLE=... DOCKER_VERSION=... bash bootstrap.sh
# Keep an existing root SSH session open until you have verified a new login as ADMIN_USER.
set -euo pipefail

die() { echo "bootstrap: $*" >&2; exit 1; }

# ---- guards -------------------------------------------------------------------------------------------------------
[ "${BN_BOOTSTRAP_CONFIRM:-}" = "I-HAVE-WRITTEN-AUTHORIZATION" ] \
  || die "refused: set BN_BOOTSTRAP_CONFIRM=I-HAVE-WRITTEN-AUTHORIZATION after the owner authorized this host (D-0)"
[ "$(id -u)" -eq 0 ] || die "run as root"
. /etc/os-release
[ "${ID:-}" = ubuntu ] && [ "${VERSION_ID:-}" = "24.04" ] || die "expected Ubuntu 24.04 LTS (spec SV01-SV03), found ${PRETTY_NAME:-unknown}"

: "${ADMIN_USER:?non-root admin login name}"
: "${ADMIN_SSH_PUBKEY_FILE:?path to the SSH PUBLIC key file of the admin (never a private key)}"
: "${ADMIN_CIDR:?CIDR allowed to reach SSH, e.g. the office IP /32 or the WireGuard subnet}"
: "${HOST_ROLE:?core|data|media|staging|watchdog}"
# Exact apt version string from `apt-cache madison docker-ce` on a test host; part of the T01 lock (D-10).
: "${DOCKER_VERSION:?pinned docker-ce version string, e.g. 5:<x.y.z>-1~ubuntu.24.04~noble}"
WIREGUARD_PORT="${WIREGUARD_PORT:-51820}"
WIREGUARD_PEER_CIDR="${WIREGUARD_PEER_CIDR:-}"   # mesh peers' public addresses/CIDR (UDP); empty = no WireGuard rule

case "$HOST_ROLE" in core|data|media|staging|watchdog) ;; *) die "HOST_ROLE must be core|data|media|staging|watchdog" ;; esac
case "$ADMIN_USER" in root|""|*[!a-z0-9_-]*) die "ADMIN_USER must be a lowercase non-root name" ;; esac
[ -s "$ADMIN_SSH_PUBKEY_FILE" ] || die "ADMIN_SSH_PUBKEY_FILE is empty or missing"
grep -q "PRIVATE KEY" "$ADMIN_SSH_PUBKEY_FILE" && die "ADMIN_SSH_PUBKEY_FILE contains a PRIVATE key; use the .pub file"
case "$ADMIN_CIDR" in 0.0.0.0/0|::/0) die "ADMIN_CIDR must not be the whole internet" ;; esac

export DEBIAN_FRONTEND=noninteractive

# ---- base packages and security updates -------------------------------------------------------------------------------
apt-get update
apt-get -y upgrade
apt-get -y install ca-certificates curl gnupg ufw unattended-upgrades apt-listchanges chrony wireguard-tools age rclone

# Unattended upgrades: security pocket only (Ubuntu default origins); no automatic reboot (reboots are scheduled).
cat >/etc/apt/apt.conf.d/20auto-upgrades <<'EOF'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
APT::Periodic::AutocleanInterval "7";
EOF
cat >/etc/apt/apt.conf.d/52brain-nexus-unattended <<'EOF'
Unattended-Upgrade::Automatic-Reboot "false";
Unattended-Upgrade::Remove-Unused-Dependencies "true";
// Docker packages are pinned (below); never upgrade them unattended.
Unattended-Upgrade::Package-Blacklist { "docker-ce"; "docker-ce-cli"; "containerd.io"; "docker-compose-plugin"; };
EOF
systemctl enable --now chrony unattended-upgrades

# ---- admin user, SSH keys only ------------------------------------------------------------------------------------------
if ! id "$ADMIN_USER" >/dev/null 2>&1; then
  adduser --disabled-password --gecos "" "$ADMIN_USER"
fi
usermod -aG sudo "$ADMIN_USER"
install -d -m 0700 -o "$ADMIN_USER" -g "$ADMIN_USER" "/home/$ADMIN_USER/.ssh"
install -m 0600 -o "$ADMIN_USER" -g "$ADMIN_USER" "$ADMIN_SSH_PUBKEY_FILE" "/home/$ADMIN_USER/.ssh/authorized_keys"

cat >/etc/ssh/sshd_config.d/10-brain-nexus.conf <<EOF
PermitRootLogin no
PasswordAuthentication no
KbdInteractiveAuthentication no
PubkeyAuthentication yes
AuthenticationMethods publickey
AllowUsers ${ADMIN_USER}
X11Forwarding no
AllowAgentForwarding no
MaxAuthTries 3
LoginGraceTime 30
EOF
# Ubuntu 24.04 starts ssh on demand: without an open session neither this folder nor the running service exists
install -d -m 0755 /run/sshd
sshd -t
systemctl reload-or-restart ssh

# ---- firewall: default deny inbound -----------------------------------------------------------------------------------
ufw --force reset
ufw default deny incoming
ufw default allow outgoing
ufw allow from "$ADMIN_CIDR" to any port 22 proto tcp comment "admin SSH"
if [ -n "$WIREGUARD_PEER_CIDR" ]; then
  ufw allow from "$WIREGUARD_PEER_CIDR" to any port "$WIREGUARD_PORT" proto udp comment "WireGuard mesh"
fi
case "$HOST_ROLE" in
  core|staging)
    # Public ingress only on the TLS proxy host. 80 is for the ACME HTTP-01 challenge and the HTTPS redirect.
    ufw allow 80/tcp comment "ACME + redirect"
    ufw allow 443/tcp comment "HTTPS ingress" ;;
esac
# Private services (PostgreSQL 5432, Temporal 7233, exporters, Loki) are reached ONLY over wg0/VPC; add explicit
# rules per peer after the mesh exists, e.g.:  ufw allow in on wg0 to any port 9100 proto tcp
# Note: Docker-published ports bypass ufw's INPUT chain. The templates publish only on 127.0.0.1 or the private
# mesh address (infra/deploy/compose.yml, infra/deploy/monitoring/compose.monitoring.yml); keep it that way, and
# mirror these rules in the provider's cloud firewall.
ufw --force enable

# ---- Docker Engine from Docker's official repository, pinned --------------------------------------------------------
install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
chmod a+r /etc/apt/keyrings/docker.asc
# Verify the key fingerprint against https://docs.docker.com/engine/install/ubuntu/ before trusting it.
: "${DOCKER_GPG_FINGERPRINT:?expected Docker apt key fingerprint (copy from docs.docker.com, no spaces)}"
actual_fpr="$(gpg --show-keys --with-colons /etc/apt/keyrings/docker.asc | awk -F: '/^fpr:/{print $10; exit}')"
[ "$actual_fpr" = "$DOCKER_GPG_FINGERPRINT" ] || die "Docker apt key fingerprint mismatch ($actual_fpr)"
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu ${VERSION_CODENAME} stable" \
  >/etc/apt/sources.list.d/docker.list
apt-get update
apt-get -y install "docker-ce=${DOCKER_VERSION}" "docker-ce-cli=${DOCKER_VERSION}" containerd.io docker-compose-plugin
apt-mark hold docker-ce docker-ce-cli containerd.io docker-compose-plugin

install -d -m 0755 /etc/docker
cat >/etc/docker/daemon.json <<'EOF'
{
  "log-driver": "local",
  "log-opts": { "max-size": "20m", "max-file": "5" },
  "live-restore": true,
  "no-new-privileges": true,
  "userland-proxy": false,
  "icc": false
}
EOF
systemctl enable docker
systemctl restart docker
# The admin user is NOT added to the docker group (docker group = root). Use sudo for docker commands.

# ---- configuration layout outside the repository ---------------------------------------------------------------------
install -d -m 0750 /etc/brain-nexus
install -d -m 0700 /etc/brain-nexus/secrets          # written only by the secret manager (D-5), files mode 0600
install -d -m 0750 /etc/brain-nexus/monitoring       # reviewed copies of infra/deploy/monitoring/*.example
install -d -m 0750 /var/backups/brain-nexus          # local backup staging (backup.example.sh); off-host copy is mandatory
install -d -m 0755 /var/lib/node_exporter/textfile   # backup freshness metric for node-exporter
install -d -m 0700 /etc/wireguard                    # wg0.conf + keys generated ON the host; never in Git

echo "bootstrap: done for role=${HOST_ROLE}. Next: verify SSH as ${ADMIN_USER} in a NEW session, configure wg0,"
echo "           record actual specs/endpoints in the PRIVATE H0 intake, then follow docs/operations/DEPLOYMENT.md."
