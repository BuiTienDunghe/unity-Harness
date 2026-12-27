"""Local server of the run viewer: JSON of the saved harness runs, and the built app in ui/dist.

    python scripts/ui/server.py [--port 8770] [--runs DIR ...] [--config FILE] [--open]

It can start and stop runs of the harness on this machine (scripts/ui/jobs.py); it never starts a
model, Docker or Colab, and never changes a saved log. It binds to 127.0.0.1 and refuses a Host
header that is not localhost, so a web page cannot reach it by DNS rebinding. A request that starts
or stops something must also be JSON and come from a page of this machine (Origin).
"""

from __future__ import annotations

import argparse
import gzip
import json
import logging
import re
import sys
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts.demo.clip_files import safe_join, send_file
from scripts.ui import jobs, runs

logger = logging.getLogger(__name__)

DIST = _REPO_ROOT / "ui" / "dist"
HOST = "127.0.0.1"
ALLOWED_HOSTS = {"localhost", "127.0.0.1"}
_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".map": "application/json; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".ttf": "font/ttf",
    ".wasm": "application/wasm",
}
_RANGED = {".mp4", ".webm"}
_PORT = re.compile(r":\d+$")
MAX_BODY = 64 * 1024
NOT_BUILT = (
    "Chưa có giao diện trong ui/dist.\n"
    'Chạy "npm install" rồi "npm run build" trong thư mục ui/, sau đó tải lại trang này.\n'
    "API vẫn dùng được: /api/index, /api/runs/<key>, /api/harness.\n"
)


def host_allowed(header: str | None) -> bool:
    """True when the Host header names this machine (a port is allowed)."""
    if not header:
        return False
    return _PORT.sub("", header.strip()).lower() in ALLOWED_HOSTS


def make_handler(
    store: runs.RunStore, dist: Path = DIST
) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            logger.debug(fmt, *args)

        # --- replies ---

        def _send(
            self, status: int, body: bytes, ctype: str, cache: str = "no-store"
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", cache)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj: Any, status: int = HTTPStatus.OK) -> None:
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Vary", "Accept-Encoding")
            if "gzip" in (self.headers.get("Accept-Encoding") or "").lower():
                body = gzip.compress(body, compresslevel=5, mtime=0)
                self.send_header("Content-Encoding", "gzip")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _text(self, status: int, text: str) -> None:
            self._send(status, text.encode("utf-8"), "text/plain; charset=utf-8")

        # --- routes ---

        def do_GET(self) -> None:  # noqa: N802
            if not host_allowed(self.headers.get("Host")):
                self._json({"error": "Host not allowed"}, HTTPStatus.FORBIDDEN)
                return
            path = unquote(urlparse(self.path).path)
            try:
                if path.startswith("/api/"):
                    self._api(path)
                else:
                    self._static(path)
            except (BrokenPipeError, ConnectionError):
                self.close_connection = True
            except (
                Exception
            ) as exc:  # noqa: BLE001 - one bad log must not stop the server
                logger.exception("GET %s failed", path)
                self._json(
                    {"error": f"{type(exc).__name__}: {exc}"},
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                )

        def do_POST(self) -> None:  # noqa: N802
            origin = self.headers.get("Origin")
            kind = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            if not host_allowed(self.headers.get("Host")) or (
                origin is not None and (urlparse(origin).hostname or "") not in ALLOWED_HOSTS
            ):
                self.close_connection = True
                self._json({"error": "Host or Origin not allowed"}, HTTPStatus.FORBIDDEN)
                return
            size = self.headers.get("Content-Length") or ""
            if kind != "application/json" or not size.isdigit() or int(size) > MAX_BODY:
                self.close_connection = True
                self._json({"error": "Send a short JSON body"}, HTTPStatus.BAD_REQUEST)
                return
            try:
                asked = json.loads(self.rfile.read(int(size)))
                if not isinstance(asked, dict) or store.jobs is None:
                    raise ValueError("not an object")
                path = unquote(urlparse(self.path).path)
                if path == "/api/start":
                    self._json({"key": store.jobs.start(asked, store.find)})
                elif path == "/api/stop":
                    store.jobs.stop(str(asked.get("key") or ""), asked.get("now") is True)
                    self._json({"ok": True})
                else:
                    self._json({"error": "Unknown API path"}, HTTPStatus.NOT_FOUND)
            except jobs.JobError as exc:
                self._json({"error": str(exc)}, HTTPStatus.CONFLICT)
            except ValueError:
                self._json({"error": "Bad JSON"}, HTTPStatus.BAD_REQUEST)
            except (BrokenPipeError, ConnectionError):
                self.close_connection = True
            except Exception as exc:  # noqa: BLE001 - shown on the page
                logger.exception("POST %s failed", self.path)
                self._json(
                    {"error": f"{type(exc).__name__}: {exc}"},
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                )

        def _api(self, path: str) -> None:
            if path == "/api/ready":
                self._json(store.jobs.ready() if store.jobs else {"models": [], "problem": "", "busy": None})
            elif path.startswith("/api/live/"):
                self._json(store.live(path.removeprefix("/api/live/")))
            elif path == "/api/index":
                self._json(store.index())
            elif path == "/api/harness":
                try:
                    self._json(store.harness())
                except runs.ConfigError as exc:
                    self._json({"error": str(exc)}, HTTPStatus.SERVICE_UNAVAILABLE)
            elif path.startswith("/api/runs/"):
                key = path.removeprefix("/api/runs/")
                detail = store.detail(key)
                if detail is None:
                    self._json({"error": f"Unknown run: {key}"}, HTTPStatus.NOT_FOUND)
                else:
                    self._json(detail)
            else:
                self._json({"error": "Unknown API path"}, HTTPStatus.NOT_FOUND)

        def _static(self, path: str) -> None:
            index = dist / "index.html"
            if not index.is_file():
                self._send(
                    HTTPStatus.OK,
                    NOT_BUILT.encode("utf-8"),
                    "text/plain; charset=utf-8",
                )
                return
            parts = path.split("/")[1:]
            if any(p in (".", "..") or "\\" in p or "\x00" in p for p in parts):
                self._text(HTTPStatus.FORBIDDEN, "Refused\n")
                return
            if parts in ([""], []):
                self._file(index)
                return
            found = safe_join(dist, parts)
            if found is not None:
                self._file(found)
            elif "." in parts[-1]:
                self._text(HTTPStatus.NOT_FOUND, "Not found\n")
            else:
                self._file(index)  # a route of the app

        def _file(self, path: Path) -> None:
            suffix = path.suffix.lower()
            if suffix in _RANGED:
                send_file(self, path)
                return
            ctype = _TYPES.get(suffix, "application/octet-stream")
            cache = "no-cache" if suffix == ".html" else "public, max-age=3600"
            self._send(HTTPStatus.OK, path.read_bytes(), ctype, cache)

    return Handler


def make_server(
    store: runs.RunStore, port: int = 8770, dist: Path = DIST
) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((HOST, port), make_handler(store, dist))


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Local page of the harness: see, start and stop runs")
    parser.add_argument("--port", type=int, default=8770)
    parser.add_argument(
        "--runs",
        type=Path,
        action="append",
        help="a folder <batch>/<game>/trajectories/...; repeatable "
        "(default: every docs/reports/*/runs folder, and the runs of this machine)",
    )
    parser.add_argument("--config", type=Path, default=runs.DEFAULT_CONFIG)
    parser.add_argument(
        "--open", action="store_true", help="open the page in a browser"
    )
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )
    roots = args.runs or [*runs.default_roots(), *runs.machine_roots()]
    # only the runs folder of this machine can take a new run, and only when it is shown
    here = next((r for r in runs.machine_roots() if r in roots), None)
    store = runs.RunStore(roots, config=args.config, jobs=jobs.Jobs(here))
    server = make_server(store, args.port)
    url = f"http://{HOST}:{server.server_address[1]}"
    print(f"Run viewer at {url} ({len(roots)} runs folders)")
    if args.open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
