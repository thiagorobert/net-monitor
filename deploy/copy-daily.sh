#!/bin/bash
# Runs on this computer once a day (systemd user timer): fetches the board's data over ssh.
# Only reads on the board; deletes nothing here. Board away: keeps what it has.
# Which board: ~/.local/share/net-monitor/board.conf (example: board.conf.example)
set -uo pipefail
. "$(dirname "$(realpath "$0")")/board.sh"
data=$home/data ok=$home/last-copy
ssh+=(-o StrictHostKeyChecking=yes -o ConnectTimeout=20)
[ -z "${COPY_SSH:-}" ] || ssh=("$COPY_SSH")         # the test's pretend board
mkdir -p "$data"
tmp=$(mktemp -d "$home/new.XXXXXX") || exit 1
trap 'rm -rf "$tmp"' EXIT

# Everything changed since two days before the last good copy; the first time everything.
since=0; [ -e "$ok" ] && since=$(( $(stat -c %Y "$ok") - 2 * 86400 ))
start=$(date +%s)
if timeout 900 "${ssh[@]}" "$board" "cd /var/lib/net-monitor && find . -maxdepth 1 -name '*.txt' -newermt @$since -print0 | tar --null -T - -cf -" > "$tmp/in.tar" \
   && mkdir "$tmp/in" && tar -C "$tmp/in" --no-same-owner --no-same-permissions -xf "$tmp/in.tar"; then
  n=0
  for f in "$tmp"/in/*; do
    b=$(basename "$f")
    [[ -f $f && ! -L $f && $b =~ ^([0-9]{4}-[0-9]{2}-[0-9]{2}|speed-[0-9]{4}|notes)\.txt$ ]] || continue
    # These files only ever grow. A shorter one means trouble with the board's card: keep ours.
    if [ -e "$data/$b" ] && [ "$(stat -c %s "$f")" -lt "$(stat -c %s "$data/$b")" ]; then
      echo "WARNING: $b is shorter on the board than here; kept ours"
      continue
    fi
    if ! cmp -s "$f" "$data/$b"; then mv "$f" "$data/$b" && n=$((n + 1)); fi
  done
  touch -d "@$start" "$ok"
  echo "copied: $n files new or longer, $(find "$data" -name '*.txt' | wc -l) here in all, $(du -sh "$data" | cut -f1)"
else
  echo "the board didn't answer or the copy broke off; kept what is here"
fi
if [ ! -e "$ok" ]; then echo "WARNING: there has never been a complete copy"
elif [ $(( start - $(stat -c %Y "$ok") )) -gt $(( 3 * 86400 )) ]; then
  echo "WARNING: the last copy is $(( (start - $(stat -c %Y "$ok")) / 86400 )) days old ($(date -r "$ok" '+%F %H:%M'))"
fi
exit 0
