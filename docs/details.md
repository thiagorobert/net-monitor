# Details

## On the board
- Service: `systemctl status net-monitor`, messages: `journalctl -u net-monitor`.
- Program `/opt/net-monitor`, data `/var/lib/net-monitor`, not yet written minutes `/run/net-monitor` (RAM).
- Settings: `/etc/default/net-monitor` (where it stands, names of your boxes). Afterwards `sudo systemctl restart net-monitor`.
- Update: `deploy/push.sh` again. Remove: `sudo deploy/remove.sh` (keeps the data).
- **LEDs** (BeagleBone only): all fine = heartbeat on the first one, otherwise as many lit as steps of the chain work, no cable = none.
  They belong to the board's group `gpio`; the service is in it.

## Addresses written in
- `1.1.1.1`, `8.8.8.8`, `speed.cloudflare.com`: the outside.
- `192.168.6.x`, `192.168.7.x` (`probes.py`): a BeagleBone's USB cable, never taken for the way out.
- Nothing of your own network. The chain comes from the network itself, at the start and again when the router changes, after an
  outage or when a step goes quiet. The first address that isn't a private one is taken for the provider. So is one that starts with
  `10.`, unless it is the first box or has a name in the settings.

## Daily copy to your computer
The board's memory card is old, so its data is fetched once a day over ssh. The board gets no key.

    cp deploy/net-monitor-copy.{service,timer} ~/.config/systemd/user/      # set the path of this repo in the .service
    systemctl --user daemon-reload && systemctl --user enable --now net-monitor-copy.timer

Copies: `~/.local/share/net-monitor/data/`. It deletes nothing, never replaces a file by a shorter one, and warns in its log when the
last copy is older than 3 days. The board's identity is in `known_hosts` there, under the name `beaglebone`, so it is checked at any
address; `push.sh` stores it at the first visit.

## Data
One file per day (UTC), one line per minute: `time state blame step=answered/asked/middle ms/worst ms ...`; state F fine, S slow,
D down, N no cable. `notes.txt`: `time router OLD NEW` when the router has changed. `speed-YEAR.txt`: `time down up note` in Mbit/s.
If a minute is there twice (restart), the later line counts. Kept for 400 days, about 86 MB a year.
Also at `http://<board>:8080/data/`.

## How it decides
- Every 10 seconds one ping to each box and to two outside addresses. The provider's first box often ignores pings; it is asked with
  a packet that may travel only that far, as `tracepath` does it. Once a minute a name lookup, through the router and directly.
- Down: both outside addresses silent three times in a row. To blame is the first box that is silent too.
- Slow: a third of the pings lost, or 100 ms more than usual. To blame is the first box from which the trouble shows.

## The lamp
`deploy/lamp/` has nothing to do with the internet: it runs the schedule of our desk lamp ([dlight](https://github.com/thiagorobert/dlight))
on the same board, since that is always on. `deploy/lamp/push.sh` takes the tool and its schedule from your computer.

## Files
| File | What |
|---|---|
| `netmon/core.py` | chain, verdict, minutes, outages, clock correction: no network, no files |
| `netmon/probes.py` | pings, the provider's step, name lookups |
| `netmon/speed.py` | hourly speed test and when to run it |
| `netmon/store.py` | files on the card and in RAM |
| `netmon/web.py`, `page.html` | the page |
| `netmon/leds.py`, `clock.py`, `daemon.py` | LEDs, is the clock set, main loop |
| `deploy/measure.sh`, `write-cost.py` | what it costs the board: memory, processor, card |

## Tests
| Command | What |
|---|---|
| `tests/all.sh` | a pretend house, a few seconds |
| `python3 -m tests.fuzz 1 60` | random days for 60 seconds, with faults, kills and restarts |
| `tests/copy.sh` | the daily copy against a pretend board |
| `lab/run.sh` | the real program on real network links in Docker containers without network, about 2 minutes (first `docker build -t netmon-lab lab`) |
| `lab/unit.sh` | installer and service in a Debian 13 container with systemd, about 2 minutes |
| `python3 -m tests.preview <folder> week`, then `... serve` | a made-up week to look at; `tests/shots.js` and `lost.js` take pictures of it (Playwright) |
