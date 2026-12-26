"""How heavy is it? A month of bumpy history on the card, then start and a day of rounds."""
import json, os, random, resource, shutil, sys, tempfile, time
from netmon import store, web, core
from tests import sim
d = tempfile.mkdtemp(); rnd = random.Random(3); s = store.Store(d + "/card", d + "/ram")
t0 = sim.REAL // 60 - 31 * 1440
st = {k: (6, 6, 12.3, 45.6) for k in ("dnsd", "dnsr", "isp", "main", "out1", "out2", "upper", "modem")}
bad = int(sys.argv[1])                                      # one minute in so many is bad
ms = [core.Minute(t0 + i, *(("S", "upper") if rnd.randrange(bad) == 0 else ("F", "")), st) for i in range(31 * 1440)]
s.append(ms, [(t0 + i * 60, 30.0, 20.0, "") for i in range(31 * 24)]); del ms
base = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
c = time.process_time(); w = sim.World(); site = web.Site(d + "/card"); a = sim.app(w, d, site=site, with_speed=True, speed_minute=5)
print("bad 1/%d: start %.2f s cpu, %d runs, %d events" % (bad, time.process_time() - c, len(a.mon.runs), len(a.mon.events())), end="; ")
c = time.process_time(); sim.run(a, 120); n = 720
print("a round %.2f ms cpu, page data now %d B, day %d B" % ((time.process_time() - c) / n * 1000, len(site.data["now"][1]), len(site.data["day"][1])))
shutil.rmtree(d)
