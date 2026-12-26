#!/bin/sh
# All tests, the files side by side (a few seconds).
cd "$(dirname "$0")/.." || exit 1
t=$(mktemp -d); ok=0
for n in faults clock rest; do (python3 -W error::ResourceWarning -m unittest tests.test_$n >"$t/$n" 2>&1; echo $? >"$t/$n.rc") & done; wait
for n in faults clock rest; do [ "$(cat "$t/$n.rc")" = 0 ] && echo "$n: $(grep Ran "$t/$n")" || { ok=1; echo "== $n FAILED"; head -c 3500 "$t/$n"; }; done
rm -rf "$t"; exit $ok
