"""A pretend house in virtual time. Faults are (from minute, to minute, what, value)."""
import random

from netmon import core
from netmon.daemon import App

BOXES = [("main", "192.168.1.1", 1.5), ("upper", "192.168.0.1", 5), ("modem", "10.0.0.1", 7),
         ("isp", "100.64.1.1", 16)]
core.know("main=192.168.1.1=main router; upper=192.168.0.1=upstairs router=between the floors; modem=10.0.0.1=modem")
REAL = 1797800400            # a Tuesday, 2026-12-20 21:00 UTC + 2 d; only has to be a real date


class Prober:
    how = "pretend"

    def __init__(self, env):
        self.env, self.isp_seen = env, []

    def _path(self):
        """key -> ms or None for the whole way out, as the world is right now."""
        e, out, ok, extra, loss = self.env, {}, True, 0, 0
        for key, addr, ms in e.boxes + [("out", "", 18)]:
            f = e.faults(key)
            ok = ok and "dead" not in f and e.plugged
            extra += f.get("slow", 0)
            loss = 1 - (1 - loss) * (1 - f.get("loss", 0))
            out[key] = (ok, ms + extra, loss, f)
        return out

    def _ask(self, p):
        ok, ms, loss, f = p
        if not ok or "mute" in f or self.env.rnd.random() < loss:
            return None
        return ms * self.env.rnd.uniform(0.9, 1.3) + f.get("lazy", 0)

    def round(self, chain, router, with_names):
        path, out = self._path(), {}
        byaddr = {a: k for k, a, _ in self.env.boxes}
        for s in chain:
            key = "isp" if s.key == "isp" else byaddr.get(s.addr)
            out[s.key] = self._ask(path[key]) if key in path else None
        for k in core.OUT:
            out[k] = None if "dead" in self.env.faults(k) else self._ask(path["out"])
        if with_names:
            names = self.env.faults("names")
            tries = [self._ask(path["out"]) for _ in range(3)]
            ms = next((x for x in tries if x is not None), None)
            out["dnsd"] = ms
            if router:
                out["dnsr"] = None if "dead" in names or ms is None else ms + names.get("slow", 0)
        return out

    def look(self):
        path = self._path()
        return [(n + 1, a if path[k][0] and "hidden" not in path[k][3] else None)
                for n, (k, a, _) in enumerate(self.env.boxes)] + \
               ([(len(self.env.boxes) + 1, "203.0.113.9")] if path["out"][0] else [])


class World:
    """Everything the App asks the real world for."""

    def __init__(self, faults=(), boxes=BOXES, clock_ok=True, wrong_by=0, sync_after=30, seed=1,
                 speeds=None):
        self.t, self.real0 = 40.0, REAL - 40.0
        self.list, self.boxes, self.rnd = list(faults), list(boxes), random.Random(seed)
        self.clock_ok, self.wrong_by, self.sync_after = clock_ok, wrong_by, sync_after
        self.online = 0
        self.plugged, self.no_route, self.prober = True, False, Prober(self)
        self.speeds = speeds or (lambda minute: (30.0, 28.0))
        self.asked_speed = []

    def minute(self):
        return (self.t + self.real0 - REAL) / 60

    def faults(self, key):
        m, out = self.minute(), {}
        for a, b, what, val in self.list:
            k, kind = what.split(".")
            if a <= m < b and k == key:
                out[kind] = val
        return out

    def now(self):
        return self.t

    def route(self):
        return (self.boxes[0][1], "eth0") if self.plugged and not self.no_route else (None, None)

    def cable(self, port):
        return self.plugged

    def clock_set(self):
        return self.clock_ok

    def offset(self):
        return self.real0 + (0 if self.clock_ok else self.wrong_by)

    def speed_test(self, left_d, left_u, done):
        d, u = self.speeds(self.minute())
        self.asked_speed.append((self.minute(), left_d, left_u))
        done({"down": d, "up": u, "used_d": min(left_d, int(d * 1e6)), "used_u": min(left_u, 5000000)})

    def pass_time(self, s=10):
        self.t += s
        if not self.clock_ok:           # the clock gets set a little after the internet is there
            ok = self.prober._path()["out"][0] and self.route()[0] is not None
            self.online = self.online + s if ok else 0
            self.clock_ok = self.online >= self.sync_after

    def reboot(self, off_s=60, wrong_by=-3600 * 5):
        """The board itself starts again: counter at zero, clock wrong."""
        real = self.t + self.real0 + off_s
        self.t = 40.0
        self.real0 = real - self.t
        self.clock_ok, self.wrong_by, self.online = False, wrong_by, 0


def app(world, d, **kw):
    kw.setdefault("with_speed", False)
    kw.setdefault("say", lambda x: None)
    return App(world, str(d) + "/card", str(d) + "/ram", **kw)


def run(a, minutes, each=None):
    for _ in range(int(minutes * 6)):
        a.round()
        if each:
            each(a)
        a.env.pass_time()


def events(a):
    """[(first minute, length, state, blame)] counted from the start of the pretend time"""
    z = REAL // 60
    return [(e["start"] - z, e["end"] - e["start"], e["state"], e["blame"]) for e in a.mon.events()]
