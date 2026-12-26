import os
import tempfile
import unittest

from tests import sim
from netmon import store


class Clock(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.d = d.name

    def lines(self):
        out = []
        for n in sorted(os.listdir(self.d + "/card")):
            if store.DAY_FILE.match(n):
                with open(self.d + "/card/" + n) as f:
                    out += [store.parse(x) for x in f]
        return out

    def check_card(self, first, last, restarts=1):
        """Every stored minute is a real one. Only the minute of a restart may be there twice
        (the later line counts)."""
        t = [m.t - sim.REAL // 60 for m in self.lines()]
        self.assertLessEqual(len(t) - len(set(t)), restarts)
        self.assertTrue(all(first - 1 <= x <= last + 1 for x in t), (min(t), max(t)))
        return t

    def test_nothing_stored_before_the_clock_is_set_then_corrected(self):
        w = sim.World([(0, 45, "isp.dead", 1)], clock_ok=False, wrong_by=-86400 * 30)
        a = sim.app(w, self.d)
        sim.run(a, 44)
        self.assertEqual(self.lines(), [])
        self.assertEqual(sim.events(a), [])
        self.assertAlmostEqual((w.t - a.mon.since) / 60, 44, delta=1)
        sim.run(a, 30)
        a.finish()
        self.assertGreaterEqual(len(self.check_card(0, 74, 0)), 72)
        (s, n, st, b), = sim.events(a)
        self.assertEqual((st, b), ("D", "isp"))
        self.assertLessEqual(abs(s) + abs(n - 45), 2)

    def test_clock_jump_forward_and_back(self):
        for jump in (7200, -7200, 90, -90):
            with self.subTest(jump):
                self.setUp()
                w = sim.World()
                a = sim.app(w, self.d)
                w.real0 += jump             # the first hour runs on a wrong clock
                sim.run(a, 65)
                w.real0 -= jump
                sim.run(a, 60)
                a.finish()
                self.assertEqual(sim.events(a), [])
                t = [m.t - sim.REAL // 60 for m in self.lines()]
                self.assertEqual(len([x for x in set(t) if 66 <= x < 124]), 58)
                self.assertEqual(a.mon.runs, sorted(a.mon.runs))

    def test_program_restart_in_an_outage(self):
        w = sim.World([(20, 60, "upper.dead", 1)])
        a = sim.app(w, self.d)
        sim.run(a, 40)
        a.finish()
        w.pass_time(30)
        b = sim.app(w, self.d)
        sim.run(b, 10)
        self.assertAlmostEqual((w.t - b.mon.since) / 60, 30.5, delta=1)
        sim.run(b, 30)
        (s, n, st, bl), = sim.events(b)
        self.assertEqual((st, bl), ("D", "upper"))
        self.assertLessEqual(abs(s - 20) + abs(n - 40), 2)

    def test_program_killed_loses_at_most_a_minute(self):
        w = sim.World([(20, 60, "upper.dead", 1)])
        a = sim.app(w, self.d)
        sim.run(a, 47)                      # no finish(): killed
        b = sim.app(w, self.d)
        sim.run(b, 30)
        b.finish()
        self.assertGreaterEqual(len(self.check_card(0, 77)), 75)
        self.assertEqual(len(sim.events(b)), 1)

    def test_board_restart_in_an_outage_with_a_wrong_clock(self):
        w = sim.World([(20, 90, "isp.dead", 1)])
        a = sim.app(w, self.d)
        sim.run(a, 40)
        a.finish()
        os.remove(self.d + "/ram/unsaved.txt")      # RAM is empty after a real restart
        os.remove(self.d + "/ram/clock-set")
        w.reboot(120)
        b = sim.app(w, self.d)
        before = len(self.lines())
        sim.run(b, 40)
        self.assertEqual(len(self.lines()), before)
        self.assertEqual(b.mon.now.state, "D")
        sim.run(b, 30)
        b.finish()
        self.check_card(0, 113)
        (s, n, st, bl), = sim.events(b)
        self.assertEqual((st, bl), ("D", "isp"))
        self.assertLessEqual(abs(s - 20) + abs(n - 70), 2)

    def test_program_restart_before_the_clock_is_set(self):
        w = sim.World([(0, 60, "isp.dead", 1)], clock_ok=False, wrong_by=-86400)
        a = sim.app(w, self.d)
        sim.run(a, 30)
        a.finish()
        self.assertEqual(self.lines(), [])
        b = sim.app(w, self.d)
        sim.run(b, 50)
        b.finish()
        self.assertGreaterEqual(len(self.check_card(0, 80)), 77)
        (s, n, _, _), = sim.events(b)
        self.assertLessEqual(abs(s) + abs(n - 60), 2)

    def test_kept_minutes_of_another_start_are_ignored(self):
        w = sim.World([(0, 60, "isp.dead", 1)], clock_ok=False)
        a = sim.app(w, self.d)
        sim.run(a, 10)
        a.finish()
        p = self.d + "/ram/unsaved.txt"
        with open(p) as f:
            text = f.read().split(" ", 1)[1]
        with open(p, "w") as f:
            f.write("another-boot " + text)
        self.assertEqual(sim.app(w, self.d).mon.unsaved, [])


if __name__ == "__main__":
    unittest.main()
