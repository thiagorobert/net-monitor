# Read by the scripts here: which board, and how to reach it. Your own values belong in
# ~/.local/share/net-monitor/board.conf (example: deploy/board.conf.example), not in here.
home=${COPY_DIR:-$HOME/.local/share/net-monitor}
said=${BOARD:-}
# shellcheck disable=SC1091
[ ! -e "$home/board.conf" ] || . "$home/board.conf"
board=${said:-${BOARD:-}}
if [ -z "$board" ]; then
  echo "Which board? Copy deploy/board.conf.example to $home/board.conf and put its address in." >&2
  exit 1
fi
mkdir -p "$home"
# The board's identity is kept under one name, so it is checked at any address (network or USB cable).
ssh=(ssh ${SSH_KEY:+-i "$SSH_KEY"} -o UserKnownHostsFile="$home/known_hosts" -o HostKeyAlias=beaglebone -o BatchMode=yes)
