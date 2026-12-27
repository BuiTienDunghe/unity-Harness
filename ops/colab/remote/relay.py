"""Runs on the VM. Keeps the answer of the model server, so that a client that lost its connection can read on from where it was.
usage: relay.py PORT UPSTREAM_PORT.   POST /start?id=  GET /read?id=&off=  POST /cancel?id=  ; every other GET goes to the server."""
import http.client, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

PORT, UP = int(sys.argv[1]), int(sys.argv[2])
jobs, lock = {}, threading.Lock()


class Job:
    def __init__(self, path, body):
        self.data, self.status, self.type, self.done, self.end = bytearray(), 0, "application/json", False, 0.0
        self.cond, self.conn = threading.Condition(), http.client.HTTPConnection("127.0.0.1", UP, timeout=2400)
        threading.Thread(target=self.run, args=(path, body), daemon=True).start()

    def run(self, path, body):
        try:
            self.conn.request("POST", path, body, {"Content-Type": "application/json"})
            r = self.conn.getresponse(); self.type = r.getheader("Content-Type") or self.type
            with self.cond: self.status = r.status; self.cond.notify_all()
            while chunk := r.read1(65536):
                with self.cond: self.data += chunk; self.cond.notify_all()
        except Exception as e:
            if not self.status: self.status = 502; self.data += ('{"error":{"message":"relay: %s"}}' % type(e).__name__).encode()
        with self.cond: self.done, self.end = True, time.time(); self.cond.notify_all()


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass
    def out(self, code, body=b"", **head):
        self.send_response(code)
        for k, v in head.items(): self.send_header(k.replace("_", "-"), str(v))
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_POST(self):
        u = urlparse(self.path); q = parse_qs(u.query); i = q["id"][0]; body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        with lock:
            for k in [k for k, j in jobs.items() if j.done and time.time() - j.end > 1800]: del jobs[k]
            if u.path == "/start" and i not in jobs: jobs[i] = Job(q["path"][0], body)
        if u.path == "/cancel" and i in jobs and not jobs[i].done:
            try: jobs[i].conn.sock.shutdown(2)
            except Exception: pass
        self.out(200)
    def do_GET(self):
        u = urlparse(self.path)
        if u.path != "/read":
            try:
                c = http.client.HTTPConnection("127.0.0.1", UP, timeout=20); c.request("GET", self.path); r = c.getresponse(); return self.out(r.status, r.read(), Content_Type=r.getheader("Content-Type") or "text/plain")
            except Exception: return self.out(502)
        q = parse_qs(u.query); j, off = jobs.get(q["id"][0]), int(q["off"][0])
        if j is None: return self.out(404)
        with j.cond: j.cond.wait_for(lambda: len(j.data) > off or j.done, 10); part, done, st = bytes(j.data[off:]), j.done, j.status
        self.out(200, part, X_Status=st, X_Type=j.type, X_Done=int(done))


ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
