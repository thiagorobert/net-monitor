#!/bin/sh
# Runs on the board as root: installs or updates the lamp's schedule. Does not start it:
#   systemctl enable --now lamp.timer      (first: systemctl --user disable --now lamp.timer on the other computer)
# Removing: systemctl disable --now lamp.timer; rm -r /opt/lamp /var/lib/lamp /etc/systemd/system/lamp.*; userdel lamp
set -eu
here=$(dirname "$(readlink -f "$0")")
id lamp >/dev/null 2>&1 || useradd --system --home-dir /var/lib/lamp --shell /usr/sbin/nologin lamp
install -d /opt/lamp
install -m 755 "$here/lamp" /opt/lamp/lamp
install -d -m 700 -o lamp -g lamp /var/lib/lamp /var/lib/lamp/.config /var/lib/lamp/.config/lamp /var/lib/lamp/.local /var/lib/lamp/.local/state /var/lib/lamp/.local/state/lamp
install -m 600 -o lamp -g lamp "$here/schedule.txt" "$here/lamp.json" /var/lib/lamp/.config/lamp/
[ -e /var/lib/lamp/.local/state/lamp/schedule.json ] || install -m 600 -o lamp -g lamp "$here/schedule.json" /var/lib/lamp/.local/state/lamp/
install -m 644 "$here/lamp.service" "$here/lamp.timer" /etc/systemd/system/
systemctl daemon-reload
runuser -u lamp -- env HOME=/var/lib/lamp /opt/lamp/lamp schedule
