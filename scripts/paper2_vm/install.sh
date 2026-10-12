#!/usr/bin/env bash
# On the collection VM: install and start the services. Usage: install.sh <bucket>
set -euo pipefail
BUCKET="$1"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
here="$ROOT/scripts/paper2_vm"
for unit in meridian-base.service meridian-monitor.service meridian-backup.service meridian-backup.timer; do
  sed -e "s#@USER@#$USER#g" -e "s#@HOME@#$HOME#g" -e "s#@ROOT@#$ROOT#g" -e "s#@BUCKET@#$BUCKET#g" \
    "$here/$unit" | sudo tee "/etc/systemd/system/$unit" > /dev/null
done
sudo systemctl daemon-reload
sudo systemctl enable --now meridian-base.service meridian-monitor.service meridian-backup.timer
systemctl --no-pager --lines=0 status meridian-base.service meridian-monitor.service meridian-backup.timer || true
