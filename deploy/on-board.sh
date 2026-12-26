#!/bin/sh
# Runs on the board as root, from the unpacked folder. Installs or updates; keeps the data.
set -eu
cd "$(dirname "$0")/.."
id netmon >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin netmon
getent group gpio >/dev/null || groupadd --system gpio
rm -rf /opt/net-monitor.new
mkdir -p /opt/net-monitor.new
cp -r netmon /opt/net-monitor.new/
chown -R root:root /opt/net-monitor.new
chmod -R u=rwX,go=rX /opt/net-monitor.new
python3 -m compileall -q /opt/net-monitor.new/netmon
[ -e /etc/default/net-monitor ] || install -m 644 deploy/net-monitor.default /etc/default/net-monitor
install -m 644 deploy/net-monitor.service /etc/systemd/system/net-monitor.service
systemctl daemon-reload
systemctl stop net-monitor 2>/dev/null || true
rm -rf /opt/net-monitor
mv /opt/net-monitor.new /opt/net-monitor
systemctl enable --now net-monitor
systemctl --no-pager --lines=8 status net-monitor
