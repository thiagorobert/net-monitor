"""The hourly speed test: Cloudflare's public test service, plain requests, nothing about
the house in them. At most 10 MB down and 5 MB up per hour, each cut off after 8 seconds."""
import http.client
import socket
import time
from statistics import median

HOST = "speed.cloudflare.com"
AGENT = {"User-Agent": "speedtest", "Accept": "*/*"}
DOWN_MB, UP_MB = 10, 5
LIMIT_S = 8.0
WARMUP_S = 0.7          # the line needs a moment to get up to speed; not counted if there's enough after it


def _rate(marks):
    """marks = [(seconds, bytes so far)] -> Mbit/s, leaving out the warm-up when possible."""
    if len(marks) < 2:
        return None
    t1, b1 = marks[-1]
    t0, b0 = marks[0]
    for t, b in marks:
        if t - marks[0][0] >= WARMUP_S:
            if t1 - t >= 1.0:
                t0, b0 = t, b
            break
    return (b1 - b0) * 8 / 1e6 / (t1 - t0) if t1 > t0 else None


def _connect():
    c = http.client.HTTPConnection(HOST, 80, timeout=5)
    c.connect()
    return c


def down(max_bytes):
    """(Mbit/s or None, bytes used)"""
    used, marks = 0, []
    try:
        c = _connect()
        begin = time.monotonic()
        c.request("GET", "/__down?bytes=%d" % max_bytes, headers=AGENT)
        r = c.getresponse()
        if r.status != 200:
            c.close()
            return None, 0
        buf = memoryview(bytearray(65536))
        marks.append((time.monotonic(), 0))
        while time.monotonic() - begin < LIMIT_S:
            n = r.readinto(buf)
            if not n:
                break
            used += n
            marks.append((time.monotonic(), used))
        r.close()
        c.close()
    except (OSError, http.client.HTTPException):
        # Broken off half-way: only a result if there was a fair amount before.
        if used < 200000:
            return None, used
    return _rate(marks), used


def up(max_bytes, piece=500000):
    """Sends pieces one after the other; each counts when the other side confirms it."""
    used, marks = 0, []
    block = b"0" * piece
    try:
        c = _connect()
        c.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        begin = time.monotonic()
        marks.append((begin, 0))
        while used + piece <= max_bytes and time.monotonic() - begin < LIMIT_S:
            c.request("POST", "/__up", body=block,
                      headers=dict(AGENT, **{"Content-Type": "application/octet-stream"}))
            r = c.getresponse()
            r.read()
            if r.status != 200:
                break
            used += piece
            marks.append((time.monotonic(), used))
        c.close()
    except (OSError, http.client.HTTPException):
        pass
    return (_rate(marks) if used else None), used


def run(budget_down=DOWN_MB * 10**6, budget_up=UP_MB * 10**6):
    d, used_d = down(int(budget_down))
    u, used_u = up(int(budget_up)) if d is not None else (None, 0)
    return {"down": d and round(d, 2), "up": u and round(u, 2), "used_d": used_d, "used_u": used_u}


class Planner:
    """Decides when to test. One test an hour at a fixed odd minute; waits while the line is
    busy; repeats a surprisingly slow test once, inside the same hourly allowance."""

    RETRY_S, TRIES = 300, 3

    def __init__(self, minute):
        self.minute = minute        # minute of the hour
        self.reset(None)

    def reset(self, hour):
        self.hour, self.next_at, self.tries = hour, None, 0
        self.done = self.checking = False
        self.left_d, self.left_u = DOWN_MB * 10**6, UP_MB * 10**6

    def due(self, wall, state, busy):
        """None, "test" or "skip" (gave up on this hour because the line was busy)."""
        hour = int(wall // 3600)
        if hour != self.hour:
            self.reset(hour)
        if self.done or (wall % 3600) / 60 < self.minute:
            return None
        if self.next_at is not None and wall < self.next_at:
            return None
        if state == "D":                    # no internet: nothing to measure
            self.next_at = wall + 60
            return None
        if busy:
            self.tries += 1
            self.next_at = wall + self.RETRY_S
            if self.tries >= self.TRIES:
                self.done = True
                return "skip"
            return None
        return "test"

    def result(self, wall, res, usual, last=None):
        """Takes a test's result. A surprisingly slow one is checked once more in 5 minutes,
        with what is left of the hour's allowance (often nothing for the upload), unless the
        test before it was slow already."""
        self.left_d -= res["used_d"]
        self.left_u -= res["used_u"]
        if is_slow(res["down"], usual) and not self.checking and not is_slow(last, usual) \
                and self.left_d >= 1000000:
            self.checking = True
            self.next_at = wall + self.RETRY_S
        else:
            self.done = True


def is_slow(value, usual):
    return value is not None and usual is not None and value < usual / 3


def usual_speed(tests):
    """The middle of the last week's download results; needs a few before it says anything."""
    v = [t[1] for t in tests if t[1] is not None]
    return median(v) if len(v) >= 6 else None


def slow_now(tests, now_min):
    """True when the last two tests (the slow one and its check) were both far below usual."""
    v = [t for t in tests if t[1] is not None][-2:]
    usual = usual_speed(tests)
    return len(v) == 2 and now_min - v[-1][0] <= 130 and all(is_slow(t[1], usual) for t in v)
