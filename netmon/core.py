"""The logic: chain, verdict, minutes, outages. No network and no files in here."""
import re
from collections import namedtuple, deque
from statistics import median

ROUND_S = 10            # one round of pings every 10 seconds
ROUNDS_PER_MINUTE = 6
FINE, SLOW, DOWN = "F", "S", "D"
OFF = "N"               # not connected to the home network: says nothing about the internet

# Boxes with a name of your own, in the order in which traffic leaves the house; see know(). None is needed.
Box = namedtuple("Box", "key addr name link")
KNOWN, KNOWN_BY_ADDR = [], {}
OUT = ("out1", "out2")
OUT_ADDR = {"out1": "1.1.1.1", "out2": "8.8.8.8"}

LOSS_SLOW = 1 / 3       # this share of pings lost = slow
EXTRA_MS = 100          # this much more than usual = slow
NAME_SLOW_MS = 1500
DEAD_RUN = 3            # this many silent rounds in a row = down (30 s)

Step = namedtuple("Step", "key addr ttl")              # one box in the chain
Verdict = namedtuple("Verdict", "state blame")
Minute = namedtuple("Minute", "t state blame stats")   # t = minutes since 1970 (or since start-up)
Run = namedtuple("Run", "t0 t1 state blame keys")      # equal minutes in a row, t1 not included


def know(text):
    """"key=address=name" or "key=address=name=link", several with ";" between them. The key goes into the data
    files; the name is for the page ("upstairs router"); link says where the cable or radio link before this box
    runs ("between the floors"). Returns what it could not read; a typo must not stop the monitor."""
    boxes, bad = [], []
    for part in filter(None, (x.strip() for x in text.split(";"))):
        f = [x.strip() for x in part.split("=")]
        try:
            key, addr, name, link = f + [""] * (4 - len(f))
            a = [int(x) for x in addr.split(".")]
            ok = re.fullmatch(r"[a-z][a-z0-9_-]*", key) and not re.fullmatch(r"box\d+|isp|names|beyond|busy|off|(out|dns).*", key) \
                and len(a) == 4 and all(0 <= x < 256 for x in a) and key not in [b.key for b in boxes]
        except ValueError:
            ok = False
        if ok:
            boxes.append(Box(key, ".".join(map(str, a)), name or key, link))
        else:
            bad.append(part)
    KNOWN[:] = boxes
    KNOWN_BY_ADDR.clear()
    KNOWN_BY_ADDR.update((b.addr, b.key) for b in boxes)
    return bad


def is_home(addr):
    """10.x is used inside providers' networks too: there it is home only if it is named or the way out."""
    a = [int(x) for x in addr.split(".")]
    return (a[0] == 192 and a[1] == 168) or (a[0] == 172 and 16 <= a[1] < 32) \
        or addr in KNOWN_BY_ADDR


def expected_chain(gateway):
    """What we assume before the first look: the known boxes from our router onwards."""
    addrs = [b.addr for b in KNOWN]
    if gateway in addrs:
        i = addrs.index(gateway)
        return [Step(b.key, b.addr, n + 1) for n, b in enumerate(KNOWN[i:])]
    return [Step("box1", gateway, 1)] if gateway else []


def chain_from_hops(hops, gateway=None):
    """hops = [(ttl, addr or None)]. Returns (steps, complete): home boxes, then the
    first foreign one = the provider. complete = no silent hop before the provider."""
    steps, complete, boxes = [], True, 0
    for ttl, addr in hops:
        if addr is None:
            complete = False
            continue
        if any(s.addr == addr for s in steps) or addr in OUT_ADDR.values():
            continue
        if is_home(addr) or addr == gateway:
            boxes += 1
            steps.append(Step(KNOWN_BY_ADDR.get(addr, "box%d" % boxes), addr, ttl))
        else:
            steps.append(Step("isp", addr, ttl))
            return steps, complete
    return steps, False


def pick_chain(old, hops, gateway, outside_ok):
    """Decide whether a new look replaces the chain we have."""
    new, complete = chain_from_hops(hops, gateway)
    same_router = bool(old) and bool(gateway) and old[0].addr == gateway
    if complete and outside_ok:
        return new
    if outside_ok and same_router and any(s.key == "isp" for s in new):
        # A box didn't report itself: keep what we knew about that place in the chain.
        have, end = {s.ttl for s in new} | {s.key for s in new}, new[-1].ttl
        return sorted(new + [s for s in old if s.ttl < end and s.ttl not in have and s.key not in have],
                      key=lambda s: s.ttl)
    if same_router:                 # a dead or silent box must not vanish from the chain
        return old
    base = expected_chain(gateway)
    return new if len(new) > len(base) else base


def _alive(rounds, key):
    """True/False, or None when the step was not asked."""
    seen = [r[key] is not None for r in rounds if key in r]
    if not seen:
        return None
    return sum(seen) * 2 >= len(seen)


def _loss_med(rounds, key):
    vals = [r[key] for r in rounds if key in r]
    if not vals:
        return None
    ok = [v for v in vals if v is not None]
    return 1 - len(ok) / len(vals), (median(ok) if ok else None)


def _dead_run(rounds):
    """The longest run of rounds in which every outside address was silent."""
    best, cur = [], []
    for r in rounds:
        asked = [r[k] for k in OUT if k in r]
        if asked and all(v is None for v in asked):
            cur.append(r)
            if len(cur) > len(best):
                best = list(cur)
        else:
            cur = []
    return best


def judge(rounds, chain, usual, router_names=True, dead_run=DEAD_RUN):
    """rounds: list of dicts key -> ms, or None when lost; "off" marks rounds without a way into
    the home network. usual: key -> ms."""
    on = [r for r in rounds if not r.get("off")]
    if len(on) * 2 < len(rounds) or not on:
        return Verdict(OFF, "")
    rounds = on
    keys = [s.key for s in chain]
    after = "beyond" if "isp" in keys else "isp"        # what comes after the last known step
    dead = _dead_run(rounds)
    if len(dead) >= dead_run or (dead and len(dead) == len(rounds)):
        last = -1
        for i, k in enumerate(keys):
            # Working = answered during the silence, and not choppy itself.
            if _alive(dead, k) and _loss_med(rounds, k)[0] < LOSS_SLOW - 0.01:
                last = i
        return Verdict(DOWN, keys[last + 1] if last + 1 < len(keys) else after)

    # Only lookups made while the outside answered say something about the names.
    names = [r for r in rounds if "dnsr" in r and any(r.get(k) is not None for k in OUT)]
    # One lost lookup is nothing; a failed or slow one is asked again in the next round.
    no_names = len(names) >= 2 and router_names and all(r["dnsr"] is None for r in names)

    # A speed test fills the line by itself: those rounds don't count as slow.
    quiet = [r for r in rounds if not r.get("busy")]
    if len(quiet) >= 3:
        out = [x for x in (_loss_med(quiet, k) for k in OUT) if x]
        out_loss = min(x[0] for x in out) if out else 0
        excess = [_loss_med(quiet, k)[1] - usual.get(k, 30) for k in OUT
                  if _loss_med(quiet, k) and _loss_med(quiet, k)[1] is not None]
        out_extra = min(excess) if excess else 0
        lossy, late = out_loss >= LOSS_SLOW - 0.01, out_extra >= EXTRA_MS
        if no_names and not lossy:
            return Verdict(DOWN, "names")
        if lossy or late:
            blame = after
            for k in reversed(keys):
                lm = _loss_med(quiet, k)
                if lm is None or lm[1] is None:
                    continue                    # never answers: can't be judged
                bad = (lossy and lm[0] >= out_loss / 2) or \
                      (late and lm[1] - usual.get(k, 10) >= out_extra / 2)
                if not bad:
                    break
                blame = k
            return Verdict(SLOW, blame)
    if no_names:
        return Verdict(DOWN, "names")
    took = [r["dnsr"] for r in names if r["dnsr"] is not None]
    if len(took) >= 2 and router_names and median(took) >= NAME_SLOW_MS:
        return Verdict(SLOW, "names")
    return Verdict(FINE, "")


def summarize(rounds):
    """key -> (asked, answered, median ms, worst ms)"""
    out = {}
    for k in sorted({k for r in rounds for k in r if k not in ("busy", "off")}):
        vals = [r[k] for r in rounds if k in r]
        ok = [v for v in vals if v is not None]
        out[k] = (len(vals), len(ok), round(median(ok), 1) if ok else None,
                  round(max(ok), 1) if ok else None)
    return out


# ---------------------------------------------------------------- history as runs

def add_minute(runs, m):
    """Put one minute into the sorted list of runs; a later record for the same minute wins."""
    keys = tuple(k for k in m.stats if not k.startswith(("out", "dns"))) \
        if not isinstance(m.stats, tuple) else m.stats
    if not runs or m.t >= runs[-1].t1:
        last = runs[-1] if runs else None
        if last and last.t1 == m.t and (last.state, last.blame, last.keys) == (m.state, m.blame, keys):
            runs[-1] = last._replace(t1=m.t + 1)
        else:
            runs.append(Run(m.t, m.t + 1, m.state, m.blame, keys))
        return
    new = []
    for r in runs:                                      # cut the old record of that minute out
        if r.t0 <= m.t < r.t1:
            if r.t0 < m.t:
                new.append(r._replace(t1=m.t))
            if m.t + 1 < r.t1:
                new.append(r._replace(t0=m.t + 1))
        else:
            new.append(r)
    new.append(Run(m.t, m.t + 1, m.state, m.blame, keys))
    new.sort()
    runs[:] = new


def prune(runs, before):
    while runs and runs[0].t1 <= before:
        runs.pop(0)


JOIN_FINE = 2       # up to 2 fine minutes in between = still the same outage
JOIN_SLOW = 5       # slow spells come and go more
JOIN_GAP = 30       # up to 30 minutes without data (restart, power cut) too
MIN_SLOW = 3        # shorter slow spells are not listed
CHANGE_MAX = 30     # silence of the old router up to this many minutes belongs to a router change


def find_events(runs):
    """Outages and slow spells, oldest first."""
    evs, cur, fine = [], None, 0
    for r in runs:
        n = r.t1 - r.t0
        if r.state == FINE:
            fine += n
            continue
        if r.state == OFF:              # not an outage; for joining it counts like missing data
            continue
        join = JOIN_SLOW if cur and not cur["down"] and r.state == SLOW else JOIN_FINE
        if cur and fine <= join and r.t0 - cur["end"] - fine <= JOIN_GAP:
            cur["gap"] += r.t0 - cur["end"] - fine
        else:
            cur = {"start": r.t0, "down": 0, "slow": 0, "gap": 0, "by": {}, "keys": r.keys}
            evs.append(cur)
        fine = 0
        cur["end"] = r.t1
        cur["down" if r.state == DOWN else "slow"] += n
        # Down minutes weigh more, but a few of them don't outvote many slow ones.
        by = cur["by"]
        by[r.blame] = by.get(r.blame, 0) + n * (3 if r.state == DOWN else 1)
    out = []
    for e in evs:
        if not e["down"] and e["slow"] < MIN_SLOW:
            continue
        by = e.pop("by")
        e["state"] = DOWN if e["down"] * 3 >= e["slow"] and e["down"] else SLOW
        e["blame"] = max(by.items(), key=lambda kv: kv[1])[0]
        out.append(e)
    return out


def find_offs(runs):
    """Times without a connection to the home network. The time before the first connection
    isn't listed, and neither are moments of a minute or two."""
    out = []
    for before, r in zip(runs, runs[1:]):
        if r.state != OFF:
            continue
        if out and (r.t0 - out[-1]["end"] <= JOIN_FINE or before.t1 == out[-1]["end"]):
            out[-1]["end"] = r.t1
        elif before.state != OFF:
            out.append({"start": r.t0, "end": r.t1, "state": OFF, "blame": "", "down": 0, "slow": 0, "gap": 0, "keys": ()})
    return [e for e in out if e["end"] - e["start"] > 2]


# ---------------------------------------------------------------- the monitor

class Monitor:
    """Collects rounds, closes minutes, keeps history. `mono` = seconds since the board
    started, `offset` = what to add to get the real time; None until the clock is set."""

    KEEP_MIN = 31 * 24 * 60

    def __init__(self, chain=(), router_names=False):
        self.chain = list(chain)
        self.router_names = router_names    # has the router ever answered a name lookup?
        self.offset = None
        self.runs = []          # real minutes
        self.early = []         # minutes from before the clock was set (since start-up)
        self.unsaved = []       # Minute records still to be written
        self.typical = {}       # key -> recent medians of fine minutes
        self.usual = {}
        self.recent = deque(maxlen=ROUNDS_PER_MINUTE)
        self.recent_at = deque(maxlen=ROUNDS_PER_MINUTE)
        self.cur, self.cur_t = [], None
        self.now = None         # Verdict for right now
        self.since = None       # mono second when the present trouble began
        self.dead_at = None     # mono second of the last round of a real outage
        self._events = None
        self.log = []

    # -- time
    def minute_of(self, mono):
        return int((mono + (self.offset or 0)) // 60)

    def set_offset(self, offset):
        """Called with the real time minus the running counter, once the clock is set, and
        again every minute. Corrects everything that isn't on the card yet."""
        if self.offset is None:
            shift = round(offset / 60)
            self.log.append("clock set, %d early minutes dated" % sum(r.t1 - r.t0 for r in self.early))
            self._close()
            self.unsaved = [m._replace(t=m.t + shift) for m in self.unsaved]
            for r in self.early:
                if not self.runs or r.t0 + shift >= self.runs[-1].t1:
                    self.runs.append(r._replace(t0=r.t0 + shift, t1=r.t1 + shift))
            self.early = []
            for m in self.unsaved:
                add_minute(self.runs, m)
        elif abs(offset - self.offset) > 30:
            shift = round((offset - self.offset) / 60)
            self.log.append("clock jumped by %d s" % (offset - self.offset))
            self._close()
            if shift:
                moved = {m.t for m in self.unsaved}
                self.runs = [r for r in _without(self.runs, moved)]
                self.unsaved = [m._replace(t=m.t + shift) for m in self.unsaved]
                for m in self.unsaved:
                    add_minute(self.runs, m)
        self.offset = offset
        self._events = None

    # -- input
    def add_round(self, mono, rnd):
        if rnd.get("dnsr") is not None:
            self.router_names = True
        t = self.minute_of(mono)
        if self.cur_t is not None and t != self.cur_t:
            self._close()
        if self.cur_t is None:
            self.cur_t = t
        self.cur.append(rnd)
        self.recent.append(rnd)
        self.recent_at.append(mono)
        self._judge_now(mono)

    def _judge_now(self, mono):
        r = list(self.recent)
        if len(r) < DEAD_RUN:
            return                              # just started
        args = (self.chain, self.usual, self.router_names)
        v = judge(r[-DEAD_RUN:], *args)
        if v.state == DOWN and v.blame != "names":
            self.dead_at = mono
        elif v.state != OFF:
            # The silence of an outage that just ended must not count as "slow".
            r = [x for at, x in zip(self.recent_at, r) if not x.get("off") and (self.dead_at is None or at > self.dead_at)]
            v = judge(r, *args, dead_run=99)
            if v.state == SLOW and len(r) < ROUNDS_PER_MINUTE:
                v = Verdict(FINE, "")           # too early to call it slow
        was, self.now = self.now, v
        if v.state == FINE:
            self.since = None
        elif was is None or was.state == FINE or (was.state == OFF) != (v.state == OFF):
            self.since = self._begin(mono, v)
        if was != v:
            self.log.append(("now %s %s" % ({FINE: "fine", SLOW: "slow", DOWN: "down", OFF: "not connected"}[v.state],
                                            v.blame)).strip())

    def _begin(self, mono, v):
        """When did this trouble begin? Look back over the last rounds, then join an outage
        that was still going a moment ago (restart, short recovery)."""
        begin = mono
        if v.state == SLOW:
            for at, r in zip(self.recent_at, self.recent):
                if r.get("off"):
                    continue
                ms = [r[k] - self.usual.get(k, 30) for k in OUT if r.get(k) is not None]
                if not ms or min(ms) >= EXTRA_MS / 2:
                    begin = at
                    break
        else:
            for at, r in zip(reversed(self.recent_at), reversed(self.recent)):
                if v.blame == "names":
                    if "dnsr" in r and r["dnsr"] is None:
                        begin = at
                elif v.state == OFF and not r.get("off") or v.state != OFF and r.get("off"):
                    break
                elif all(r.get(k) is None for k in OUT):
                    begin = at
                else:
                    break
        t = self.minute_of(mono)
        runs = self.runs if self.offset is not None else self.early
        if v.state == OFF:
            if runs and runs[-1].state == OFF and t - runs[-1].t1 <= JOIN_GAP:
                begin = min(begin, runs[-1].t0 * 60 - (self.offset or 0))
            return begin
        evs = find_events(runs)
        if evs:
            e = evs[-1]
            fine = sum(r.t1 - r.t0 for r in runs if r.state == FINE and r.t0 >= e["end"])
            if fine <= JOIN_FINE and t - e["end"] - fine <= JOIN_GAP:
                begin = min(begin, e["start"] * 60 - (self.offset or 0))
        return begin

    def _close(self):
        rounds, t = self.cur, self.cur_t
        self.cur, self.cur_t = [], None
        if len(rounds) < 2:                 # half a minute's worth isn't enough to judge
            return
        v = judge(rounds, self.chain, self.usual, self.router_names)
        m = Minute(t, v.state, v.blame, summarize(rounds))
        for s in self.chain:                # keep the row even if the step wasn't asked
            m.stats.setdefault(s.key, (0, 0, None, None))
        if self.unsaved and self.unsaved[-1].t == t:    # the rest of a minute cut by a restart
            self.unsaved.pop()
        if self.offset is not None or v.state != OFF:   # a week without cable needn't be kept
            self.unsaved.append(m)
        if len(self.unsaved) > 3 * 24 * 60:     # clock never set for days: don't eat the memory
            self.unsaved.pop(0)
        runs = self.runs if self.offset is not None else self.early
        add_minute(runs, m)
        prune(runs, runs[-1].t1 - self.KEEP_MIN)
        if v.state == FINE and not any(r.get("busy") for r in rounds):
            self.learn(m.stats)
        self._events = None

    def learn(self, stats):
        for k, s in stats.items():
            if s[2] is None or k.startswith("dns"):
                continue
            d = self.typical.setdefault(k, deque(maxlen=720))
            d.append(s[2])
            self.usual[k] = median(d)

    def new_router(self, chain, old_key):
        """The way into the network has changed: start judging afresh. If the old router was
        silent just before (taken away, restarting), that was the change, not an outage."""
        self._close()
        runs = self.runs if self.offset is not None else self.early
        tail, end = [], self.minute_of(self.recent_at[-1]) + 1 if self.recent_at else 0
        for r in reversed(runs):
            if end - r.t1 > 3 or r.state == FINE or r.state != OFF and r.blame != old_key:
                break
            if r.state != OFF:
                tail += range(r.t0, r.t1)
            end = r.t0
        if len(tail) <= CHANGE_MAX:
            for t in sorted(tail):
                m = Minute(t, OFF, "", {s.key: (0, 0, None, None) for s in self.chain})
                add_minute(runs, m)
                self.unsaved = [x for x in self.unsaved if x.t != t]
                if self.offset is not None:
                    self.unsaved.append(m)
        self.chain, self.router_names = list(chain), False
        self.typical, self.usual = {}, {}
        self.recent.clear()
        self.recent_at.clear()
        self.now = self.since = self.dead_at = self._events = None

    # -- output
    def events(self):
        if self._events is None:
            self._events = sorted(find_events(self.runs) + find_offs(self.runs), key=lambda e: e["start"])
        return self._events

    def steps_ok(self):
        """How many steps of the chain work right now (for the LEDs)."""
        v = self.now
        keys = [s.key for s in self.chain]
        if v is None or v.state == FINE:
            return None
        if v.state == OFF:
            return 0
        return keys.index(v.blame) if v.blame in keys else len(keys)


def _without(runs, minutes):
    """runs with the given minutes cut out"""
    for r in runs:
        start = r.t0
        for t in range(r.t0, r.t1):
            if t in minutes:
                if start < t:
                    yield r._replace(t0=start, t1=t)
                start = t + 1
        if start < r.t1:
            yield r._replace(t0=start)
