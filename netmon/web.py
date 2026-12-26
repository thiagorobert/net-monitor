"""The page on the home network. Read-only: it hands out what the main loop prepared."""
import http.server
import os
import threading
import time

from .store import DATA_FILE

HERE = os.path.dirname(os.path.abspath(__file__))


class Site:
    def __init__(self, card):
        self.card = card
        self.data = {}              # "now"/"day" -> (made at, bytes)
        with open(os.path.join(HERE, "page.html"), "rb") as f:
            self.page = f.read()

    def put(self, name, body):
        self.data[name] = (time.monotonic(), body)


class Handler(http.server.BaseHTTPRequestHandler):
    timeout = 10
    server_version, sys_version = "web", ""
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        site, path = self.server.site, self.path.split("?")[0]
        if path in ("/", "/index.html"):
            return self._send(200, "text/html; charset=utf-8", site.page)
        if path in ("/api/now", "/api/day"):
            made, body = site.data.get(path[5:], (0, b""))
            if not body:
                return self._send(503, "application/json", b"{}")
            return self._send(200, "application/json", body, age=time.monotonic() - made)
        if path == "/data/":
            names = sorted(n for n in os.listdir(site.card) if DATA_FILE.match(n))
            return self._send(200, "text/plain", ("\n".join(names) + "\n").encode())
        if path.startswith("/data/") and DATA_FILE.match(path[6:]):
            try:
                with open(os.path.join(site.card, path[6:]), "rb") as f:
                    return self._send(200, "text/plain", f.read())
            except OSError:
                pass
        return self._send(404, "text/plain", b"not here\n")

    do_HEAD = do_GET

    def _send(self, code, kind, body, age=None):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; connect-src 'self'; img-src data:; "
                         "script-src 'unsafe-inline'; style-src 'unsafe-inline'; frame-ancestors 'none'")
        if age is not None:
            self.send_header("X-Age", "%d" % age)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def log_message(self, *a):
        pass


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    MAX = 12                        # visitors at the same time; more would cost memory

    def __init__(self, port, site, listen="0.0.0.0"):
        self.site = site
        self.free = threading.BoundedSemaphore(self.MAX)
        super().__init__((listen, port), Handler)

    def server_bind(self):          # the standard one asks the name server for our own name
        self.socket.setsockopt(1, 2, 1)
        self.socket.bind(self.server_address)
        self.server_address = self.socket.getsockname()
        self.server_name, self.server_port = "monitor", self.server_address[1]

    def process_request(self, request, client):
        if not self.free.acquire(blocking=False):
            return self.shutdown_request(request)
        try:
            super().process_request(request, client)
        except Exception:
            self.free.release()
            raise

    def process_request_thread(self, request, client):
        try:
            super().process_request_thread(request, client)
        finally:
            self.free.release()

    def handle_error(self, request, client):
        pass                        # a phone that went away is not worth a log line


def serve(port, site, listen="0.0.0.0", poll=2):
    s = Server(port, site, listen)
    threading.Thread(target=s.serve_forever, kwargs={"poll_interval": poll}, daemon=True).start()
    return s
