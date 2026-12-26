# net-monitor

A small program for an old BeagleBone (or any other Linux box that is always on). It asks every step between your house and the
internet every 10 seconds and shows one page: **fine, slow or down, since when, and which box is to blame.**

![The page, with made-up data](docs/page-made-up.png)

## Why

Our downloads had dropped to about 1.6 Mbit/s. Between the computer and the internet stood two routers of our own with a wireless
link between them, the modem and the provider, and nobody could say which one it was. Finding out meant measuring by hand, box by box.
After one network cable had been moved to another port it was 16 to 33 Mbit/s. Next time a page should give the answer.
And there was an old BeagleBone with nothing to do.

## How it was useful

- It names the culprit after about 30 seconds: router, link between the floors, modem, provider, or "names don't resolve".
- When the main router was replaced, the board found its new way out by itself, 17 seconds after its cable was in the new one.
- It needs about 9 MB of memory and 0.3 % of the old board's processor, and writes less than 10 MB a day to the memory card.
- It is new: so far its outages are pretend ones. In 253 random pretend days it found all 1,271 checked outages with the right time
  and the right box, without a false alarm.

## What you need

- Something small with Linux, systemd and Python 3.11 or newer (tested with 3.12 and 3.13), connected by **cable** to your router. Ours is an original BeagleBone
  (256 MB) with Debian 13. No Python packages.
- To install from your computer: ssh with a key to a user on the board who may use `sudo`.

## Start

Have a look first, on any Linux computer (http://127.0.0.1:8080/, the first answer comes after half a minute; Ctrl-C ends it):

    git clone https://github.com/thiagorobert/net-monitor && cd net-monitor
    python3 -m netmon --card /tmp/nm-data --ram /tmp/nm-ram --listen 127.0.0.1

On the board:

    mkdir -p ~/.local/share/net-monitor
    cp deploy/board.conf.example ~/.local/share/net-monitor/board.conf      # put the board's address in
    deploy/push.sh          # then type the board's sudo password (it is visible while you type) and Enter

The page is then at `http://<board>:8080/`. Without `push.sh`: copy this folder to the board and run `sudo deploy/on-board.sh` there.

**Give your boxes names:** in `/etc/default/net-monitor` on the board, explained in the file. Without names the page says "Router" and
"Box 192.168.0.1". Running it, its data files and the daily copy: [docs/details.md](docs/details.md).

## Good to know

- **Whom it contacts:** the boxes on the way out, 1.1.1.1, 8.8.8.8, and once an hour speed.cloudflare.com (at most 10 MB down and 5 MB
  up, about 11 GB a month; `--no-speed` switches it off). It scans nothing and sends nothing about you.
- **Anyone on your home network can open the page** and the data files. It is read-only and has no password: don't make it reachable
  from outside. The data shows when your internet was down, so keep it at home too.

Tests, some seconds, with a pretend house: `tests/all.sh`

## What it can't do

- Tell you anything while its own cable is out. It says "No cable" and doesn't count that as an outage.
- Look inside the Wi-Fi of your rooms ([wifi-walk](https://github.com/thiagorobert/wifi-walk) does that).
- Say which box is guilty when only the speed drops and all delays stay normal. It then says "slow" and nothing more.
- Measure more than the board's network port can do: 100 Mbit/s on a BeagleBone.
- IPv6.

Written with Claude (Anthropic's AI), which did most of the typing. Not affiliated with the BeagleBoard.org Foundation, Cloudflare or
Google. MIT license, see [LICENSE](LICENSE).
