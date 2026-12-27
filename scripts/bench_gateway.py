"""One door to the model server for every harness of the bench-v9 comparison. Standard library only.

    python3 bench_gateway.py --upstream http://host.docker.internal:11556 --model NAME --log /log/requests.jsonl

A harness calls http://<gateway>/r/<run id>/v1/... : the prefix names the run, so tokens are counted the same way for all of them.
The gateway sets the model name and the sampling (the preset of the vf-hehe config) in every request, answers nothing by itself, and
passes the answer on piece by piece. Each request becomes one line of the log: run, path, seconds, tokens, finish reason, error.
"""

from __future__ import annotations

import argparse
import http.client
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

SAMPLING = {"temperature": 0.6, "top_p": 0.95, "top_k": 20, "min_p": 0.0, "presence_penalty": 0.0}
lock = threading.Lock()


def usage_of(kind: str, body: bytes) -> dict[str, object]:
    """Tokens and finish reason out of an answer of /v1/chat/completions or /v1/messages, streamed or not."""
    seen: dict[str, object] = {}
    lines = body.split(b"\n") if "event-stream" in kind else [b"data: " + body]
    for line in lines:
        if not line.startswith(b"data:"):
            continue
        try:
            data = json.loads(line[5:].strip())
        except ValueError:
            continue
        if not isinstance(data, dict):
            continue
        for holder in (data, data.get("message") or {}):
            use = holder.get("usage") if isinstance(holder, dict) else None
            for key, names in {"in": ("prompt_tokens", "input_tokens"), "out": ("completion_tokens", "output_tokens"),
                               "cached": ("cache_read_input_tokens",)}.items():
                for name in names:
                    if use and use.get(name) is not None:
                        seen[key] = max(int(use[name]), int(seen.get(key) or 0))
        for choice in data.get("choices") or []:
            if choice.get("finish_reason"):
                seen["finish"] = choice["finish_reason"]
        stop = (data.get("delta") or {}).get("stop_reason") if isinstance(data.get("delta"), dict) else data.get("stop_reason")
        if stop:
            seen["finish"] = stop
        if data.get("error"):
            seen["error"] = str(data["error"])[:300]
    return seen


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        pass

    def do_GET(self):
        self.forward(b"")

    def do_HEAD(self):
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_POST(self):
        self.forward(self.rfile.read(int(self.headers.get("Content-Length") or 0)))

    def forward(self, body: bytes) -> None:
        run, path = "", self.path
        if path.startswith("/r/"):
            _, _, run, rest = path.split("/", 3)
            path = "/" + rest
        row: dict[str, object] = {"run": run, "path": path.split("?")[0], "at": round(time.time(), 2)}
        generates = path.split("?")[0].endswith(("/chat/completions", "/v1/messages"))
        if generates:
            data = json.loads(body)
            row["asked_model"], row["max_tokens"] = data.get("model"), data.get("max_tokens") or data.get("max_completion_tokens")
            data.update(SAMPLING, model=args.model)
            if path.split("?")[0].endswith("/chat/completions") and data.get("stream"):
                data["stream_options"] = {"include_usage": True}
            body = json.dumps(data).encode()
        started, sent, kept, status, kind = time.monotonic(), False, bytearray(), 0, ""
        up = urlsplit(args.upstream)
        link = http.client.HTTPConnection(up.hostname, up.port, timeout=1900)
        try:
            headers = {"Content-Type": "application/json", "Authorization": "Bearer ollama"}
            for name in ("anthropic-version", "anthropic-beta"):
                if self.headers.get(name):
                    headers[name] = self.headers[name]
            link.request(self.command, path, body or None, headers)
            answer = link.getresponse()
            status, kind = answer.status, answer.getheader("Content-Type") or "application/json"
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            sent = True
            while piece := answer.read1(65536):
                if "first" not in row:
                    row["first"] = round(time.monotonic() - started, 3)
                kept += piece
                self.wfile.write(b"%x\r\n%s\r\n" % (len(piece), piece))
                self.wfile.flush()
            self.wfile.write(b"0\r\n\r\n")
        except (BrokenPipeError, ConnectionResetError):
            row["error"] = "the harness closed the request"
            self.close_connection = True
        except Exception as exc:  # noqa: BLE001 - becomes the answer and a log line
            row["error"] = f"{type(exc).__name__}: {exc}"
            self.close_connection = True
            if not sent:
                text = json.dumps({"error": {"message": f"gateway: {row['error']}", "type": "api_error"}}).encode()
                self.send_response(502)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(text)))
                self.end_headers()
                self.wfile.write(text)
        finally:
            link.close()
        if generates or status >= 400 or "error" in row:
            row.update({"status": status, "sec": round(time.monotonic() - started, 3)}, **usage_of(kind, bytes(kept)))
            if status >= 400:
                row["answer"] = bytes(kept[:400]).decode("utf-8", "replace")
            with lock, open(args.log, "a", encoding="utf-8") as log:
                log.write(json.dumps(row) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--upstream", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--log", required=True)
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args()
    ThreadingHTTPServer(("0.0.0.0", args.port), Handler).serve_forever()
