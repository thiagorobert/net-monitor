"""Storage, speed test planning, LEDs, web page, name and hop packets."""
import json
import os
import socket
import struct
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

from netmon import core, leds, probes, speed, store, web
from tests import sim


class Tmp(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.d = d.name


class Card(Tmp):
    def test_writes_only_every_ten_minutes(self):
        w, writes = sim.World(), []
        a = sim.app(w, self.d)
        real = a.store.append
        a.store.append = lambda m, t: (writes.append(w.minute()), real(m, t))
        sim.run(a, 125)
        self.assertEqual(len(writes), 12)

    def test_half_written_line_after_a_power_cut(self):
        w = sim.World()
        a = sim.app(w, self.d)
        sim.run(a, 30)
        a.finish()
        name = [n for n in os.listdir(self.d + "/card") if store.DAY_FILE.match(n)][0]
        with open(self.d + "/card/" + name, "r+b") as f:
            f.truncate(os.path.getsize(f.name) - 25)
        b = sim.app(w, self.d)
        sim.run(b, 30)
        b.finish()
        with open(self.d + "/card/" + name) as f:
            good = [store.parse(x) for x in f]
        self.assertEqual(sum(m is None for m in good), 1)
        self.assertGreaterEqual(len(good), 59)

    def test_garbage_in_a_file(self):
        w = sim.World()
        a = sim.app(w, self.d)
        sim.run(a, 30)
        a.finish()
        name = [n for n in os.listdir(self.d + "/card") if store.DAY_FILE.match(n)][0]
        with open(self.d + "/card/" + name, "ab") as f:
            f.write(b"\0\0\0\xff\xfe garbage\n12 Q -\n1798000000 F\n")
        b = sim.app(w, self.d)          # must start
        sim.run(b, 5)
        self.assertGreaterEqual(sum(r.t1 - r.t0 for r in b.mon.runs), 30)

    def test_full_or_read_only_card(self):
        w, said = sim.World(), []
        a = sim.app(w, self.d, say=said.append)
        real = a.store.append

        def broken(m, t):
            raise OSError(30, "Read-only file system")
        a.store.append = broken
        sim.run(a, 45)
        self.assertFalse(a.card_ok)
        self.assertEqual(sum("can't write" in s for s in said), 1)
        self.assertGreaterEqual(len(a.mon.unsaved), 43)
        a.store.append = real
        sim.run(a, 11)
        self.assertTrue(a.card_ok)
        self.assertLessEqual(len(a.mon.unsaved), 10)

    def test_a_year_of_minutes_fits(self):
        w = sim.World()
        a = sim.app(w, self.d)
        sim.run(a, 240)
        a.finish()
        size = sum(os.path.getsize(self.d + "/card/" + n) for n in os.listdir(self.d + "/card"))
        self.assertLess(size / 240 * 525600 / 1e6, 120)

    def test_old_days_are_deleted(self):
        s = store.Store(self.d + "/c", self.d + "/r")
        for n in ("2025-01-01.txt", "2026-12-24.txt", "speed-2025.txt", "chain.json"):
            open(self.d + "/c/" + n, "w").close()
        s.tidy(sim.REAL // 60)
        self.assertEqual(sorted(os.listdir(self.d + "/c")), ["2026-12-24.txt", "chain.json", "speed-2025.txt"])


class Speed(Tmp):
    def go(self, minutes, faults=(), **kw):
        self.w = sim.World(faults, **kw)
        self.a = sim.app(self.w, self.d, with_speed=True, speed_minute=10)
        sim.run(self.a, minutes)
        return self.w.asked_speed

    def test_once_an_hour(self):
        self.assertEqual(len(self.go(60 * 12)), 12)
        self.a.finish()
        b = sim.app(self.w, self.d, with_speed=True, speed_minute=10)
        self.assertEqual(len(b.tests), 12)

    def test_restart_does_not_test_again_in_the_same_hour(self):
        self.go(75)
        for _ in range(3):
            self.a.finish()
            self.a = sim.app(self.w, self.d, with_speed=True, speed_minute=12)
            sim.run(self.a, 3)
        self.assertEqual(len(self.w.asked_speed), 2)
        sim.run(self.a, 60)
        self.assertEqual(len(self.w.asked_speed), 3)

    def test_waits_while_busy_then_skips(self):
        asked = self.go(180, [(60, 78, "out.slow", 60), (120, 180, "out.slow", 60)])
        self.assertEqual([int(x[0] // 60) for x in asked], [0, 1])
        self.assertGreaterEqual(asked[1][0], 78)
        self.assertEqual([t[3] for t in self.a.tests], ["", "", "busy"])

    def test_not_while_down(self):
        asked = self.go(60, [(5, 40, "isp.dead", 1)])
        self.assertEqual(len(asked), 1)
        self.assertGreaterEqual(asked[0][0], 40)

    def test_slow_speed_is_checked_once_and_shown(self):
        asked = self.go(60 * 12 + 30, speeds=lambda m: (1.6, 20.0) if m > 600 else (30.0, 28.0))
        by_hour = {}
        for m, d, u in asked:
            by_hour.setdefault(int(m // 60), []).append((d, u))
        self.assertEqual([len(by_hour[h]) for h in (9, 10, 11)], [1, 2, 1])
        self.assertEqual(by_hour[10][1][1], 0)          # the upload allowance was used up
        self.assertFalse(speed.slow_now(self.a.tests[:11], self.a.tests[10][0]))
        self.assertTrue(speed.slow_now(self.a.tests, self.a.tests[-1][0] + 5))

    def test_hourly_allowance(self):
        p = speed.Planner(0)
        p.reset(1)
        self.assertEqual(p.due(3600 * 1 + 10, "F", False), "test")
        p.result(3610, {"down": 2.0, "up": 5.0, "used_d": 2 * 10**6, "used_u": 4 * 10**6}, 30)
        self.assertFalse(p.done)
        self.assertIsNone(p.due(3700, "F", False))
        self.assertEqual(p.due(3920, "F", False), "test")
        self.assertEqual((p.left_d, p.left_u), (8 * 10**6, 10**6))
        p.result(3920, {"down": 2.0, "up": 5.0, "used_d": 10**6, "used_u": 10**6}, 30)
        self.assertTrue(p.done)

    def test_rate_leaves_out_the_warm_up(self):
        marks = [(0, 0), (0.8, 100000)] + [(0.8 + i / 10, 100000 + i * 125000) for i in range(1, 21)]
        self.assertAlmostEqual(speed._rate(marks), 10, delta=0.01)


class Lights(Tmp):
    def test_leds(self):
        for i in range(4):
            os.makedirs(self.d + "/beaglebone:green:usr%d" % i)
            for f, v in (("trigger", "none [mmc0] heartbeat" if i else "none mmc0 [heartbeat]"), ("brightness", "0")):
                with open(self.d + "/beaglebone:green:usr%d/%s" % (i, f), "w") as h:
                    h.write(v)

        def state():
            return [tuple(store._read(self.d + "/beaglebone:green:usr%d/%s" % (i, f))
                          for f in ("trigger", "brightness")) for i in range(4)]
        led = leds.Leds(self.d)
        led.show(None)
        self.assertEqual([s[0] for s in state()], ["heartbeat", "none", "none", "none"])
        for n in range(5):
            led.show(n)
            self.assertEqual(state(), [("none", "1" if i < n else "0") for i in range(4)])
        self.assertIsNone(led.problem)
        os.chmod(self.d + "/beaglebone:green:usr2/trigger", 0o444)
        led.show(None)
        self.assertIn("can't switch", led.problem)
        os.chmod(self.d + "/beaglebone:green:usr2/trigger", 0o644)
        led.show(None)                      # tried again by itself
        self.assertIsNone(led.problem)
        self.assertEqual([s[0] for s in state()], ["heartbeat", "none", "none", "none"])
        led.restore()
        self.assertEqual([s[0] for s in state()], ["heartbeat", "mmc0", "mmc0", "mmc0"])


class Web(Tmp):
    def setUp(self):
        super().setUp()
        self.site = web.Site(self.d)
        with open(self.d + "/2026-12-20.txt", "w") as f:
            f.write("1 F - x=1/1/1/1\n")
        with open(self.d + "/chain.json", "w") as f:
            f.write("{}")
        self.s = web.serve(0, self.site, "127.0.0.1", 0.05)
        self.addCleanup(self.s.server_close)
        self.addCleanup(self.s.shutdown)
        self.base = "http://127.0.0.1:%d" % self.s.server_port

    def code(self, path):
        try:
            with urllib.request.urlopen(self.base + path, timeout=5) as r:
                return r.status, r.read(), r.headers
        except urllib.error.HTTPError as e:
            with e:
                return e.code, b"", e.headers

    def test_paths(self):
        self.assertEqual(self.code("/")[0], 200)
        self.assertEqual(self.code("/api/now")[0], 503)
        self.site.put("now", b'{"a":1}')
        c, body, h = self.code("/api/now")
        self.assertEqual((c, json.loads(body), h["X-Age"]), (200, {"a": 1}, "0"))
        self.assertEqual(self.code("/data/")[1], b"2026-12-20.txt\n")
        self.assertEqual(self.code("/data/2026-12-20.txt")[0], 200)
        for p in ("/data/chain.json", "/data/../chain.json", "/data/%2e%2e/x", "/etc/passwd", "/data/2026-01-01.txt"):
            self.assertEqual(self.code(p)[0], 404, p)

    def test_page_uses_nothing_from_outside(self):
        text = self.site.page.decode()
        for bad in ("https://", "http://", "@import", "src=", "<link rel=\"style"):
            self.assertNotIn(bad, text.replace("http://www.w3.org/2000/svg", ""))

    def test_many_hanging_visitors(self):
        hang = [socket.create_connection(("127.0.0.1", self.s.server_port)) for _ in range(30)]
        try:
            self.assertLessEqual(threading.active_count(), web.Server.MAX + 4)
        finally:
            for h in hang:
                h.close()

    def test_real_app_fills_the_page(self):
        w = sim.World([(20, 27, "isp.dead", 1)])
        a = sim.app(w, self.d + "/x", site=self.site, with_speed=True, speed_minute=5)
        sim.run(a, 24)
        now, day = (json.loads(self.code("/api/" + x)[1]) for x in ("now", "day"))
        self.assertEqual((now["state"], now["blame"]), ("D", "isp"))
        self.assertAlmostEqual(now["since"], 240, delta=30)
        self.assertEqual(day["events"][-1]["blame"], "isp")
        self.assertEqual(day["tests"][0][1], 30.0)


class Packets(unittest.TestCase):
    def test_checksum(self):
        pkt = struct.pack("!BBHHH", 8, 0, 0, 7, 9) + b"abc"
        full = struct.pack("!BBHHH", 8, 0, probes.checksum(pkt), 7, 9) + b"abc"
        self.assertEqual(probes.checksum(full), 0)

    def server(self, reply):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.bind(("127.0.0.1", 0))
        self.addCleanup(s.close)
        real = socket.socket.connect

        class Redirect(probes.NameLookup):
            pass
        sock_connect = lambda sk, addr: real(sk, s.getsockname())
        import unittest.mock as mock
        with mock.patch.object(probes.socket.socket, "connect", sock_connect):
            q = Redirect("127.0.0.1", "example.com")
        self.addCleanup(q.close)
        data, peer = s.recvfrom(512)
        s.sendto(reply(data), peer)
        return data, q.collect()

    def test_name_lookup(self):
        ok = lambda d: d[:2] + b"\x81\x80\0\1\0\1\0\0\0\0" + d[12:] + b"\xc0\x0c\0\1\0\1\0\0\0\x3c\0\4\1\2\3\4"
        data, got = self.server(ok)
        self.assertIn(b"\7example\3com\0\0\1\0\1", data)
        self.assertTrue(got)
        self.assertFalse(self.server(lambda d: d[:2] + b"\x81\x82\0\1\0\0\0\0\0\0" + d[12:])[1])   # "server failed"
        self.assertFalse(self.server(lambda d: b"zz" + ok(d)[2:])[1])                                # not ours


class Runs(unittest.TestCase):
    def test_late_and_double_minutes(self):
        runs = []
        for t, s in [(10, "F"), (11, "F"), (12, "D"), (13, "F"), (11, "D"), (5, "F"), (12, "F")]:
            core.add_minute(runs, core.Minute(t, s, "isp" if s == "D" else "", ("main",)))
        self.assertEqual([(r.t0, r.t1, r.state) for r in runs],
                         [(5, 6, "F"), (10, 11, "F"), (11, 12, "D"), (12, 13, "F"), (13, 14, "F")])


if __name__ == "__main__":
    unittest.main()
