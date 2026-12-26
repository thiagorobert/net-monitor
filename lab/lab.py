"""The whole chain as real network links in a container without network. Every step fails once.
Arguments: dgram | raw | command (how the program pings), or speed."""
import json, os, subprocess, sys, time, urllib.request
sys.path.insert(0, "/src")
mode = sys.argv[1]
def sh(c, ok=True): subprocess.run(c, shell=True, check=ok, stderr=None if ok else subprocess.DEVNULL)
def setting(ns, name, value):       # only per-network-space settings, never the host's
    sh((f"ip netns exec {ns} " if ns else "") + f"sh -c 'echo \"{value}\" > /proc/sys/net/ipv4/{name}'")
NS = ["main", "upper", "modem", "isp", "net"]
for n in NS:
    sh(f"ip netns add {n}; ip -n {n} link set lo up")
    setting(n, "ip_forward", 1); setting(n, "icmp_ratelimit", 0)
def link(a, ai, aa, b, bi, ba):
    sh(f"ip link add {ai} type veth peer name {bi}")
    for n, i, ad in ((a, ai, aa), (b, bi, ba)):
        at = f"-n {n}" if n else ""
        if n: sh(f"ip link set {i} netns {n}")
        sh(f"ip {at} addr add {ad}/24 dev {i}; ip {at} link set {i} up")
link(None, "b0", "192.168.1.50", "main", "n0", "192.168.1.1")
link("main", "n1", "192.168.0.2", "upper", "u0", "192.168.0.1")
link("upper", "u1", "10.0.0.2", "modem", "x0", "10.0.0.1")
link("modem", "x1", "100.64.1.50", "isp", "i0", "100.64.1.1")
link("isp", "i1", "100.64.0.1", "net", "w0", "100.64.0.2")
sh("ip -n net addr add 1.1.1.1/32 dev lo; ip -n net addr add 8.8.8.8/32 dev lo")
ROUTES = {"": "default via 192.168.1.1", "main": "default via 192.168.0.1", "upper": "default via 10.0.0.1",
          "modem": "default via 100.64.1.1", "isp": "default via 100.64.0.2"}
BACK = [("upper", "192.168.1.0/24 via 192.168.0.2"), ("modem", "192.168.0.0/16 via 10.0.0.2"),
        ("isp", "192.168.0.0/16 via 100.64.1.50"), ("isp", "10.0.0.0/24 via 100.64.1.50"), ("net", "default via 100.64.0.1")]
def routes():
    for n, r in list(ROUTES.items()) + BACK: sh(f"ip {'-n ' + n if n else ''} route replace {r}", ok=False)
routes()
setting("isp", "icmp_echo_ignore_all", 1)       # the provider's box ignores pings
setting("", "ping_group_range", "0 2147483647" if mode == "dgram" else "1 0")
D, U = 23, 11
for n, a in (("net", "names"), ("main", "forward"), ("net", f"speed {D} {U}")):
    subprocess.Popen(f"exec ip netns exec {n} python3 /lab/servers.py {a}", shell=True)
time.sleep(0.7)
if mode == "speed":
    open("/etc/hosts", "a").write("1.1.1.1 speed.cloudflare.com\n")
    import socket
    for _ in range(100):
        try: socket.create_connection(("1.1.1.1", 80), 1).close(); break
        except OSError: time.sleep(.1)
    from netmon import speed
    r = speed.run(); print("speed: real %g/%g, measured %s" % (D, U, r))
    ok = abs(r["down"] / D - 1) < .1 and abs(r["up"] / U - 1) < .1 and r["used_d"] <= 10**7 and r["used_u"] <= 5 * 10**6
    speed.LIMIT_S = 2; r = speed.run(); print("cut off after 2 s:", r); ok &= r["used_d"] < 7e6
    sh("ip link set b0 down"); r = speed.run(); print("no line:", r); ok &= r["down"] is None
    print("speed OK" if ok else "speed FAILED"); sys.exit(not ok)
run = ("import sys; sys.path.insert(0,'/src')\nfrom netmon import core, probes, daemon\ncore.ROUND_S=1; probes.WAIT=0.8\n"
       "probes.NameLookup.TRIES=(0,.25,.5)\n"
       + ("def no(self): raise PermissionError\nprobes.IcmpPinger.__init__=no\n" if mode == "command" else "") + "daemon.main()")
p = subprocess.Popen([sys.executable, "-c", run, "--card", "/tmp/c", "--ram", "/tmp/r", "--no-speed", "--boxes",
    "main=192.168.1.1=main router; upper=192.168.0.1=upstairs router=between the floors; modem=10.0.0.1=modem"])
def now():
    with urllib.request.urlopen("http://127.0.0.1:8080/api/now", timeout=3) as r: return json.load(r)
def until(state, blame, limit=14):
    t = time.time()
    while time.time() - t < limit:
        try:
            d = now()
            if (d["state"], d["blame"]) == (state, blame): return round(time.time() - t, 1), d
        except OSError: d = None
        time.sleep(.25)
    return None, d
bad = 0
def expect(what, state, blame):
    global bad
    s, d = until(state, blame); bad += s is None
    print("%-8s %-34s -> %s" % (mode, what, "%s %s after %s s" % (state, blame, s) if s is not None else "WRONG: %s" % d), flush=True)
expect("start", "F", "")
expect_chain = [x["key"] for x in now()["steps"]]; print(mode, expect_chain); bad += expect_chain[:5] != ["main", "upper", "modem", "isp", "out"]
for what, off, on, blame in [
    ("main router dead", "ip -n main addr del 192.168.1.1/24 dev n0", "ip -n main addr add 192.168.1.1/24 dev n0", "main"),
    ("link between the floors dead", "ip -n main link set n1 down", "ip -n main link set n1 up", "upper"),
    ("modem dead", "ip -n upper link set u1 down", "ip -n upper link set u1 up", "modem"),
    ("provider dead", "ip -n modem link set x1 down", "ip -n modem link set x1 up", "isp"),
    ("beyond the provider dead", "ip -n isp link set i1 down", "ip -n isp link set i1 up", "beyond"),
    ("router's names dead", "touch /tmp/nonames", "rm /tmp/nonames", "names"),
    ("board's cable out", "ip -n main link set n0 down", "ip -n main link set n0 up", "")]:
    if blame == "names": time.sleep(max(0, 1 - 0))
    sh(off)
    s, d = until("D" if blame else "N", blame, 75 if blame == "names" else 14); bad += s is None
    print("%-8s %-34s -> %s" % (mode, what, "blames %s after %s s" % (blame or "nobody (no cable)", s) if s is not None else "WRONG: %s" % d), flush=True)
    sh(on); routes(); expect("  back", "F", "")
# The first router goes away; the board gets the second one instead, on another cable and address.
link(None, "b1", "192.168.2.60", "upper", "u2", "192.168.2.1")      # stand-in address range for the new network
sh("ip link set b0 down"); expect("first router taken away", "N", "")
sh("ip route replace default via 192.168.2.1; ip -n modem route replace 192.168.0.0/16 via 10.0.0.2")
expect("new router", "F", ""); time.sleep(2)
keys = [x["key"] for x in now()["steps"]]; print(mode, keys); bad += keys != ["box1", "modem", "isp", "out"] and keys != ["box1", "modem", "isp", "out", "names"]
p.terminate(); p.wait(10)
print(mode, "OK" if not bad else "FAILED")
sys.exit(bool(bad))
