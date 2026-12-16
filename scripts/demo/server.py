"""Local Demo Web Server for Unity-EvoHarness (3 Modes: Replay, Live Run, Compare).

Zero external web-framework dependencies (uses Python stdlib ThreadingHTTPServer + SSE).

Usage:
    python scripts/demo/server.py --port 8765
    python scripts/demo/server.py --port 8765 --open
"""

from __future__ import annotations

import argparse
import json
import logging
import queue
import re
import sys
import threading
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts.demo.live_runner import LiveAgentRunner
from scripts.demo.replay_runner import SNAPSHOT_DIR, GuidedReplayRunner
from scripts.demo.trajectory_loader import (
    ARM_SPECS,
    DEFAULT_EX_ROOT,
    DEFAULT_TASKS_DIR,
    DEFAULT_VERSIONS_JSON,
    FEATURED_DEMO_TASKS,
    list_available_tasks,
    load_benchmark_summary,
    load_compare_pair,
    load_v5_heldout_summary,
)

logger = logging.getLogger(__name__)
# GPU hold of this project: never above 75 °C (memory gpu-temperature).
MAX_GPU_PAUSE_C = 75
_MODEL_NAME_RE = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
STATIC_DIR = Path(__file__).resolve().parent / "static"


class DemoState:
    def __init__(
        self,
        *,
        ex_root: Path = DEFAULT_EX_ROOT,
        tasks_dir: Path = DEFAULT_TASKS_DIR,
        versions_json: Path = DEFAULT_VERSIONS_JSON,
    ) -> None:
        self.ex_root = ex_root
        self.tasks_dir = tasks_dir
        self.versions_json = versions_json
        self._lock = threading.Lock()
        self._subscribers: list[queue.Queue[dict[str, Any]]] = []
        self._runner: GuidedReplayRunner | LiveAgentRunner | None = None
        self._thread: threading.Thread | None = None

    def subscribe(self) -> queue.Queue[dict[str, Any]]:
        q: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=256)
        with self._lock:
            self._subscribers.append(q)
        return q

    def unsubscribe(self, q: queue.Queue[dict[str, Any]]) -> None:
        with self._lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    def emit(self, event: dict[str, Any]) -> None:
        with self._lock:
            subs = list(self._subscribers)
        for q in subs:
            try:
                q.put_nowait(event)
            except queue.Full:
                pass

    def stop_current(self) -> None:
        with self._lock:
            runner = self._runner
            self._runner = None
        if runner is not None:
            runner.stop()

    def set_paused(self, paused: bool) -> None:
        with self._lock:
            runner = self._runner
        if isinstance(runner, GuidedReplayRunner):
            runner.set_paused(paused)

    def start(self, payload: dict[str, Any]) -> None:
        mode = str(payload.get("mode") or "replay")
        task_id = str(payload.get("task_id") or "rr-test-a4-water-trigger")
        arm_key = str(payload.get("arm_key") or "q-v5")
        dry_run = bool(payload.get("dry_run", True))
        step_delay = min(max(float(payload.get("step_delay", 1.5)), 0.1), 30.0)
        model_name = str(payload.get("model_name") or "qwen3.5-4b")
        gpu_pause_c = min(int(payload.get("gpu_pause_c", MAX_GPU_PAUSE_C)), MAX_GPU_PAUSE_C)
        if mode not in ("replay", "live"):
            raise ValueError(f"unknown mode {mode!r}")
        if task_id not in list_available_tasks(ex_root=self.ex_root, tasks_dir=self.tasks_dir):
            raise ValueError(f"unknown task {task_id!r}")
        if arm_key not in ARM_SPECS:
            raise ValueError(f"unknown arm {arm_key!r}")
        if not _MODEL_NAME_RE.match(model_name):
            raise ValueError(f"bad model name {model_name!r}")
        self.stop_current()

        if mode == "live":
            runner: GuidedReplayRunner | LiveAgentRunner = LiveAgentRunner(
                task_id=task_id,
                model_name=model_name,
                gpu_pause_c=gpu_pause_c,
                record_video=bool(payload.get("record_video", True)),
                emit=self.emit,
            )
        else:
            runner = GuidedReplayRunner(
                task_id=task_id,
                arm_key=arm_key,
                dry_run=dry_run,
                step_delay=step_delay,
                ex_root=self.ex_root,
                tasks_dir=self.tasks_dir,
                emit=self.emit,
            )

        with self._lock:
            self._runner = runner
        t = threading.Thread(target=runner.run, name=f"demo-{mode}", daemon=True)
        with self._lock:
            self._thread = t
        t.start()


def make_handler(state: DemoState):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:  # noqa: D401
            logger.debug(fmt, *args)

        def _send_json(self, obj: Any, status: int = HTTPStatus.OK) -> None:
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            if parsed.path in ("/", "/index.html"):
                html = (STATIC_DIR / "index.html").read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(html)))
                self.end_headers()
                self.wfile.write(html)
                return

            if parsed.path == "/api/meta":
                self._send_json(
                    {
                        "featured": FEATURED_DEMO_TASKS,
                        "tasks": list_available_tasks(
                            ex_root=state.ex_root, tasks_dir=state.tasks_dir
                        ),
                        "benchmark": load_benchmark_summary(state.versions_json),
                        "v5_heldout": load_v5_heldout_summary(),
                    }
                )
                return

            if parsed.path == "/api/compare":
                qs = parse_qs(parsed.query)
                task_id = (qs.get("task") or ["rr-test-a4-water-trigger"])[0]
                left = (qs.get("left") or ["q-a2"])[0]
                right = (qs.get("right") or ["q-v5"])[0]
                self._send_json(
                    load_compare_pair(task_id, left, right, ex_root=state.ex_root)
                )
                return

            if parsed.path.startswith("/api/clip/"):
                parts = [p for p in parsed.path[len("/api/clip/"):].split("/") if p]
                if len(parts) not in (2, 3) or any(".." in p or "\\" in p for p in parts):
                    self.send_error(HTTPStatus.NOT_FOUND)
                    return
                clip_file = SNAPSHOT_DIR.joinpath(*parts).resolve()
                try:
                    clip_file.relative_to(SNAPSHOT_DIR.resolve())
                except ValueError:
                    self.send_error(HTTPStatus.FORBIDDEN)
                    return
                if not clip_file.is_file():
                    self.send_error(HTTPStatus.NOT_FOUND)
                    return
                ext = clip_file.suffix.lower()
                ctype = (
                    "image/jpeg"
                    if ext in (".jpg", ".jpeg")
                    else ("image/png" if ext == ".png" else "application/json; charset=utf-8")
                )
                data = clip_file.read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "public, max-age=3600")
                self.end_headers()
                self.wfile.write(data)
                return

            if parsed.path.startswith("/api/snapshot/"):
                name = Path(parsed.path).name
                snap_file = (SNAPSHOT_DIR / name).resolve()
                try:
                    snap_file.relative_to(SNAPSHOT_DIR.resolve())
                except ValueError:
                    self.send_error(HTTPStatus.FORBIDDEN)
                    return
                if not snap_file.is_file():
                    self.send_error(HTTPStatus.NOT_FOUND)
                    return
                data = snap_file.read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return

            if parsed.path == "/api/events":
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "keep-alive")
                self.end_headers()
                q = state.subscribe()
                try:
                    while True:
                        try:
                            ev = q.get(timeout=15)
                            msg = f"data: {json.dumps(ev, ensure_ascii=False)}\n\n".encode(
                                "utf-8"
                            )
                            self.wfile.write(msg)
                            self.wfile.flush()
                        except queue.Empty:
                            self.wfile.write(b": keepalive\n\n")
                            self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass
                finally:
                    state.unsubscribe(q)
                return

            self.send_error(HTTPStatus.NOT_FOUND)

        def _same_origin(self) -> bool:
            """Refuse POSTs a web page on another origin sends to this local server."""
            origin = self.headers.get("Origin")
            if not origin:
                return True
            host = self.headers.get("Host") or ""
            return origin in (f"http://{host}", f"https://{host}")

        def do_POST(self) -> None:  # noqa: N802
            if not self._same_origin():
                self.send_error(HTTPStatus.FORBIDDEN, "cross-origin request")
                return
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length > 0 else b"{}"
            try:
                payload = json.loads(raw.decode("utf-8"))
            except Exception:
                payload = {}

            if self.path == "/api/start":
                try:
                    state.start(payload)
                except (ValueError, TypeError) as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                    return
                self._send_json({"ok": True})
                return
            if self.path == "/api/pause":
                state.set_paused(bool(payload.get("paused", False)))
                self._send_json({"ok": True})
                return
            if self.path == "/api/stop":
                state.stop_current()
                self._send_json({"ok": True})
                return
            self.send_error(HTTPStatus.NOT_FOUND)

    return Handler


def main() -> None:
    parser = argparse.ArgumentParser(description="Unity-EvoHarness 3-Mode Demo Studio")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--ex-root", type=Path, default=DEFAULT_EX_ROOT)
    parser.add_argument("--open", action="store_true", help="Open browser automatically")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    state = DemoState(ex_root=args.ex_root)
    server = ThreadingHTTPServer((args.host, args.port), make_handler(state))
    url = f"http://{args.host}:{args.port}"
    print(f"Unity-EvoHarness Demo Studio listening at {url}")
    if args.open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        state.stop_current()
        server.server_close()


if __name__ == "__main__":
    main()
