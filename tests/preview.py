"""A made-up week for looking at the page. `python3 -m tests.preview <folder> week` makes the
week, `... serve` shows it in several states on ports 18081-18087 of this computer only."""
import math
import os
import shutil
import sys
import time

from netmon import web
from tests import sim

DAY = 1440


def local_minute(days_ago, hour, minute):
    t = time.localtime()
    return int(time.mktime((t.tm_year, t.tm_mon, t.tm_mday - days_ago, hour, minute, 0, 0, 0, -1)) // 60)


def speeds(m):
    """1.6 for two days, as it once was in our house, then about 30; a dip in the evenings."""
    h = time.localtime(sim.REAL + m * 60)
    wave = 1 + 0.10 * math.sin(m / 37.0) + 0.06 * math.sin(m / 11.0)
    if m < 1.6 * DAY:
        return round(1.6 * wave, 2), round(20 * wave, 2)
    dip = 0.72 if 18 <= h.tm_hour <= 22 else 1
    return round(31 * wave * dip, 2), round(28 * wave, 2)


def faults():
    def at(d, h, mi, n, what, v=1):
        a = local_minute(d, h, mi) - sim.REAL // 60
        return (a, a + n, what, v)
    return [at(5, 19, 42, 3, "isp.dead"), at(4, 8, 5, 14, "upper.slow", 180), at(3, 2, 10, 26, "modem.dead"),
            at(2, 21, 15, 6, "names.dead"), at(1, 12, 30, 45, "upper.loss", 0.45),
            at(0, 0, 9, 4, "upper.dead")]


def week(folder):
    shutil.rmtree(folder, ignore_errors=True)
    end = int(time.time() // 60)
    sim.REAL = (end - int(6.9 * DAY)) * 60
    a = sim.app(sim.World(faults(), speeds=speeds), folder + "/week", with_speed=True, speed_minute=11)
    sim.run(a, end - 20 - sim.REAL // 60)
    a.finish()


def serve(folder):
    apps = []
    for n, (name, extra, kw, sp) in enumerate([
            ("fine", [], {}, None),
            ("down", [(4, 99, "upper.dead", 1)], {}, None),
            ("slowping", [(2, 99, "isp.slow", 260)], {}, None),
            ("slowspeed", [], {}, (2.4, 25.0)),
            ("noclock", [(0, 99, "isp.dead", 1)], {"clock_ok": False, "wrong_by": -40000}, None),
            ("nocable", [], {}, None), ("moved", [(5, 9, "main.dead", 1)], {}, None)]):
        d = folder + "/" + name
        shutil.rmtree(d, ignore_errors=True)
        shutil.copytree(folder + "/week/card", d + "/card")
        sim.REAL = (int(time.time() // 60) - 16) * 60
        w = sim.World(extra, speeds=lambda m, sp=sp: sp or (31.2, 27.9), **kw)
        site = web.Site(d + "/card")
        at = time.localtime(sim.REAL).tm_min if sp else 59
        a = sim.app(w, d, site=site, with_speed=sp is not None, speed_minute=at, place="made-up data")
        if sp:
            a.planner.RETRY_S = 60
        if name == "nocable":
            sim.run(a, 4)
            w.plugged = False
        if name == "moved":
            sim.run(a, 9)
            w.boxes = sim.BOXES[1:]
            sim.run(a, 7)
        else:
            sim.run(a, 12 if name == "nocable" else 16)
        web.serve(18081 + n, site, "127.0.0.1")
        apps.append((site, dict(site.data)))
    print("ready", flush=True)
    end = time.time() + 1500
    while time.time() < end:
        for site, data in apps:
            for k, (_, body) in data.items():
                site.put(k, body)
        time.sleep(3)


if __name__ == "__main__":
    os.makedirs(sys.argv[1], exist_ok=True)
    {"week": week, "serve": serve}[sys.argv[2]](os.path.abspath(sys.argv[1]))
