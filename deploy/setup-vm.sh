#!/usr/bin/env bash
# One-time preparation of a fresh Ubuntu 24.04 (arm64) VM on Oracle Cloud. Run it as root from
# the cloned repository:   sudo deploy/setup-vm.sh
# It can be run again: every step checks what is already done.
#
# Does: time zone, swap file, Docker Engine (official apt repository), rclone (for the backups),
# fail2ban, SSH hardening, the directories of the project. It does NOT touch the firewall: the Oracle image already allows
# only SSH, and the stack publishes no ports until the website is switched on (docs/DEPLOY.md, 9).
#
# SSH hardening is the last step. Keep your current SSH session open until you have checked that
# a NEW session still logs in.
set -euo pipefail

[[ "$(id -u)" -eq 0 ]] || { echo "Run as root: sudo $0" >&2; exit 1; }
DEPLOY_USER="${SUDO_USER:-ubuntu}"

TIMEZONE="Europe/Kyiv"
SWAP_FILE="/swapfile"
SWAP_SIZE="2G"
SWAPPINESS=10        # use swap only when memory is nearly gone
APP_DIR="/opt/agent-hub"
# The release package, not the one of apt (1.60, too old). To upgrade, change both lines.
RCLONE_VERSION="1.76.1"
RCLONE_SHA256="9265560cfed1f2aad3f1db645cc807df1d635e7d0db276343f1f5d3dd94b9163" # linux-arm64.deb

echo "==> Time zone: ${TIMEZONE}"
timedatectl set-timezone "${TIMEZONE}"

echo "==> Swap file: ${SWAP_SIZE}"
if ! swapon --show=NAME --noheadings | grep -qx "${SWAP_FILE}"; then
    if [[ ! -f "${SWAP_FILE}" ]]; then
        fallocate -l "${SWAP_SIZE}" "${SWAP_FILE}"
        chmod 600 "${SWAP_FILE}"
        mkswap "${SWAP_FILE}" > /dev/null
    fi
    swapon "${SWAP_FILE}"
fi
grep -q "^${SWAP_FILE} " /etc/fstab || echo "${SWAP_FILE} none swap sw 0 0" >> /etc/fstab
echo "vm.swappiness=${SWAPPINESS}" > /etc/sysctl.d/99-swappiness.conf
sysctl -q -p /etc/sysctl.d/99-swappiness.conf

echo "==> Docker Engine"
if ! command -v docker > /dev/null; then
    apt-get update -qq
    apt-get install -y -qq ca-certificates curl
    install -m 0755 -d /etc/apt/keyrings
    curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
    chmod a+r /etc/apt/keyrings/docker.asc
    # shellcheck source=/dev/null
    codename="$(. /etc/os-release && echo "${UBUNTU_CODENAME:-${VERSION_CODENAME}}")"
    echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu ${codename} stable" \
        > /etc/apt/sources.list.d/docker.list
    apt-get update -qq
    apt-get install -y -qq docker-ce docker-ce-cli containerd.io docker-compose-plugin
fi
# Members of the docker group are root-equivalent: only the deploy user gets in.
usermod -aG docker "${DEPLOY_USER}"

echo "==> rclone ${RCLONE_VERSION}"
if [[ "$(dpkg-query -W -f='${Version}' rclone 2> /dev/null)" != "${RCLONE_VERSION}" ]]; then
    deb="$(mktemp --suffix=.deb)"
    curl -fsSL -o "${deb}" \
        "https://github.com/rclone/rclone/releases/download/v${RCLONE_VERSION}/rclone-v${RCLONE_VERSION}-linux-arm64.deb"
    echo "${RCLONE_SHA256}  ${deb}" | sha256sum --check --quiet
    dpkg -i "${deb}" > /dev/null
    rm -f "${deb}"
fi

echo "==> fail2ban (SSH)"
apt-get install -y -qq fail2ban
cat > /etc/fail2ban/jail.d/sshd.local <<'JAIL'
[sshd]
enabled = true
backend = systemd
JAIL
systemctl enable --now fail2ban
systemctl restart fail2ban

echo "==> Directories"
install -d -o "${DEPLOY_USER}" -g "${DEPLOY_USER}" "${APP_DIR}"
install -d -o "${DEPLOY_USER}" -g "${DEPLOY_USER}" "/home/${DEPLOY_USER}/backups/agent-hub"

echo "==> SSH hardening"
# Drop-ins are read in file-name order and the FIRST value of an option wins: the name starts with
# 01 so that it is read before the files of the cloud image (50-cloud-init.conf).
cat > /etc/ssh/sshd_config.d/01-hardening.conf <<SSHD
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin no
AllowUsers ${DEPLOY_USER}
SSHD
sshd -t
systemctl reload ssh

echo
echo "Done. Log out and in again (the docker group), and check a NEW SSH session before closing this one."
