"""Runs on the board (python3 -B write-cost.py), takes seconds: what does one 10-minute write of the
monitor cost the card, with everything the file system writes around it? Forces it all out after each
write and counts. Uses its own folder on the card and removes it."""
import os, shutil, statistics, subprocess, sys, time
sys.path.insert(0, "/opt/net-monitor")
from netmon import core, store
card, ram, n = os.path.expanduser("~/write-cost"), "/dev/shm/write-cost", 20
dev = subprocess.check_output(["findmnt", "-no", "SOURCE", "/"], text=True).strip().rsplit("p", 1)[0].split("/")[-1]


def kb():
    with open("/sys/block/%s/stat" % dev) as f:
        return int(f.read().split()[6]) / 2


stats = {k: (6, 6, 12.3, 45.6) for k in ("dnsd", "dnsr", "isp", "main", "out1", "out2", "upper", "modem")}
s, t = store.Store(card, ram), 29970000
s.append([core.Minute(t, "F", "", stats)], [(t, 30.0, 20.0, "")])
nothing, plain, speed, text = [], [], [], 0
for i in range(n):
    for kind in (nothing, plain, speed):
        os.sync(); time.sleep(0.2); os.sync(); a = kb()
        if kind is not nothing:
            size = sum(os.path.getsize(os.path.join(card, f)) for f in os.listdir(card))
            s.append([core.Minute(t + j, "F", "", stats) for j in range(10)], [(t, 30.12, 28.34, "")] if kind is speed else [])
            t += 10
            text += sum(os.path.getsize(os.path.join(card, f)) for f in os.listdir(card)) - size
        os.sync(); kind.append(kb() - a)
shutil.rmtree(card); shutil.rmtree(ram)
z, p, q = (statistics.mean(x) for x in (nothing, plain, speed))
print("KB to the card, mean of %d: nothing %.1f, ten minutes %.1f, ten minutes + speed test %.1f (min %d, max %d)"
      % (n, z, p, q, min(plain), max(speed)))
print("a day (144 writes, 24 with a speed test): %.1f MB, of that %.2f MB text" % ((120 * (p - z) + 24 * (q - z)) / 1000, text / (2 * n) * 144 / 1e6))
