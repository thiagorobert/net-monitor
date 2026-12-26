#!/bin/bash
# The daily copy against a pretend board (a folder instead of ssh).
cd "$(dirname "$0")/.." || exit 1
t=$(mktemp -d); trap 'rm -rf "$t"' EXIT; mkdir "$t/board"; bad=0
printf '#!/bin/bash\n[ -e %s/away ] && exit 255\ncmd=${*: -1}; cmd=${cmd//\\/var\\/lib\\/net-monitor/%s\\/board}; [ -e %s/breaks ] && { bash -c "$cmd" | head -c 700; exit 255; }\nexec bash -c "$cmd"\n' "$t" "${t//\//\\/}" "$t" > "$t/ssh"; chmod +x "$t/ssh"
run() { COPY_DIR=$t/here COPY_SSH=$t/ssh BOARD=nobody@example deploy/copy-daily.sh 2>&1; }
has() { if grep -q -- "$2" <<<"$out"; then echo "ok    $1"; else echo "WRONG $1: $out"; bad=1; fi; }
same() { if diff -rq "$t/board" "$t/here/data" >/dev/null; then echo "ok    $1"; else echo "WRONG $1"; diff -rq "$t/board" "$t/here/data"; bad=1; fi; }
touch "$t/away"; out=$(run); has "never copied, board away" "never been a complete"; rm "$t/away"
for d in 2026-12-23 2026-12-24 2026-12-25; do seq 300 | sed 's/$/ F - x=1/' > "$t/board/$d.txt"; done; echo x > "$t/board/speed-2026.txt"; echo y > "$t/board/notes.txt"
out=$(run); has "first copy" "copied: 5 files"; same "all the same"
echo more >> "$t/board/2026-12-25.txt"; out=$(run); has "only the changed one" "copied: 1 files"; same "all the same again"
touch "$t/away"; out=$(run); has "board away" "kept what is here"; same "nothing lost"
touch -d '5 days ago' "$t/here/last-copy"; out=$(run); has "says when it is old" "WARNING: the last copy is 5 days old"; rm "$t/away"
echo even more >> "$t/board/2026-12-25.txt"; touch "$t/breaks"; b=$(md5sum < "$t/here/data/2026-12-25.txt"); out=$(run); has "breaks off half-way" "kept what is here"
[ "$b" = "$(md5sum < "$t/here/data/2026-12-25.txt")" ] && echo "ok    half a copy changes nothing" || { echo WRONG half; bad=1; }; rm "$t/breaks"
out=$(run); has "catches up" "copied: 1 files"; same "all the same once more"
cp "$t/board/2026-12-25.txt" "$t/full"; echo short > "$t/board/2026-12-25.txt"; rm "$t/board/2026-12-23.txt"; out=$(run); has "shorter file on the board" "shorter on the board"
cmp -s "$t/full" "$t/here/data/2026-12-25.txt" && [ -e "$t/here/data/2026-12-23.txt" ] && echo "ok    ours kept, nothing deleted" || { echo WRONG kept; bad=1; }
[ -z "$(ls -d "$t"/here/new.* 2>/dev/null)" ] && echo "ok    no leftovers" || { echo WRONG leftovers; bad=1; }
exit $bad
