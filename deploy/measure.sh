#!/bin/sh
# Runs on the board, no root needed: memory, processor and card writes of the monitor over some time.
# From this computer: ssh <board> 'sh -s' < deploy/measure.sh > result. Keep that connection open: when the
# last one closes, the board deletes the user's files in /dev/shm. One line per step, then the sums.
# sh -s [steps, 60] [seconds per step, 60]
m=${1:-60}; w=${2:-60}; u=net-monitor
disk=$(lsblk -no PKNAME "$(findmnt -no SOURCE /)" | head -1)
kb() { awk '{print int($7 / 2)}' "/sys/block/$disk/stat"; }
cpu() { systemctl show -p CPUUsageNSec --value $u; }
size() { cat /var/lib/net-monitor/*.txt 2>/dev/null | wc -c; }
sleep 20; k0=$(kb); c0=$(cpu); s0=$(size); i=0; k=$k0; s=$s0; wrote=0; with=0; without=0
while [ $i -lt "$m" ]; do
  sleep "$w"; i=$((i + 1)); k1=$(kb); s1=$(size)
  if [ "$s1" -gt "$s" ]; then wrote=$((wrote + 1)); with=$((with + k1 - k)); else without=$((without + k1 - k)); fi
  echo "$(date +%T) step $i: card $((k1 - k)) KB, monitor's files +$((s1 - s)) bytes"
  k=$k1; s=$s1
done
echo "over $((m * w / 60)) min: whole card $((k - k0)) KB (everything on the board), monitor's files +$((s - s0)) bytes"
echo "$wrote steps with a write of the monitor: $with KB together; the other $((m - wrote)): $without KB"
echo "monitor: memory now $(($(systemctl show -p MemoryCurrent --value $u) / 1024)) KB, highest $(($(systemctl show -p MemoryPeak --value $u) / 1024)) KB, processor $((($(cpu) - c0) / 1000000)) ms, restarts $(systemctl show -p NRestarts --value $u)"
free -k | awk '/Mem/ {print "board: " $7 " KB memory available of " $2}'
