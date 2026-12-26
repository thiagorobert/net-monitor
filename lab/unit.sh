#!/bin/bash
# The board's installer and service in a Debian 13 container with systemd. No network, not privileged.
cd "$(dirname "$(realpath "$0")")/.." || exit 1; set -- "$@"
docker build -q -t netmon-systemd -f lab/Dockerfile.systemd lab >/dev/null || exit 1
if [ $# = 0 ]; then                      # both halves side by side
  for p in crash data; do lab/unit.sh $p > /tmp/netmon-unit-$p.log 2>&1 & done; wait
  cat /tmp/netmon-unit-crash.log /tmp/netmon-unit-data.log; ! grep -q WRONG /tmp/netmon-unit-*.log; r=$?; rm -f /tmp/netmon-unit-*.log; exit $r
fi
part=$1; c=netmon-unit-$part-$$; trap 'docker rm -f $c >/dev/null 2>&1' EXIT
docker run -d --name $c --network none --cap-add SYS_ADMIN --security-opt apparmor=unconfined --security-opt seccomp=unconfined --cgroupns private --memory 400m --tmpfs /run --tmpfs /tmp -v "$PWD:/src:ro" netmon-systemd >/dev/null || exit 1
x() { docker exec $c sh -c "$1"; }
for i in $(seq 40); do s=$(x 'systemctl is-system-running' 2>/dev/null); case $s in running|degraded) break;; esac; sleep .5; done; echo "container: ${s:-did not start}"
[ -n "$s" ] || { docker logs $c 2>&1 | tail -5; exit 1; }
x 'mkdir /root/nm && cd /src && cp -r netmon deploy /root/nm/ && sh /root/nm/deploy/on-board.sh' 2>&1 | tail -1 >/dev/null
x 'systemctl is-active -q net-monitor' || { x 'journalctl -u net-monitor --no-pager -o cat | tail -20'; exit 1; }
x 'touch /run/net-monitor/.t 2>/dev/null; mkdir -p /run/systemd/timesync; touch /run/systemd/timesync/synchronized'
now() { x "python3 -c \"import urllib.request,json; d=json.load(urllib.request.urlopen('http://127.0.0.1:8080/api/now')); print(d['state'],d['blame'],'clock',d['clock'],'up',d['up'],'since',d['since'],d['place'])\""; }
pid() { x 'systemctl show -p MainPID --value net-monitor'; }
wait_new() { for i in $(seq 60); do sleep .5; [ "$(x 'systemctl is-active net-monitor')" = active ] && [ "$(pid)" != "$1" ] && return 0; done; return 1; }
bad=0; check() { if [ "$2" = "$3" ]; then echo "ok    $1: $3"; else echo "WRONG $1: expected $2, got $3"; bad=1; fi; }
if [ "$part" = crash ]; then
  check user netmon "$(x 'systemctl show -p User --value net-monitor')"
  check "memory limit" 67108864 "$(x 'systemctl show -p MemoryMax --value net-monitor')"
  a=$(pid); x "kill -9 $a"; wait_new "$a"; check "runs again after a crash" 0 $?
  x 'mkdir -p /run/systemd/system/net-monitor.service.d; printf "[Service]\nWatchdogSec=15\n" > /run/systemd/system/net-monitor.service.d/t.conf; systemctl daemon-reload; systemctl restart net-monitor'
  a=$(pid); x "kill -STOP $a"; wait_new "$a"; check "runs again after freezing (watchdog 15 s here, 120 s on the board)" 0 $?
else
  old='1798100000 D isp main=6/6/1/2 upper=6/6/4/5 modem=6/6/5/6 isp=0/6// out1=0/6// out2=0/6//'
  x "sed -i 's/^BOXES=.*/BOXES=\"main=192.168.1.1=main router; upper=192.168.0.1=upstairs router=between the floors\"/' /etc/default/net-monitor"
  x "echo '$old' > /var/lib/net-monitor/2026-12-24.txt; chown netmon: /var/lib/net-monitor/2026-12-24.txt; systemctl restart net-monitor"
  for i in $(seq 45); do n=$(now 2>/dev/null); case $n in [FSDN]*) break;; esac; sleep 1; done
  check "no network here, so" N "$(echo $n | cut -d' ' -f1)"
  check "names from the settings" "main router, between the floors" "$(x "python3 -c \"import urllib.request,json; b=json.load(urllib.request.urlopen('http://127.0.0.1:8080/api/now'))['boxes']; print(b[0]['name']+', '+b[1]['link'])\"")"
  lines() { x 'cat /var/lib/net-monitor/2*.txt | wc -l'; }
  for i in 1 2 3; do before=$(lines); sleep 21; x 'systemctl restart net-monitor'; check "restart $i writes what it had" yes "$([ "$(lines)" -gt "$before" ] && echo yes || echo no)"; done
  before=$(lines); x 'sh /root/nm/deploy/on-board.sh >/dev/null 2>&1'; check "runs after an update" active "$(x 'systemctl is-active net-monitor')"
  check "data after the update" yes "$([ "$(lines)" -ge "$before" ] && echo yes || echo no)"
  check "old outage on the page" isp "$(x "python3 -c \"import urllib.request,json,time; time.sleep(1); print(json.load(urllib.request.urlopen('http://127.0.0.1:8080/api/day'))['events'][0]['blame'])\"")"
  before=$(lines); x 'sh /root/nm/deploy/remove.sh 2>/dev/null'; check "data after removing" yes "$([ "$(lines)" -ge "$before" ] && echo yes || echo no)"
  check "program after removing" "gone inactive" "$(x '[ -e /opt/net-monitor ] && echo -n there || echo -n gone; echo " $(systemctl is-active net-monitor)"')"
fi
exit $bad
