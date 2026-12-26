import json
import os
import tempfile
import unittest

from tests import sim
from netmon import core


class Faults(unittest.TestCase):
    def go(self, faults, minutes=60, **kw):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.w = sim.World(faults, **kw)
        self.a = sim.app(self.w, self.dir.name)
        self.seen = []
        sim.run(self.a, minutes, lambda a: self.seen.append(
            (round(self.w.minute(), 2), a.mon.now, a.mon.steps_ok())))
        return sim.events(self.a)

    def near(self, ev, start, length, state, blame):
        self.assertEqual(len(ev), 1, ev)
        s, n, st, b = ev[0]
        self.assertEqual((st, b), (state, blame))
        self.assertLessEqual(abs(s - start), 1, ev)
        self.assertLessEqual(abs(n - length), 1, ev)

    def test_quiet_day(self):
        self.assertEqual(self.go([], 600), [])
        self.assertEqual([s.key for s in self.a.mon.chain], ["main", "upper", "modem", "isp"])

    def test_each_step_dead(self):
        for n, (key, blame) in enumerate([("main", "main"), ("upper", "upper"), ("modem", "modem"),
                                          ("isp", "isp"), ("out", "beyond")]):
            with self.subTest(key):
                self.near(self.go([(20, 27, key + ".dead", 1)]), 20, 7, "D", blame)
                during = [x for x in self.seen if 21 <= x[0] < 27]
                self.assertTrue(all(x[1] == core.Verdict("D", blame) for x in during), during[:3])
                self.assertTrue(all(x[2] == n for x in during))       # LEDs: so many steps work
                self.assertEqual(self.seen[-1][1].state, "F")
                self.assertIsNone(self.seen[-1][2])

    def test_down_is_seen_within_half_a_minute_and_fine_soon_after(self):
        self.go([(20, 27, "isp.dead", 1)])
        first = next(x[0] for x in self.seen if x[1] and x[1].state == "D")
        self.assertLessEqual(first, 20.51)
        after = [x[1].state for x in self.seen if x[0] >= 27.01]
        self.assertEqual(set(after), {"F"})         # no flicker to "slow" while recovering

    def test_cable_out(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        w = sim.World()
        a = sim.app(w, d.name)
        sim.run(a, 20)
        w.plugged = False
        sim.run(a, 60)
        self.assertEqual((a.mon.now, a.mon.steps_ok()), (core.Verdict("N", ""), 0))
        self.assertAlmostEqual((w.t - a.mon.since) / 60, 60, delta=1)
        w.plugged = True
        sim.run(a, 1.5)
        self.assertEqual(a.mon.now.state, "F")
        sim.run(a, 5)
        self.near(sim.events(a), 20, 60, "N", "")       # listed, but not as an outage
        self.assertEqual(sum(r.t1 - r.t0 for r in a.mon.runs if r.state in "DS"), 0)
        self.assertEqual(a.notes, [])

    def test_each_step_slow(self):
        for key, blame in [("main", "main"), ("upper", "upper"), ("modem", "modem"), ("isp", "isp"),
                           ("out", "beyond")]:
            with self.subTest(key):
                self.near(self.go([(20, 30, key + ".slow", 250)]), 20, 10, "S", blame)

    def test_choppy_link_between_the_floors(self):
        ev = self.go([(20, 40, "upper.loss", 0.6)])
        self.assertEqual(len(ev), 1, ev)
        self.assertEqual(ev[0][3], "upper")

    def test_choppy_link_is_not_blamed_on_names(self):
        for seed in range(8):
            ev = self.go([(20, 120, "upper.loss", 0.45)], 130, seed=seed)
            self.assertEqual({e[3] for e in ev}, {"upper"}, ev)

    def test_a_few_lost_pings_are_nothing(self):
        ev = self.go([(0, 600, "upper.loss", 0.05)], 600)
        self.assertLessEqual(len(ev), 1, ev)

    def test_lazy_or_silent_boxes_are_not_blamed(self):
        for f in ("upper.lazy", "modem.mute", "isp.mute"):
            with self.subTest(f):
                self.assertEqual(self.go([(20, 50, f, 400)]), [])

    def test_one_outside_address_dead_is_no_outage(self):
        self.assertEqual(self.go([(20, 50, "out1.dead", 1)]), [])

    def test_names(self):
        self.near(self.go([(20, 28, "names.dead", 1)]), 20, 8, "D", "names")
        self.assertEqual(max(x[2] for x in self.seen if x[2] is not None), 4)
        self.near(self.go([(20, 28, "names.slow", 1900)]), 20, 8, "S", "names")

    def test_short_outage_is_not_blamed_on_names(self):
        for s in range(6):          # 20 seconds without internet, at every place in the minute
            ev = self.go([(20 + s / 6, 20 + s / 6 + 0.33, "isp.dead", 1)])
            self.assertEqual([e for e in ev if e[3] == "names"], [], s)

    def test_router_without_name_service(self):
        self.assertEqual(self.go([(0, 60, "names.dead", 1)]), [])

    def test_short_recovery_joins_two_outages(self):
        self.near(self.go([(20, 25, "isp.dead", 1), (27, 30, "isp.dead", 1)]), 20, 10, "D", "isp")
        self.assertEqual(len(self.go([(20, 25, "isp.dead", 1), (35, 40, "isp.dead", 1)])), 2)

    def test_mostly_slow_is_listed_as_slow(self):
        ev = self.go([(20, 40, "isp.slow", 300), (30, 31, "isp.dead", 1)])
        self.near(ev, 20, 20, "S", "isp")
        self.assertGreaterEqual(self.a.mon.events()[0]["down"], 1)

    def test_since(self):
        self.go([(20, 60, "modem.dead", 1)], 50)
        self.assertAlmostEqual((self.w.t - self.a.mon.since) / 60, 30, delta=0.5)


class Chains(unittest.TestCase):
    def start(self, w, **kw):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.d = d.name
        return sim.app(w, d.name, **kw)

    def keys(self, a):
        return [s.key for s in a.mon.chain]

    def test_upstairs(self):
        w = sim.World([(20, 25, "upper.dead", 1)], boxes=sim.BOXES[1:])
        a = self.start(w)
        sim.run(a, 40)
        self.assertEqual(self.keys(a), ["upper", "modem", "isp"])
        self.assertEqual([e[2:] for e in sim.events(a)], [("D", "upper")])

    def test_unknown_router(self):
        w = sim.World([(20, 25, "box1.dead", 1)], boxes=[("box1", "192.168.2.1", 2)] + sim.BOXES[1:])
        a = self.start(w)
        sim.run(a, 40)
        self.assertEqual(self.keys(a), ["box1", "upper", "modem", "isp"])
        self.assertEqual([e[2:] for e in sim.events(a)], [("D", "box1")])

    def test_moved_while_running(self):
        w = sim.World()
        a = self.start(w)
        sim.run(a, 20)
        w.plugged = False
        sim.run(a, 3)
        w.plugged, w.boxes = True, sim.BOXES[1:]
        sim.run(a, 20)
        self.assertEqual(self.keys(a), ["upper", "modem", "isp"])
        self.assertEqual(a.mon.now.state, "F")
        self.assertEqual([e for e in sim.events(a) if e[2] in "DS"], [])
        self.assertEqual([(t - sim.REAL // 60, o, n) for t, o, n in a.notes], [(23, "192.168.1.1", "192.168.0.1")])

    def change(self, dead_from, change_at, fault="main.dead", **kw):
        """The first router goes silent, then the board gets the second one by itself."""
        w = sim.World([(dead_from, change_at, fault, 1)], **kw)
        a = self.start(w)
        sim.run(a, change_at)
        w.boxes = sim.BOXES[1:]
        sim.run(a, 30)
        self.assertEqual((a.mon.now.state, self.keys(a)), ("F", ["upper", "modem", "isp"]))
        self.assertEqual(len(a.notes), 1)
        return a, [e for e in sim.events(a) if e[2] in "DS"]

    def test_router_change_is_no_outage(self):
        for dead in (0, 1, 2, 12, 25):
            for late in (0, 1 / 6, 0.5, 5 / 6):         # at any second of the minute
                with self.subTest((dead, late)):
                    a, ev = self.change(60 - dead + late, 60 + late)
                    self.assertEqual(ev, [])
                    self.assertEqual(sum(r.t1 - r.t0 for r in a.mon.runs if r.state in "DS"), 0)

    def test_router_change_after_the_card_was_written(self):
        a, ev = self.change(40, 65)
        a.finish()
        b = sim.app(a.env, self.d)              # the corrected minutes count after a restart too
        self.assertEqual([e for e in sim.events(b) if e[2] in "DS"], [])
        self.assertEqual(b.notes, a.notes)

    def test_real_outages_before_a_router_change_stay(self):
        _, ev = self.change(20, 80)                             # an hour is not a change-over
        self.assertEqual([e[2:] for e in ev], [("D", "main")])
        _, ev = self.change(50, 60, "isp.dead")                 # the provider's fault
        self.assertEqual([e[2:] for e in ev], [("D", "isp")])

    def test_old_outages_remember_their_network(self):
        a, _ = self.change(20, 80, "upper.dead")
        for days in (0, 4):                                     # fresh, and read back days later
            if days:
                a.finish()
                a.env.t += days * 86400
                a = sim.app(a.env, self.d)
            e = next(e for e in a.mon.events() if e["state"] == "D")
            self.assertTrue({"main", "upper"} <= set(e["keys"]), (days, e))

    def test_router_changed_while_the_board_was_off(self):
        w = sim.World()
        a = self.start(w)
        sim.run(a, 20)
        a.finish()
        w.boxes = sim.BOXES[1:]
        w.reboot(600)
        for f in ("unsaved.txt", "clock-set"):
            os.remove(self.d + "/ram/" + f)
        b = sim.app(w, self.d)
        sim.run(b, 20)
        self.assertEqual(self.keys(b), ["upper", "modem", "isp"])
        self.assertEqual([(o, n) for _, o, n in b.notes], [("192.168.1.1", "192.168.0.1")])
        self.assertLessEqual(abs(b.notes[0][0] - sim.REAL // 60 - 30), 1)
        self.assertEqual([e for e in sim.events(b) if e[2] in "DS"], [])

    def test_box_in_the_middle_goes_away(self):
        w = sim.World()
        a = self.start(w)
        sim.run(a, 20)
        w.boxes = [sim.BOXES[0], sim.BOXES[2], sim.BOXES[3]]
        sim.run(a, 20)
        self.assertEqual(self.keys(a), ["main", "modem", "isp"])
        self.assertEqual(sim.events(a), [])

    def test_no_claim_about_the_time_without_cable(self):
        """Clock set but no cable for an hour: the page's "No trouble since" starts with the cable."""
        class Site:
            data = {}

            def put(self, name, body):
                self.data[name] = json.loads(body)
        w, site = sim.World(), Site()
        w.plugged = False
        a = self.start(w, site=site)
        sim.run(a, 60)
        self.assertIsNone(site.data["day"]["oldest"])
        w.plugged = True
        sim.run(a, 20)
        self.assertEqual(a.mon.now.state, "F")
        self.assertAlmostEqual(site.data["day"]["oldest"], a.mon.runs[0].t0 + 60, delta=1)

    def test_a_week_without_a_way_into_the_network(self):
        """Fresh board, cable in this computer (link, but no router), clock never set."""
        w = sim.World(clock_ok=False, wrong_by=-86400 * 9)
        w.no_route = True
        a = self.start(w)
        sim.run(a, 7 * 1440)
        self.assertEqual((a.mon.now.state, len(a.mon.unsaved), len(a.mon.early)), ("N", 0, 1))
        self.assertAlmostEqual((w.t - a.mon.since) / 60, 7 * 1440, delta=1)
        self.assertEqual(os.listdir(self.d + "/card"), [])
        w.no_route = False
        sim.run(a, 30)
        a.finish()
        self.assertEqual((a.mon.now.state, sim.events(a), a.notes), ("F", [], []))
        self.assertEqual(self.keys(a), ["main", "upper", "modem", "isp"])
        self.assertAlmostEqual(a.mon.runs[0].t0, sim.REAL // 60, delta=2)

    def test_first_start_while_the_link_is_dead(self):
        w = sim.World([(0, 20, "upper.dead", 1)], clock_ok=False, wrong_by=-9999)
        a = self.start(w)
        sim.run(a, 10)
        self.assertEqual(a.mon.now, core.Verdict("D", "upper"))
        sim.run(a, 20)
        self.assertEqual(self.keys(a), ["main", "upper", "modem", "isp"])
        self.assertEqual(a.mon.now.state, "F")

    def test_dead_box_stays_in_the_chain(self):
        w = sim.World([(20, 400, "modem.dead", 1)])
        a = self.start(w)
        sim.run(a, 399)
        self.assertEqual(self.keys(a), ["main", "upper", "modem", "isp"])

    def test_box_that_does_not_report_itself(self):
        w = sim.World([(0, 400, "upper.hidden", 1)])
        a = self.start(w)
        sim.run(a, 30)
        self.assertIn("upper", self.keys(a))
        self.assertIn("isp", self.keys(a))


class Names(unittest.TestCase):
    """The setting BOXES: names for the page. Everything must work without it too."""

    def setUp(self):
        self.addCleanup(core.know, "; ".join("=".join(b) for b in core.KNOWN))

    def test_reading_the_setting(self):
        self.assertEqual(core.know(" main=192.168.1.1=main router ;up=192.168.0.1=upstairs router=between the floors; modem=10.0.0.1;"), [])
        self.assertEqual([tuple(b) for b in core.KNOWN], [("main", "192.168.1.1", "main router", ""),
                         ("up", "192.168.0.1", "upstairs router", "between the floors"), ("modem", "10.0.0.1", "modem", "")])
        self.assertEqual(core.know(""), [])
        self.assertEqual(core.KNOWN, [])

    def test_typos_are_told_and_left_out(self):
        bad = ["isp=10.0.0.1=x", "Main router", "a=192.168.1", "b=192.168.1.300=x", "c=1.2.3.4=a=b=c", "two words=192.168.1.1=x", "out1=10.0.0.1"]
        self.assertEqual(core.know(";".join(bad) + ";ok=192.168.1.1=fine"), bad)
        self.assertEqual([b.key for b in core.KNOWN], ["ok"])

    def test_without_names(self):
        core.know("")
        with tempfile.TemporaryDirectory() as d:
            a = sim.app(sim.World([(20, 25, "upper.dead", 1)]), d)
            sim.run(a, 40)
            self.assertEqual([s.key for s in a.mon.chain], ["box1", "box2", "isp"])     # 10.0.0.1 could be the provider's
            self.assertEqual([e[2:] for e in sim.events(a)], [("D", "box2")])

    def test_own_router_with_a_provider_like_address(self):
        core.know("")
        hops = [(1, "10.0.0.1"), (2, "10.0.0.2"), (3, "203.0.113.9")]
        self.assertEqual([(s.key, s.addr) for s in core.chain_from_hops(hops, "10.0.0.1")[0]], [("box1", "10.0.0.1"), ("isp", "10.0.0.2")])


if __name__ == "__main__":
    unittest.main()
