"""The board's four own LEDs. All fine: heartbeat on the first one. Otherwise as many lit as
steps of the chain work. Without such LEDs (this computer) it does nothing."""
import glob
import os
import re


class Leds:
    def __init__(self, base="/sys/class/leds"):
        found = [d for d in glob.glob(base + "/*") if re.search(r"usr[0-3]$", d)]
        self.dirs = sorted(found, key=lambda d: d[-1])
        self.before = []
        self.shown = "nothing yet"
        self.problem = None
        for d in self.dirs:
            m = re.search(r"\[(.+?)\]", self._get(d, "trigger"))
            self.before.append(m.group(1) if m else "none")

    def _get(self, d, f):
        try:
            with open(os.path.join(d, f)) as h:
                return h.read()
        except OSError:
            return ""

    def _put(self, d, f, v):
        try:
            with open(os.path.join(d, f), "w") as h:
                h.write(v)
        except OSError as e:
            self.problem = "can't switch the LEDs: %s" % e

    def show(self, steps):
        """steps = None: fine; 0-4: so many steps work."""
        if steps == self.shown or len(self.dirs) != 4:
            return
        self.shown, self.problem = steps, None
        for i, d in enumerate(self.dirs):
            if steps is None and i == 0:
                self._put(d, "trigger", "heartbeat")
                continue
            self._put(d, "trigger", "none")
            self._put(d, "brightness", "1" if steps is not None and i < min(steps, 4) else "0")
        if self.problem:
            self.shown = "not this"         # try again next time

    def restore(self):
        for d, t in zip(self.dirs, self.before):
            self._put(d, "trigger", t)
