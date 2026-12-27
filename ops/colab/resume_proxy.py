"""Runs on the PC in front of the SSH tunnel: hides a lost tunnel from the harness by reading on (see remote/relay.py).
usage: resume_proxy.py PORT TUNNEL_PORT"""
import http.client, sys, time, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote

PORT, UP, PATIENCE = int(sys.argv[1]), int(sys.argv[2]), 600


class Link:
    def __init__(self): self.c = None
    def ask(self, method, path, body=None, patience=PATIENCE):
        end, lost = time.time() + patience, 0
        while True:
            try:
                if self.c is None: self.c = http.client.HTTPConnection("127.0.0.1", UP, timeout=25)
                self.c.request(method, path, body); r = self.c.getresponse(); data = r.read()
                if lost: print(time.strftime("%T"), "read on after", lost, "failed tries", flush=True)
                return r, data
            except Exception as e:
                if self.c: self.c.close()
                self.c = None; lost += 1
                if lost == 1: print(time.strftime("%T"), "link lost:", type(e).__name__, flush=True)
                if time.time() > end: raise
                time.sleep(min(0.3 * lost, 2))


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass
    def plain(self, code, body, kind="application/json"):
        self.send_response(code); self.send_header("Content-Type", kind); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        try: r, data = Link().ask("GET", self.path, patience=3)
        except Exception: return self.plain(502, b"{}")
        self.plain(r.status, data, r.getheader("Content-Type") or "text/plain")
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0)); i, link, off, head = uuid.uuid4().hex, Link(), 0, False
        link.ask("POST", f"/start?id={i}&path={quote(self.path)}", body)
        try:
            while True:
                r, data = link.ask("GET", f"/read?id={i}&off={off}")
                st, done = int(r.getheader("X-Status") or 0), r.getheader("X-Done") == "1"
                if r.status == 404: st, done, data = 502, True, b'{"error":{"message":"relay lost the answer"}}'
                if not head and st:
                    self.send_response(st); self.send_header("Content-Type", r.getheader("X-Type") or "application/json"); self.send_header("Transfer-Encoding", "chunked"); self.end_headers(); head = True
                if data: self.wfile.write(b"%x\r\n%s\r\n" % (len(data), data)); self.wfile.flush(); off += len(data)
                if done: self.wfile.write(b"0\r\n\r\n"); self.wfile.flush(); return
        except (BrokenPipeError, ConnectionResetError):  # the harness ended the request
            link.ask("POST", f"/cancel?id={i}", b"", patience=30); self.close_connection = True


ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
