"""Files. On the card: one text file per day (UTC) with a line per minute, one file per year
with the speed tests, and chain.json. In RAM (/run): what isn't on the card yet."""
import calendar
import json
import os
import re
import time

from .core import FINE, KNOWN, Minute, Step, add_minute

DAY = 1440
KEEP_DAYS = 400
DAY_FILE = re.compile(r"^\d{4}-\d\d-\d\d\.txt$")
DATA_FILE = re.compile(r"^(\d{4}-\d\d-\d\d|speed-\d{4}|notes)\.txt$")


def line_of(m):
    parts = ["%d %s %s" % (m.t * 60, m.state, m.blame or "-")]
    for k, s in m.stats.items():
        parts.append("%s=%d/%d/%s/%s" % (k, s[1], s[0], _n(s[2]), _n(s[3])))
    return " ".join(parts)


def _n(x):
    return "" if x is None else "%g" % x


def parse(line, full=True):
    """One line back to a Minute; None if it is damaged (power cut while writing)."""
    try:
        p = line.split()
        t, state, blame = int(p[0]) // 60, p[1], "" if p[2] == "-" else p[2]
        if state not in "FSDN" or len(p) < 4 or not line.endswith("\n"):
            return None
        stats = {}
        for x in p[3:]:
            k, v = x.split("=")
            ok, asked, med, worst = v.split("/")
            stats[k] = (int(asked), int(ok), float(med) if med else None, float(worst) if worst else None)
        return Minute(t, state, blame, stats)
    except (ValueError, IndexError):
        return None


def day_name(t):
    return time.strftime("%Y-%m-%d.txt", time.gmtime(t * 60))


class Store:
    def __init__(self, card, ram):
        self.card, self.ram = card, ram
        for d in (card, ram):
            os.makedirs(d, exist_ok=True)
        self.boot = _read("/proc/sys/kernel/random/boot_id").strip()

    # -- the card
    def note(self, t, text):
        """One line about something that happened, e.g. "router OLD NEW"."""
        with open(os.path.join(self.card, "notes.txt"), "a") as f:
            f.write("%d %s\n" % (t * 60, text))
            f.flush()
            os.fsync(f.fileno())

    def notes(self):
        """The last router changes: [(minute, old, new)]"""
        out = []
        for line in _read(os.path.join(self.card, "notes.txt")).splitlines():
            p = line.split()
            if len(p) == 4 and p[0].isdigit() and p[1] == "router":
                out.append((int(p[0]) // 60, p[2], p[3]))
        return out[-20:]

    def append(self, minutes, tests):
        """Adds minutes and speed tests, then makes sure they are really on the card."""
        files = {}
        for m in minutes:
            files.setdefault(day_name(m.t), []).append(line_of(m))
        for t in tests:
            name = time.strftime("speed-%Y.txt", time.gmtime(t[0] * 60))
            files.setdefault(name, []).append("%d %s %s %s" % (t[0] * 60, _n(t[1]) or "-", _n(t[2]) or "-", t[3] or "ok"))
        for name, lines in files.items():
            path = os.path.join(self.card, name)
            text = "\n".join(lines) + "\n"
            with open(path, "ab+") as f:
                if f.tell():                        # heal a half-written last line
                    f.seek(-1, os.SEEK_END)
                    if f.read(1) != b"\n":
                        text = "\n" + text
                f.write(text.encode())
                f.flush()
                os.fsync(f.fileno())

    def newest(self):
        """The last minute of the newest day on the card (for when the clock isn't set)."""
        days = sorted(n for n in os.listdir(self.card) if DAY_FILE.match(n))
        if not days:
            return 0
        return calendar.timegm(time.strptime(days[-1][:10], "%Y-%m-%d")) // 60 + DAY - 1

    def load(self, now_t, days=31):
        """History from the card: (runs, recent fine minutes, speed tests of 8 days)."""
        runs, fine = [], []
        named = [(b.key, " %s=" % b.key) for b in KNOWN]    # all an old outage needs: which of the named boxes were in the chain?
        for d in range(days, -2, -1):
            text = _read(os.path.join(self.card, day_name(now_t - d * DAY)))
            for line in text.splitlines(True):
                if d > 1:                   # older days: only what the outage list needs
                    p = line.split(" ", 3)
                    if len(p) == 4 and p[1] in "FSDN" and p[0].isdigit():
                        add_minute(runs, Minute(int(p[0]) // 60, p[1], "" if p[2] == "-" else p[2],
                                                tuple(k for k, x in named if x in line)))
                    continue
                m = parse(line)
                if m:
                    add_minute(runs, m)
                    if m.state == FINE and now_t - m.t < 720:
                        fine.append(m)
        tests = {}
        for year in sorted({time.gmtime(now_t * 60 - x).tm_year for x in (8 * 86400, 0)}):
            for line in _read(os.path.join(self.card, "speed-%d.txt" % year)).splitlines():
                try:
                    p = line.split()
                    t = int(p[0]) // 60
                    if t > now_t - 8 * DAY:
                        tests[t] = (t, _f(p[1]), _f(p[2]), "" if p[3] == "ok" else p[3])
                except (ValueError, IndexError):
                    pass
        return runs, fine, [tests[t] for t in sorted(tests)]

    def tidy(self, now_t):
        """Deletes day files older than about 13 months."""
        oldest = day_name(now_t - KEEP_DAYS * DAY)
        for name in os.listdir(self.card):
            if DAY_FILE.match(name) and name < oldest:
                os.remove(os.path.join(self.card, name))

    def save_chain(self, chain, router_names):
        data = {"chain": [list(s) for s in chain], "router_names": router_names}
        if data != self.load_chain():
            _write(os.path.join(self.card, "chain.json"), json.dumps(data) + "\n", sync=True)

    def load_chain(self):
        try:
            return json.loads(_read(os.path.join(self.card, "chain.json")))
        except ValueError:
            return {}

    # -- RAM
    def keep(self, minutes, tests, dated):
        """What isn't on the card yet, for the case that the program is restarted."""
        head = "%s %s\n" % (self.boot, "dated" if dated else "undated")
        _write(os.path.join(self.ram, "unsaved.txt"),
               head + "".join(line_of(m) + "\n" for m in minutes)
               + "".join("speed %s\n" % json.dumps(t) for t in tests))

    def keep_more(self, minutes):
        with open(os.path.join(self.ram, "unsaved.txt"), "a") as f:
            f.write("".join(line_of(m) + "\n" for m in minutes))

    def kept(self):
        """(minutes, tests, dated) left by the last run of the program, if the board wasn't
        restarted in between; without that the running counter means nothing any more."""
        lines = _read(os.path.join(self.ram, "unsaved.txt")).splitlines(True)
        head = lines[0].split() if lines else []
        if len(head) != 2 or head[0] != self.boot:
            return [], [], True
        tests = [tuple(json.loads(x[6:])) for x in lines[1:] if x.startswith("speed ")]
        return [m for m in map(parse, lines[1:]) if m], tests, head[1] == "dated"

    def mark_clock(self):
        _write(os.path.join(self.ram, "clock-set"), self.boot)

    def clock_marked(self):
        return _read(os.path.join(self.ram, "clock-set")) == self.boot


def steps(data):
    return [Step(*x) for x in data.get("chain", [])]


def _f(x):
    return None if x == "-" else float(x)


def _read(path):
    try:
        with open(path, encoding="ascii", errors="replace") as f:   # one bad byte must not cost a day
            return f.read()
    except OSError:
        return ""


def _write(path, text, sync=False):
    tmp = path + ".new"
    with open(tmp, "w") as f:
        f.write(text)
        if sync:
            f.flush()
            os.fsync(f.fileno())
    os.replace(tmp, path)
