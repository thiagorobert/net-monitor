#!/bin/sh
# Runs on the board as root. Takes the monitor off again; the data stays in /var/lib/net-monitor.
systemctl disable --now net-monitor
rm -rf /opt/net-monitor /etc/systemd/system/net-monitor.service /etc/default/net-monitor
systemctl daemon-reload
