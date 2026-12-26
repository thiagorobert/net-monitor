"""The main loop: one round every 10 seconds, forever."""
import argparse
import json
import os
import random
import select
import signal
import socket
import threading
import time

from . import clock, core, leds, probes, speed, store, web

FLUSH_S = 600               # write to the card every 10 minutes
LOOK_S = 6 * 3600           # look at the chain again


class Env:
    """The real world. The tests put a pretend one in its place."""

    def __init__(self):
        self.prober = probes.Prober()
        # A pipe, not threading.Event: two signals in a row would lock an Event up for good.
        self._stopping = False
        self._wake, self._bell = os.pipe()
        os.set_blocking(self._bell, False)

    now = staticmethod(probes.now)
    route = staticmethod(probes.default_route)
    cable = staticmethod(probes.cable_in)
    clock_set = staticmethod(clock.is_set)
    offset = staticmethod(clock.offset)

    def sleep(self, s):
        if not self._stopping:
            select.select([self._wake], [], [], max(0, s))
        return self._stopping

    def stop(self, *_):
        self._stopping = True
        try:
            os.write(self._bell, b"x")
        except OSError:
            pass

    def speed_test(self, left_d, left_u, done):
        threading.Thread(target=lambda: done(speed.run(left_d, left_u)), daemon=True).start()


class App:
    def __init__(self, env, card, ram, site=None, lights=None, place="", with_speed=True,
                 speed_minute=None, say=print):
        self.env, self.site, self.lights, self.place, self.say = env, site, lights, place, say
        self.store = store.Store(card, ram)
        self.mon = core.Monitor()
        self.tests, self.new_tests = [], []
        self.planner = speed.Planner(random.randrange(4, 30) if speed_minute is None else speed_minute) \
            if with_speed else None
        self.testing, self.test_ended, self.result = False, -99, None
        self.gateway = self.port = None
        self.last_names, self.ask_again = None, False
        self.quiet = {}             # step -> rounds of silence while the internet worked
        self.notes, self.undated = [], []       # router changes: (minute, old, new)
        self.kept_as = None
        self.card_ok, self.marked, self.lights_told = True, False, False
        self.begin = env.now()
        self.last_flush = self.begin
        self.next_look = self.begin
        self.last_minute = None
        self.tidied = None
        self._load()

    # ------------------------------------------------------------ start
    def _load(self):
        mon, saved = self.mon, self.store.load_chain()
        clock_ok = self.store.clock_marked() or self.env.clock_set()
        now_t = int((self.env.now() + self.env.offset()) // 60) if clock_ok else self.store.newest()
        mon.runs, fine, self.tests = self.store.load(now_t)
        for m in fine:
            mon.learn(m.stats)
        minutes, tests, dated = self.store.kept()
        self.tests += tests
        self.new_tests = list(tests)
        for m in minutes:
            mon.unsaved.append(m)
            core.add_minute(mon.runs if dated else mon.early, m)
        if clock_ok:
            if dated:
                mon.offset = self.env.offset()
            self._clock()
        mon.router_names = bool(saved.get("router_names"))
        self.gateway, self.port = self.env.route()
        self.notes = self.store.notes()
        old = store.steps(saved)
        if old:                         # a router other than last time shows in the first round
            mon.chain, self.gateway = old, old[0].addr
        else:
            mon.chain = core.expected_chain(self.gateway)
        self.say("started: clock %s, router %s, %d minutes taken over from before the restart"
                 % ("set" if clock_ok else "not set yet", self.gateway, len(minutes)))

    def _clock(self):
        self.mon.set_offset(self.env.offset())
        if not self.marked:
            self.marked = True
            self.store.mark_clock()

    # ------------------------------------------------------------ one round
    def round(self):
        env, mon = self.env, self.mon
        t = env.now()
        gw, port = env.route()
        if gw and gw != self.gateway:
            self._new_router(t, gw)
        self.port = port or self.port
        connected = gw is not None and env.cable(self.port)

        minute = int(t // 60)
        with_names, self.last_names = minute != self.last_names, minute
        if connected:
            rnd = env.prober.round(mon.chain, self.gateway, with_names or self.ask_again)
        else:
            rnd = dict.fromkeys([s.key for s in mon.chain] + list(core.OUT), None)
            rnd["off"] = True
        if "dnsr" in rnd:
            self.ask_again = mon.router_names and \
                (rnd["dnsr"] is None or rnd["dnsr"] >= core.NAME_SLOW_MS)
        if self.testing or t - self.test_ended < 3:
            rnd["busy"] = True
        was = mon.now.state if mon.now else None
        mon.add_round(t, rnd)
        outside = any(rnd.get(k) is not None for k in core.OUT)

        # look at the chain again?
        if outside and was in (core.DOWN, core.OFF) and mon.now.state not in (core.DOWN, core.OFF):
            self.next_look = min(self.next_look, t)
        for s in mon.chain:
            self.quiet[s.key] = self.quiet.get(s.key, 0) + 1 if outside and rnd.get(s.key) is None else 0
            if self.quiet[s.key] == 30:
                self.next_look = min(self.next_look, t)
        if connected and t >= self.next_look:
            self._look(outside)
            self.next_look = t + (LOOK_S if outside else 300)

        # clock
        if mon.offset is None:
            if env.clock_set():
                self._clock()
        elif minute != self.last_minute:
            self._clock()
        if self.undated and mon.offset is not None:
            self._date_notes()

        self._speed(t, outside)
        if minute != self.last_minute:
            self.last_minute = minute
            self._minute(t)
        if t - self.last_flush >= FLUSH_S:
            self.flush()
        self._publish_now(t, rnd)
        if self.lights:
            self.lights.show(mon.steps_ok())
            if self.lights.problem and not self.lights_told:
                self.lights_told = True
                self.say(self.lights.problem)
        for line in mon.log:
            self.say(line)
        mon.log = []

    def _new_router(self, t, gw):
        mon, old = self.mon, self.gateway
        self.gateway, self.next_look, self.quiet = gw, t, {}
        if old is None:                     # the very first one
            mon.chain = core.expected_chain(gw)
            return
        self.say("router changed: %s -> %s" % (old, gw))
        mon.new_router(core.expected_chain(gw), mon.chain[0].key if mon.chain else "")
        self.kept_as = None
        self.undated.append((t, old, gw))

    def _date_notes(self):
        for t, old, new in self.undated:
            rec = (self.mon.minute_of(t), old, new)
            self.notes = (self.notes + [rec])[-20:]
            try:
                self.store.note(rec[0], "router %s %s" % (old, new))
            except OSError as e:
                self.say("can't write to the card: %s" % e)
        self.undated = []

    def _look(self, outside):
        hops = self.env.prober.look()
        new = core.pick_chain(self.mon.chain, hops, self.gateway, outside)
        if [(s.key, s.ttl) for s in new] != [(s.key, s.ttl) for s in self.mon.chain]:
            self.say("chain: " + " > ".join("%s %s" % (s.key, s.addr) for s in new))
            self.mon.chain = new
        if outside:
            self.store.save_chain(self.mon.chain, self.mon.router_names)

    # ------------------------------------------------------------ speed test
    def busy(self):
        """Is somebody using the line hard? All we can see is raised or lost pings."""
        r = list(self.mon.recent)
        extra = []
        for k in core.OUT:
            v = [x[k] for x in r if x.get(k) is not None]
            if len(v) >= max(3, len(r) - 1):
                extra.append(sorted(v)[len(v) // 2] - self.mon.usual.get(k, 30))
        return not extra or min(extra) > 30

    def _speed(self, t, outside):
        if self.planner is None or self.mon.offset is None:
            return
        wall = t + self.mon.offset
        if self.planner.hour is None:       # after a restart: was this hour's test done already?
            self.planner.reset(int(wall // 3600))
            self.planner.done = bool(self.tests) and self.tests[-1][0] // 60 >= wall // 3600
        if self.result is not None:
            res, self.result = self.result, None
            self.testing, self.test_ended = False, t
            usual, last = speed.usual_speed(self.tests), self.last_speed()
            self._add_test((int(wall // 60), res["down"], res["up"], "" if res["down"] else "failed"))
            self.planner.result(wall, res, usual, last and last[1])
        if self.testing or len(self.mon.recent) < 6:
            return
        todo = self.planner.due(wall, self.mon.now.state if outside else core.DOWN, self.busy())
        if todo == "skip":
            self._add_test((int(wall // 60), None, None, "busy"))
        elif todo == "test":
            self.testing = True
            self.env.speed_test(self.planner.left_d, self.planner.left_u,
                                lambda res: setattr(self, "result", res))

    def _add_test(self, rec):
        self.tests.append(rec)
        self.new_tests.append(rec)
        self.tests = [x for x in self.tests if x[0] > rec[0] - 8 * 1440]

    # ------------------------------------------------------------ minute, card
    def _minute(self, t):
        # Usually only the last minute is new: add it instead of writing everything again.
        u, dated = self.mon.unsaved, self.mon.offset is not None
        same = (dated, len(self.new_tests), u[0].t if u else None)
        if self.kept_as and self.kept_as[0] == same and len(u) >= self.kept_as[1]:
            self.store.keep_more(u[self.kept_as[1]:])
        else:
            self.store.keep(u, self.new_tests, dated)
        self.kept_as = (same, len(u))
        self._publish_day(t)

    def flush(self):
        self.last_flush = self.env.now()
        mon = self.mon
        if mon.offset is None or not (mon.unsaved or self.new_tests):
            return
        try:
            self.store.append(mon.unsaved, self.new_tests)
            mon.unsaved, self.new_tests = [], []
            self.card_ok = True
            self.store.keep([], [], True)
            self.kept_as = None
            today = mon.minute_of(self.env.now())
            if self.tidied != today // 1440:
                self.tidied = today // 1440
                self.store.tidy(today)
        except OSError as e:
            if self.card_ok:
                self.say("can't write to the card: %s" % e)
            self.card_ok = False

    def finish(self):
        self.mon._close()
        self.flush()
        self.store.keep(self.mon.unsaved, self.new_tests, self.mon.offset is not None)
        if self.lights:
            self.lights.restore()
        self.say("stopped")

    # ------------------------------------------------------------ for the page
    def _publish_now(self, t, rnd):
        if not self.site:
            return
        mon, v = self.mon, self.mon.now
        rows = [{"key": s.key, "addr": s.addr, "ms": _r(rnd.get(s.key)), "usual": _r(mon.usual.get(s.key))}
                for s in mon.chain]
        outs = [rnd[k] for k in core.OUT if rnd.get(k) is not None]
        usual = [mon.usual[k] for k in core.OUT if k in mon.usual]
        rows.append({"key": "out", "ms": _r(min(outs)) if outs else None,
                     "usual": _r(min(usual)) if usual else None})
        asked = [x for x in mon.recent if "dnsr" in x]
        if asked and mon.router_names:
            rows.append({"key": "names", "ms": _r(asked[-1]["dnsr"])})
        now_min = mon.minute_of(t)
        self.site.put("now", _json({
            "place": self.place, "boxes": [b._asdict() for b in core.KNOWN], "clock": mon.offset is not None, "t": t + (mon.offset or 0),
            "state": v.state if v else "?", "blame": v.blame if v else "",
            "since": round(t - mon.since) if v and mon.since is not None else None,
            "up": round(t - self.begin), "steps": rows, "card": self.card_ok, "testing": self.testing,
            "slow_speed": mon.offset is not None and speed.slow_now(self.tests, now_min),
            "speed": self.last_speed(), "usual_speed": _r(speed.usual_speed(self.tests))}))

    def last_speed(self):
        done = [x for x in self.tests if x[1] is not None]
        return done[-1] if done else None

    def _publish_day(self, t):
        if not self.site:
            return
        mon = self.mon
        end = mon.minute_of(t) if mon.offset is not None else (mon.runs[-1].t1 if mon.runs else 0)
        runs = [r for r in mon.runs if r.t1 > end - 25 * 60]
        early = {"now": int(t // 60), "runs": mon.early} if mon.offset is None else None
        self.site.put("day", _json({
            "t": end, "runs": runs, "early": early, "events": mon.events()[-12:],
            "notes": self.notes[-6:],
            "oldest": next((r.t0 for r in mon.runs if r.state != core.OFF), None), "tests": self.tests}))

    # ------------------------------------------------------------ the loop
    def run(self):
        nxt = self.env.now()
        while True:
            self.round()
            tell_systemd("READY=1\nWATCHDOG=1")
            nxt += core.ROUND_S
            now = self.env.now()
            if nxt < now:                   # fell behind: leave rounds out, don't hurry
                nxt = now
            if self.env.sleep(nxt - now):
                break
        self.finish()


def _r(x):
    return None if x is None else round(x, 1)


def _json(x):
    return json.dumps(x, separators=(",", ":")).encode()


def tell_systemd(text):
    path = os.environ.get("NOTIFY_SOCKET")
    if path:
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
                s.sendto(text.encode(), "\0" + path[1:] if path[0] == "@" else path)
        except OSError:
            pass


def main():
    a = argparse.ArgumentParser(prog="netmon", description="Watches the internet at home.")
    a.add_argument("--card", required=True, help="folder for the data")
    a.add_argument("--ram", required=True, help="folder in RAM for what isn't written yet")
    a.add_argument("--port", type=int, default=8080)
    a.add_argument("--listen", default="0.0.0.0", help="address for the page")
    a.add_argument("--place", default="", help="where this one stands, shown on the page")
    a.add_argument("--boxes", default="", help='names for your boxes, in the order of the way out: "key=address=name=link; ..."')
    a.add_argument("--no-speed", action="store_true")
    o = a.parse_args()
    for x in core.know(o.boxes):
        print("boxes: can't read this one, left out: " + x, flush=True)
    env = Env()
    for s in (signal.SIGTERM, signal.SIGINT):
        signal.signal(s, env.stop)
    site = web.Site(o.card)
    app = App(env, o.card, o.ram, site, leds.Leds(), o.place, not o.no_speed,
              say=lambda x: print(x, flush=True))
    app.say("pings through: " + env.prober.how)
    web.serve(o.port, site, o.listen)
    app.run()
