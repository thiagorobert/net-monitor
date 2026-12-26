"""Asking the real network: pings, the provider's step, name lookups, the look at the chain.
Everything of one round is sent at once and collected for at most WAIT seconds.

Contacts only: the boxes of the chain, 1.1.1.1, 8.8.8.8 (and the speed test, see speed.py).
"""
import os
import random
import re
import select
import socket
import struct
import subprocess
import time

from .core import OUT_ADDR

WAIT = 2.5
IP_RECVERR = 11
MSG_ERRQUEUE = 0x2000
# Well-known names that expire within 5 minutes. Each comes round every 8 minutes, so the
# router can't answer from memory and really has to ask.
NAMES = ["example.com", "www.google.com", "www.cloudflare.com", "www.debian.org",
         "www.kernel.org", "www.wikipedia.org", "www.apple.com", "www.amazon.com"]


def now():
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def default_route():
    """(router address, network port) or (None, None). The board's USB cable
    (192.168.6/7.x) is never the way out."""
    best = None
    try:
        with open("/proc/net/route") as f:
            for line in f.readlines()[1:]:
                p = line.split()
                if p[1] == "00000000" and p[7] == "00000000" and int(p[3], 16) & 2:
                    gw = socket.inet_ntoa(struct.pack("<I", int(p[2], 16)))
                    if gw.startswith(("192.168.6.", "192.168.7.")):
                        continue
                    if best is None or int(p[6]) < best[0]:
                        best = (int(p[6]), gw, p[0])
    except (OSError, ValueError, IndexError):
        pass
    return (best[1], best[2]) if best else (None, None)


def cable_in(port):
    try:
        with open("/sys/class/net/%s/carrier" % port) as f:
            return f.read().strip() == "1"
    except (OSError, TypeError):
        return False


def checksum(b):
    if len(b) % 2:
        b += b"\0"
    s = sum(struct.unpack("!%dH" % (len(b) // 2), b))
    s = (s >> 16) + (s & 0xFFFF)
    return ~(s + (s >> 16)) & 0xFFFF


class IcmpPinger:
    """Pings through one socket. Needs either the kernel's ping group (normal on Debian)
    or the right to open raw sockets."""

    def __init__(self):
        try:
            self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_ICMP)
            self.raw = False
        except PermissionError:
            self.sock = socket.socket(socket.AF_INET, socket.SOCK_RAW, socket.IPPROTO_ICMP)
            self.raw = True
        self.sock.setblocking(False)
        self.ident = os.getpid() & 0xFFFF
        self.seq = random.randrange(0x8000)
        self.wait = {}

    def start(self, targets):
        self.wait = {}
        while self._read() is not None:         # late answers from the last round
            pass
        for key, addr in targets.items():
            self.seq = (self.seq + 1) & 0xFFFF
            body = b"\0" * 24
            head = struct.pack("!BBHHH", 8, 0, 0, self.ident, self.seq)
            pkt = struct.pack("!BBHHH", 8, 0, checksum(head + body), self.ident, self.seq) + body
            for _ in range(2):      # the first try may only report an old error
                try:
                    self.sock.sendto(pkt, (addr, 0))
                    self.wait[self.seq] = (key, addr, now())
                    break
                except OSError:
                    continue
        return [self.sock] if self.wait else []

    def _read(self):
        try:
            data, peer = self.sock.recvfrom(1024)
        except BlockingIOError:
            return None
        except OSError:
            return b"", ("", 0)
        if self.raw:
            data = data[(data[0] & 15) * 4:]
        return data, peer

    def collect(self, sock, out):
        while True:
            got = self._read()
            if got is None:
                break
            data, peer = got
            if len(data) < 8:
                continue
            typ, _, _, ident, seq = struct.unpack("!BBHHH", data[:8])
            if typ != 0 or (self.raw and ident != self.ident):
                continue
            w = self.wait.get(seq)
            if w and w[1] == peer[0]:
                del self.wait[seq]
                out[w[0]] = (now() - w[2]) * 1000
        return not self.wait

    def finish(self):
        pass


class CommandPinger:
    """The same with the `ping` command, for computers that don't let us open the socket."""

    def start(self, targets):
        self.procs = {}
        for key, addr in targets.items():
            p = subprocess.Popen(["ping", "-n", "-c", "1", "-W", "2", addr], text=True,
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            self.procs[p.stdout] = (key, p)
        return list(self.procs)

    def collect(self, f, out):
        key, p = self.procs.pop(f)
        m = re.search(r"time=([\d.]+) ms", f.read())
        f.close()
        p.wait()
        if m:
            out[key] = float(m.group(1))
        return True

    def finish(self):
        for f, (_, p) in self.procs.items():
            p.kill()
            p.wait()
            f.close()
        self.procs = {}


class HopProbe:
    """One packet that may travel only `ttl` steps; the box there reports it as expired.
    not_from: also take "can't reach that" as a sign of life (a box that lost its own way out
    says so), unless it comes from one of these addresses."""

    def __init__(self, ttl, dst="1.1.1.1", not_from=None):
        self.ttl, self.not_from = ttl, not_from
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.IPPROTO_IP, socket.IP_TTL, ttl)
        self.sock.setsockopt(socket.IPPROTO_IP, IP_RECVERR, 1)
        self.sock.setblocking(False)
        self.addr = self.ms = None
        self.sent = now()
        try:
            self.sock.sendto(b"\0" * 24, (dst, 33434 + ttl))
        except OSError:
            pass

    def collect(self):
        """True once the box at that step has answered."""
        try:
            _, anc, _, _ = self.sock.recvmsg(256, 512, MSG_ERRQUEUE)
        except OSError:
            self.sock.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)    # clear a local error
            return False
        for level, typ, c in anc:
            if level == socket.IPPROTO_IP and typ == IP_RECVERR and len(c) >= 24:
                _, origin, itype, _ = struct.unpack("=IBBB", c[:7])
                addr = socket.inet_ntoa(c[20:24])
                if origin == 2 and (itype == 11 or             # 2 = from the network
                                    itype == 3 and self.not_from and addr not in self.not_from):
                    self.addr = addr
                    self.ms = (now() - self.sent) * 1000
                    return True
        return False

    def close(self):
        self.sock.close()


class NameLookup:
    """One question to one name server, sent up to 3 times."""

    TRIES = (0, 0.8, 1.6)

    def __init__(self, server, name):
        self.server, self.ms = server, None
        self.ident = random.randrange(65536)
        q = b"".join(bytes([len(p)]) + p.encode() for p in name.split(".")) + b"\0"
        self.packet = struct.pack("!HHHHHH", self.ident, 0x0100, 1, 0, 0, 0) + q + b"\0\1\0\1"
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setblocking(False)
        self.begin, self.sent = now(), 0
        try:
            self.sock.connect((server, 53))
        except OSError:
            pass
        self.tick()

    def tick(self):
        if self.ms is None and self.sent < len(self.TRIES) \
                and now() - self.begin >= self.TRIES[self.sent]:
            self.sent += 1
            try:
                self.sock.send(self.packet)
            except OSError:
                pass

    def collect(self):
        try:
            d = self.sock.recv(2048)
        except OSError:
            return False
        # A usable answer: ours, no error code, at least one record.
        if len(d) >= 12:
            ident, flags, _, answers = struct.unpack("!HHHH", d[:8])
            if ident == self.ident and flags & 0x8000 and flags & 15 == 0 and answers:
                self.ms = (now() - self.begin) * 1000
                return True
        return False

    def close(self):
        self.sock.close()


class Prober:
    def __init__(self):
        try:
            self.pinger = IcmpPinger()
            self.how = "raw socket" if self.pinger.raw else "ping socket"
        except PermissionError:
            self.pinger = CommandPinger()
            self.how = "ping command"
        self.name_no = random.randrange(len(NAMES))
        self.isp_seen = []          # addresses the provider's step has answered from

    def round(self, chain, router, with_names):
        """Returns {key: ms or None}."""
        out = {s.key: None for s in chain}
        out.update({k: None for k in OUT_ADDR})
        targets = {s.key: s.addr for s in chain if s.key != "isp"}
        targets.update(OUT_ADDR)
        others = list(targets.values())
        hops = {s.key: HopProbe(s.ttl, not_from=others) for s in chain if s.key == "isp"}
        lookups = {}
        if with_names:
            name = NAMES[self.name_no]
            self.name_no = (self.name_no + 1) % len(NAMES)
            out["dnsd"] = None
            lookups["dnsd"] = NameLookup("1.1.1.1", name)
            if router:
                out["dnsr"] = None
                lookups["dnsr"] = NameLookup(router, name)

        poll, what = select.poll(), {}

        def watch(sock, item, ev):
            what[sock.fileno()] = (sock, item)
            poll.register(sock, ev)

        for s in self.pinger.start(targets):
            watch(s, "ping", select.POLLIN)
        for key, h in hops.items():
            watch(h.sock, key, 0)               # errors are always reported
        for key, q in lookups.items():
            watch(q.sock, key, select.POLLIN)

        end = now() + WAIT
        while what and now() < end:
            for q in lookups.values():
                q.tick()
            for fd, _ in poll.poll(100):
                sock, item = what[fd]
                if item == "ping":
                    done = self.pinger.collect(sock, out)
                elif item in hops:
                    done = hops[item].collect()
                    if done:
                        out[item] = hops[item].ms
                        self._saw(hops[item].addr)
                else:
                    done = lookups[item].collect()
                    if done:
                        out[item] = lookups[item].ms
                if done:
                    poll.unregister(fd)
                    del what[fd]
        self.pinger.finish()
        for x in list(hops.values()) + list(lookups.values()):
            x.close()
        return out

    def _saw(self, addr):
        if addr and addr not in self.isp_seen:
            self.isp_seen = (self.isp_seen + [addr])[-4:]

    def look(self, depth=8):
        """The boxes on the way out: [(ttl, address or None)], up to 3 tries each."""
        found = {}
        for _ in range(3):
            probes = {}
            poll = select.poll()
            for ttl in range(1, depth + 1):
                if ttl not in found:
                    p = HopProbe(ttl)
                    probes[p.sock.fileno()] = p
                    poll.register(p.sock, 0)
            end = now() + 1.2
            while probes and now() < end:
                for fd, _ in poll.poll(100):
                    p = probes[fd]
                    if p.collect():
                        found[p.ttl] = p.addr
                        poll.unregister(fd)
                        probes.pop(fd).close()
            for p in probes.values():
                p.close()
            if len(found) == depth:
                break
        last = max(found, default=0)
        return [(t, found.get(t)) for t in range(1, last + 1)]
