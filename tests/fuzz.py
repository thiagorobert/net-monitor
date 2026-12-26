"""Random days: faults, restarts, kills, reboots with a wrong clock, moved cables. Checks that the
history stays in order, times are real, and long outages are found with the right blame."""
import os, random, sys, tempfile, time
from tests import sim
seed0, limit = int(sys.argv[1]), time.time() + float(sys.argv[2])
STEPS = ["main", "upper", "modem", "isp", "out"]; BL = dict(zip(STEPS, STEPS[:4] + ["beyond"]))
n = checked = 0
while time.time() < limit:
    seed = seed0 * 100000 + n; n += 1; r = random.Random(seed)
    with tempfile.TemporaryDirectory() as d:
        faults, m = [], 40
        while m < 900:                                          # outages well apart from each other
            ln = r.randint(4, 40); faults.append((m, m + ln, r.choice(STEPS) + ".dead", 1)); m += ln + r.randint(45, 160)
        w = sim.World(faults, seed=seed); a = sim.app(w, d, with_speed=True, speed_minute=r.randint(4, 29)); acts = []
        holes = []                                              # when the board itself wasn't measuring
        try:
            while w.minute() < 1000:
                sim.run(a, r.randint(1, 90)); what = r.choice(["", "", "stop", "kill", "reboot", "powercut", "unplug"]); at = w.minute(); acts.append((round(at, 1), what))
                if what == "unplug":
                    w.plugged = False; sim.run(a, r.randint(1, 60)); w.plugged = True; holes.append((at - 1, w.minute() + 2)); continue
                if what in ("stop", "reboot"): a.finish()
                if what in ("reboot", "powercut"):
                    for f in os.listdir(d + "/ram"): os.remove(d + "/ram/" + f)
                    holes.append((at - (11 if what == "powercut" else 1), at + 5)); w.reboot(r.randint(20, 200), r.randint(-400000, 0))
                    # what was measured before the clock is set is lost only if cut again before
                if what: a = sim.app(w, d, with_speed=True, speed_minute=r.randint(4, 29))
            sim.run(a, 40); a.finish()
            z = sim.REAL // 60; runs = a.mon.runs
            assert all(x.t1 <= y.t0 for x, y in zip(runs, runs[1:])), "runs out of order"
            assert all(x.t0 < x.t1 for x in runs) and runs[0].t0 >= z - 1 and runs[-1].t1 <= z + w.minute() + 1, "times not real"
            by_hour = {}
            for t in a.tests: by_hour.setdefault(t[0] // 60, []).append(t)
            assert max(map(len, by_hour.values())) <= 1, "speed test twice in an hour"
            ev = [(e["start"] - z, e["end"] - z, e["blame"], e["state"]) for e in a.mon.events() if e["state"] != "N"]
            for f, t, what, _ in faults:
                if any(h0 < t + 3 and h1 > f - 3 for h0, h1 in holes): continue
                hit = [e for e in ev if e[0] < t + 1 and e[1] > f - 1]
                assert len(hit) == 1 and hit[0][2:] == (BL[what[:-5]], "D") and abs(hit[0][0] - f) <= 2 and abs(hit[0][1] - t) <= 2, ("outage", (f, t, what), "found", hit)
                checked += 1
            false = [e for e in ev if not any(f - 3 < e[1] and t + 3 > e[0] for f, t, _, _ in faults)]
            assert not false, ("false alarm", false)
        except AssertionError as e:
            print("seed", seed, e, "acts", acts); sys.exit(1)
print("fuzz", seed0, "ok:", n, "random days,", checked, "outages found exactly")
