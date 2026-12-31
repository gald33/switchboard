#!/bin/sh
# Install the deploy timer for the checkout this file is in, running as the
# user who called sudo. See docs/deployment.md, "Continuous deployment".
set -eu
if [ "$(id -u)" != 0 ] || [ -z "${SUDO_USER:-}" ] || [ "$SUDO_USER" = root ]; then
  echo "run with sudo, from the account that deploys" >&2
  exit 1
fi
dir=$(cd "$(dirname "$0")/.." && pwd)
sed -e "s|@USER@|$SUDO_USER|g" -e "s|@DIR@|$dir|g" \
  "$dir/deploy/switchboard-deploy.service.in" > /etc/systemd/system/switchboard-deploy.service
cp "$dir/deploy/switchboard-deploy.timer" /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now switchboard-deploy.timer
echo "installed; follow it with: journalctl -fu switchboard-deploy"
