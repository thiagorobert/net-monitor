#!/bin/bash
# From your computer: the lamp tool (github.com/thiagorobert/dlight, installed as ~/.local/bin/lamp or LAMP=<file>)
# and its schedule (~/.config/lamp) to the board.
# The board's sudo password comes in on standard input (first line) and is never shown.
set -euo pipefail
here=$(dirname "$(realpath "$0")"); . "$here/../board.sh"
ssh+=(-q -o StrictHostKeyChecking=accept-new -o ConnectTimeout=10 "$board")
t=$(mktemp -d); trap 'rm -rf "$t"' EXIT
cp "$here"/{lamp.service,lamp.timer,on-board.sh} "$HOME"/.config/lamp/{schedule.txt,lamp.json} "$HOME/.local/state/lamp/schedule.json" "$t/"
cp "${LAMP:-$HOME/.local/bin/lamp}" "$t/lamp"
tar -C "$t" -cf - . </dev/null | "${ssh[@]}" 'rm -rf ~/lamp && mkdir ~/lamp && tar -C ~/lamp --warning=no-timestamp -xf -'
"${ssh[@]}" 'sudo -S -p "" sh ~/lamp/on-board.sh'
