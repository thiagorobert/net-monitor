#!/bin/sh
# All lab runs side by side, about a minute. No container has a network.
cd "$(dirname "$0")/.." || exit 1
for m in ${*:-dgram raw command speed}; do
  nice docker run --rm --network none --privileged --memory 300m -v "$PWD:/src:ro" -v "$PWD/lab:/lab:ro" netmon-lab python3 -B /lab/lab.py $m > /tmp/netmon-lab-$m.log 2>&1 &
done; wait
for m in ${*:-dgram raw command speed}; do echo "== $m"; cat /tmp/netmon-lab-$m.log; rm -f /tmp/netmon-lab-$m.log; done
