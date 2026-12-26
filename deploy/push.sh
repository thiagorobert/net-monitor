#!/bin/bash
# From your computer: copy the program to the board and install or update it there.
# The sudo password comes in on standard input (first line) and is never shown.
# Which board: ~/.local/share/net-monitor/board.conf, or for once BOARD=debian@192.168.7.2 deploy/push.sh
set -euo pipefail
here=$(dirname "$(realpath "$0")"); . "$here/board.sh"
ssh+=(-o StrictHostKeyChecking=accept-new -o ConnectTimeout=10 "$board")      # the first visit stores the board's identity
tar -C "$here/.." --exclude=__pycache__ -cf - netmon deploy </dev/null \
  | "${ssh[@]}" 'rm -rf ~/net-monitor && mkdir ~/net-monitor && tar -C ~/net-monitor --warning=no-timestamp -xf -'
"${ssh[@]}" 'sudo -S -p "" sh ~/net-monitor/deploy/on-board.sh'
