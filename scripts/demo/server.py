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
from urllib.parse import parse_qs, unquote, urlparse

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts.demo.clip_files import LIBRARY_DIR as CLIP_LIBRARY_DIR
from scripts.demo.clip_files import library_index, safe_join, send_file
from scripts.demo import prompt_runner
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
        # the last events, numbered, for pages that cannot hold an event stream open
        self._history: list[tuple[int, dict[str, Any]]] = []
        self._seq = 0

    def subscribe(self) -> queue.Queue[dict[str, Any]]:
        q: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=256)
        with self._lock:
            self._subscribers.append(q)
        return q

    def unsubscribe(self, q: queue.Queue[dict[str, Any]]) -> None:
        with self._lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    def latest_seq(self) -> int:
        with self._lock:
            return self._seq

    def events_since(self, since: int) -> tuple[int, list[dict[str, Any]]]:
        """The number of the newest event and every kept event after number `since`."""
        with self._lock:
            return self._seq, [ev for seq, ev in self._history if seq > since]

    def emit(self, event: dict[str, Any]) -> None:
        with self._lock:
            self._seq += 1
            self._history.append((self._seq, event))
            del self._history[:-MAX_HISTORY]
            subs = list(self._subscribers)
        for q in subs:
            try:
                q.put_nowait(event)
            except queue.Full:
                pass

    def held_by_this_machine(self) -> bool:
        """True while a run that uses Unity or a model is going: a link visitor must not end it."""
        with self._lock:
            runner, thread = self._runner, self._thread
        if runner is None or thread is None or not thread.is_alive():
            return False
        return not (isinstance(runner, GuidedReplayRunner) and runner.dry_run)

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
        with self._lock:
            busy = (
                isinstance(self._runner, prompt_runner.PromptRunner)
                and self._thread is not None
                and self._thread.is_alive()
            )
        if busy:
            raise ValueError("đang có một lệnh chạy, hãy đợi nó xong hoặc bấm Dừng trước")
        if payload.get("on_this_machine") is not True:
            # a public link shows stored runs only: nothing that opens Unity or calls a model
            if mode == "prompt":
                raise ValueError("chỉ ra lệnh được trên chính máy chạy Unity, không qua link public")
            if mode != "replay" or not dry_run:
                raise ValueError("qua link public chỉ xem lại được lượt đã lưu, không mở Unity hay chạy model")
            if self.held_by_this_machine():
                raise ValueError("máy chủ đang chạy một lượt có Unity, hãy thử lại sau")
        if mode == "prompt":
            self._launch(
                prompt_runner.PromptRunner(
                    prompt=payload.get("prompt"),
                    start=str(payload.get("start") or ""),
                    model_name=model_name,
                    gui=bool(payload.get("gui", False)),
                    gpu_pause_c=gpu_pause_c,
                    emit=self.emit,
                ),
                mode,
            )
            return
        if mode not in ("replay", "live"):
            raise ValueError(f"unknown mode {mode!r}")
        if task_id not in list_available_tasks(ex_root=self.ex_root, tasks_dir=self.tasks_dir):
            raise ValueError(f"unknown task {task_id!r}")
        if arm_key not in ARM_SPECS:
            raise ValueError(f"unknown arm {arm_key!r}")
        if not _MODEL_NAME_RE.match(model_name):
            raise ValueError(f"bad model name {model_name!r}")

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

        self._launch(runner, mode)

    def _launch(self, runner: GuidedReplayRunner | LiveAgentRunner, mode: str) -> None:
        self.stop_current()
        with self._lock:
            self._runner = runner
            self._history.clear()  # numbers keep counting, so a page's `since` stays valid
        t = threading.Thread(target=runner.run, name=f"demo-{mode}", daemon=True)
        with self._lock:
            self._thread = t
        t.start()


MAX_HISTORY = 500
LATEST_BENCHMARK = Path(__file__).resolve().parent / "benchmark_latest.json"
ACCOUNT_NAME = Path.home().name  # appears in stored paths; hidden from link visitors


def load_latest_benchmark() -> dict[str, Any]:
    """The newest result tables (one hand-kept file); empty when it is missing or broken."""
    try:
        data = json.loads(LATEST_BENCHMARK.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def make_handler(state: DemoState):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:  # noqa: D401
            logger.debug(fmt, *args)

        def _text_for_caller(self, obj: Any) -> str:
            """JSON for the caller; a link visitor never sees this machine's account name in a path."""
            text = json.dumps(obj, ensure_ascii=False)
            if not self._on_this_machine() and ACCOUNT_NAME:
                text = text.replace(ACCOUNT_NAME, "user")
            return text

        def _send_json(self, obj: Any, status: int = HTTPStatus.OK) -> None:
            body = self._text_for_caller(obj).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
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
                        "latest": load_latest_benchmark(),
                    }
                )
                return

            if parsed.path == "/api/prompts":
                allowed = self._on_this_machine()
                self._send_json(
                    {
                        "allowed": allowed,
                        "presets": prompt_runner.presets(),
                        "models": prompt_runner.MODELS,
                        "max_chars": prompt_runner.MAX_PROMPT,
                        "runs": prompt_runner.list_runs() if allowed else [],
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

            if parsed.path.startswith("/api/clip/") or parsed.path.startswith("/api/faultlib/"):
                # Fault videos (.mp4/.webm with byte ranges), stills and manifests: clips of this
                # session under SNAPSHOT_DIR, or the offline library of make_fault_clips.
                lib = parsed.path.startswith("/api/faultlib/")
                prefix = "/api/faultlib/" if lib else "/api/clip/"
                parts = [unquote(p) for p in parsed.path[len(prefix):].split("/") if p]
                clip_file = safe_join(CLIP_LIBRARY_DIR if lib else SNAPSHOT_DIR, parts)
                if clip_file is None or len(parts) > 5:
                    self.send_error(HTTPStatus.NOT_FOUND)
                    return
                try:
                    send_file(self, clip_file)
                except (BrokenPipeError, ConnectionResetError):
                    pass
                return

            if parsed.path == "/api/faultlib":
                qs = parse_qs(parsed.query)
                task_id = (qs.get("task") or [""])[0]
                self._send_json(library_index(task_id) or {"faults": []})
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

            if parsed.path == "/api/poll":
                # the same events as /api/events, for a link that does not carry an event stream
                try:
                    since = int((parse_qs(parsed.query).get("since") or ["0"])[0])
                except ValueError:
                    since = 0
                seq, events = state.events_since(since)
                self._send_json({"seq": seq, "events": events})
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
                            msg = f"data: {self._text_for_caller(ev)}\n\n".encode("utf-8")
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

        def _on_this_machine(self) -> bool:
            """True for a page opened on this machine, not through a tunnel or a proxy.

            A prompt makes the model write C# that the Unity Editor here compiles and runs, so a
            public link to the studio must not accept one.
            """
            host = urlparse(f"//{self.headers.get('Host') or ''}").hostname
            forwarded = ("Cf-Connecting-Ip", "X-Forwarded-For", "X-Forwarded-Host", "Forwarded")
            return (
                host in ("localhost", "127.0.0.1", "::1")
                and self.client_address[0] in ("127.0.0.1", "::1")
                and not any(self.headers.get(name) for name in forwarded)
            )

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
                payload["on_this_machine"] = self._on_this_machine()  # never the client's word
            except Exception:
                payload = {}

            if self.path == "/api/start":
                since = state.latest_seq()
                try:
                    state.start(payload)
                except (ValueError, TypeError) as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                    return
                self._send_json({"ok": True, "since": since})
                return
            if (
                self.path in ("/api/pause", "/api/stop")
                and payload.get("on_this_machine") is not True
                and state.held_by_this_machine()
            ):
                self._send_json(
                    {"ok": False, "error": "chỉ dừng được lượt này trên chính máy chạy Unity"},
                    HTTPStatus.FORBIDDEN,
                )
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
