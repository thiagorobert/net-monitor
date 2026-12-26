"""Inside the lab: name server, name forwarder, speed test server with a known speed."""
import http.server, os, socket, sys, threading, time
kind = sys.argv[1]
if kind == "names":                                     # the outside name server on 1.1.1.1
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind(("1.1.1.1", 53))
    while True:
        d, p = s.recvfrom(512)
        s.sendto(d[:2] + b"\x81\x80\0\1\0\1\0\0\0\0" + d[12:] + b"\xc0\x0c\0\1\0\1\0\0\0\x3c\0\4\1\2\3\4", p)
if kind == "forward":                                   # the router's; silent while /tmp/nonames exists
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind(("0.0.0.0", 53))
    def one(d, p):
        u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); u.settimeout(1)
        try: u.sendto(d, ("1.1.1.1", 53)); s.sendto(u.recv(512), p)
        except OSError: pass
    while True:
        try: d, p = s.recvfrom(512)
        except OSError: continue
        if not os.path.exists("/tmp/nonames"): threading.Thread(target=one, args=(d, p), daemon=True).start()
if kind == "speed":
    DOWN, UP = float(sys.argv[2]), float(sys.argv[3])   # Mbit/s
    class H(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        def do_GET(self):
            n, sent, t = int(self.path.split("=")[1]), 0, time.monotonic()
            self.send_response(200); self.send_header("Content-Length", str(n)); self.end_headers()
            while sent < n:
                k = min(16384, n - sent); self.wfile.write(b"\0" * k); sent += k
                time.sleep(max(0, t + sent * 8 / 1e6 / DOWN - time.monotonic()))
        def do_POST(self):
            n, got, t = int(self.headers["Content-Length"]), 0, time.monotonic()
            while got < n:
                got += len(self.rfile.read(min(16384, n - got)))
                time.sleep(max(0, t + got * 8 / 1e6 / UP - time.monotonic()))
            self.send_response(200); self.send_header("Content-Length", "0"); self.end_headers()
        def log_message(self, *a): pass
    http.server.ThreadingHTTPServer(("1.1.1.1", 80), H).serve_forever()
