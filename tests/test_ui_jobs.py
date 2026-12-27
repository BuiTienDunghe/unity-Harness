"""Runs started from the page (scripts/ui/jobs.py), and the text of a turn that is being written."""

from __future__ import annotations

import http.client
import json
import os
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from frognano.datasets.workspace import task_workspace
from frognano.unity.kept_assets import keep_assets
from scripts.ui import jobs, runs, server

REPO = Path(__file__).resolve().parents[1]
FIRST = "Bug report: Spikes are harmless.\n\nThe project is in /app."


class Machine:
    """Stands for Windows: the model servers, Docker, Unity and the harness."""

    def __init__(self, home: Path) -> None:
        self.python = home / "python.exe"
        self.python.touch()
        self.has_docker, self.has_unity = True, False
        self.started: list[Path] = []
        self.killed: list[int] = []

    def models(self) -> list[dict[str, Any]]:
        return [{"id": "lfm3-x", "url": "http://m/v1", "tokenizer": "tok"}]

    def docker(self) -> bool:
        return self.has_docker

    def unity(self) -> bool:
        return self.has_unity

    def start(self, job: Path) -> None:
        self.started.append(job)

    def kill(self, pid: int) -> None:
        self.killed.append(pid)


@pytest.fixture
def book(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> jobs.Jobs:
    monkeypatch.setattr(jobs, "windows_path", str)  # the harness reads the folders right here
    monkeypatch.setenv("FROGNANO_WORKSPACE_CACHE", str(tmp_path / "cache"))
    root = tmp_path / "runs"
    root.mkdir()
    return jobs.Jobs(root, machine=Machine(tmp_path))


def store_of(book: jobs.Jobs) -> runs.RunStore:
    return runs.RunStore([book.root], jobs=book)


def folder_of(book: jobs.Jobs, key: str) -> Path:
    return book.root / key.split("/")[0]


def beat(book: jobs.Jobs, key: str, **state: Any) -> None:
    (folder_of(book, key) / "state.json").write_text(json.dumps({"state": "running", "pid": 77, "beat": 1, "error": "", **state}))


def write_log(book: jobs.Jobs, key: str, *, partial: bool, assets: bool = False, **fields: Any) -> Path:
    batch, game, task, seed = key.split("/")
    folder = book.root / batch / game / "trajectories" / task
    folder.mkdir(parents=True, exist_ok=True)
    data = {"messages": [{"role": "user", "content": FIRST}], "exit_reason": "agent", "elapsed_sec": 1, "partial": partial, **fields}
    path = folder / f"trajectory_seed-{seed}{'.partial' if partial else ''}.json"
    path.write_text(json.dumps(data))
    if not partial:
        path.with_name(f"trajectory_seed-{seed}.partial.json").unlink(missing_ok=True)
    return folder


def end(book: jobs.Jobs, key: str) -> None:
    beat(book, key, state="done")


# --- one run, from the click to the result -----------------------------------------------------


def test_a_run_is_shown_before_its_first_log_and_while_it_is_graded(book: jobs.Jobs) -> None:
    store = store_of(book)
    key = book.start({"model": "lfm3-x", "task": "mp-dev-02"})
    job = json.loads(book.machine.started[0].read_text())
    assert job["game"] == "redrunner" and job["graded"] and Path(job["dataset"], "mp-dev-02", "task.toml").is_file()

    seen = store.detail(key)
    assert (seen["status"], seen["job"]["stage"], seen["steps"]) == ("running", "setup", [])
    beat(book, key)
    write_log(book, key, partial=True, exit_reason="running")
    assert store.detail(key)["job"]["stage"] == "model"
    write_log(book, key, partial=True)
    seen = store.detail(key)
    assert (seen["status"], seen["job"]["stage"]) == ("running", "grade")
    write_log(book, key, partial=False, reward=1.0)
    assert store.detail(key)["status"] == "passed"
    assert [r["key"] for r in store.index()["runs"]] == [key]


def test_a_launcher_that_dies_is_a_stopped_run_with_a_reason(book: jobs.Jobs) -> None:
    key = book.start({"model": "lfm3-x", "task": "mp-dev-07"})
    beat(book, key)
    write_log(book, key, partial=True, exit_reason="running")
    old = time.time() - 60
    os.utime(folder_of(book, key) / "state.json", (old, old))
    seen = store_of(book).detail(key)
    assert seen["status"] == "stopped" and "tắt giữa chừng" in seen["job"]["error"]


def test_an_error_before_the_first_log_reaches_the_page(book: jobs.Jobs) -> None:
    key = book.start({"model": "lfm3-x", "task": "mp-dev-07"})
    beat(book, key, state="failed", error="DockerError: no engine")
    seen = store_of(book).detail(key)
    assert seen["status"] == "stopped" and seen["job"]["error"] == "DockerError: no engine"


# --- what is refused ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("asked", "said"),
    [
        ({"model": "other", "task": "mp-dev-02"}, "Model"),
        ({"model": "lfm3-x", "task": "mp-ex-01"}, "Không có lỗi này"),
        ({"model": "lfm3-x", "task": "../multi-place-exam/x"}, "Không có lỗi này"),
        ({"model": "lfm3-x", "text": "nhân vật bay", "game": "chess"}, "chọn game"),
        ({"model": "lfm3-x", "text": "ngắn", "game": "redrunner"}, "rõ hơn"),
        ({"model": "lfm3-x", "text": "đủ dài để chạy", "after": "ui-0/redrunner/../0"}, "Không tìm thấy"),
    ],
)
def test_a_refused_start_leaves_nothing_behind(book: jobs.Jobs, asked: dict[str, Any], said: str) -> None:
    with pytest.raises(jobs.JobError, match=said):
        book.start(asked, store_of(book).find)
    assert not list(book.root.iterdir()) and not book.machine.started


def test_one_run_at_a_time_and_only_on_a_ready_machine(book: jobs.Jobs) -> None:
    ask = {"model": "lfm3-x", "task": "mp-dev-02"}
    book.machine.has_docker = False
    with pytest.raises(jobs.JobError, match="Docker"):
        book.start(ask)
    book.machine.has_docker, book.machine.has_unity = True, True
    with pytest.raises(jobs.JobError, match="Unity"):
        book.start(ask)
    book.machine.has_unity = False
    book.start(ask)
    with pytest.raises(jobs.JobError, match="đang chạy một run"):
        book.start(ask)
    assert len(book.machine.started) == 1


def test_stop_asks_first_and_kills_only_when_told(book: jobs.Jobs) -> None:
    key = book.start({"model": "lfm3-x", "task": "mp-dev-02"})
    beat(book, key)
    book.stop(key)
    assert (folder_of(book, key) / "stop").exists() and not book.machine.killed
    assert store_of(book).detail(key)["job"]["stopping"]
    book.stop(key, now=True)
    assert book.machine.killed == [77]
    write_log(book, key, partial=True, exit_reason="cancelled")
    end(book, key)
    seen = store_of(book).detail(key)
    assert seen["status"] == "stopped" and not seen["job"]["error"]
    with pytest.raises(jobs.JobError):
        book.stop(key)
    with pytest.raises(jobs.JobError):
        book.stop("nanbeige-v8-df-mp8/redrunner/mp-dev-02/0")


# --- the task folders, read with the harness's own code -----------------------------------------


def tree(folder: Path) -> dict[str, bytes]:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


@pytest.mark.parametrize("game", jobs.GAMES)
def test_a_typed_request_gets_the_game_without_a_fault(book: jobs.Jobs, game: str) -> None:
    key = book.start({"model": "lfm3-x", "text": "Cho nhân vật\n\nnhảy cao hơn", "game": game})
    job = json.loads(book.machine.started[0].read_text())
    task = Path(job["dataset"]) / job["task"]
    source = REPO / "tasks" / "multi-place-dev" / jobs.PLAIN[game]
    clean = tree(task_workspace(source).path)
    clean.update(tree(source / "solution" / "files"))
    assert tree(task_workspace(task).path) == clean
    assert (task / "instruction-unity.md").read_text().startswith("Bug report: Cho nhân vật nhảy cao hơn\n\n")
    assert not (task / "tests" / "hidden").exists() and 'kind = "unity"' not in (task / "task.toml").read_text()
    end(book, key)
    write_log(book, key, partial=False, reward=0.0)
    seen = store_of(book).detail(key)
    assert (seen["status"], seen["graded"], seen["ask"]) == ("ungraded", False, "Cho nhân vật nhảy cao hơn")


@pytest.mark.parametrize("task", ["mp-dev-02", "mp-dev-07"])
def test_a_follow_up_starts_from_the_files_the_run_left(book: jobs.Jobs, task: str, tmp_path: Path) -> None:
    store = store_of(book)
    first = book.start({"model": "lfm3-x", "task": task})
    source = REPO / "tasks" / "multi-place-dev" / task
    given = task_workspace(source)

    # what a run leaves: one file changed, one added, one removed
    left = tmp_path / "left"
    for rel, body in tree(given.path / "Assets").items():
        (left / rel).parent.mkdir(parents=True, exist_ok=True)
        (left / rel).write_bytes(body)
    scripts = sorted(p for p in (left / "Scripts").rglob("*.cs"))
    scripts[0].write_text("// changed by the model\n")
    scripts[1].unlink()
    (left / "Scripts" / "New.cs").write_text("class New {}\n")
    folder = write_log(book, first, partial=False, reward=0.0)
    keep_assets(left, folder / "assets_seed-0", base=given.path / "Assets" if given.based else None, key=given.key)
    end(book, first)
    assert store.detail(first)["kept"]

    second = book.start({"model": "lfm3-x", "text": "Vẫn chưa được, thử lại", "after": first}, store.find)
    job = json.loads(book.machine.started[1].read_text())
    made = Path(job["dataset"]) / task
    assert tree(task_workspace(made).path / "Assets") == tree(left)
    assert tree(made / "tests") == tree(source / "tests") and job["graded"]
    report = (made / "instruction-unity.md").read_text().split("\n\n")[0]
    said = json.loads((source / "tests" / "expected.json").read_text())["report"]
    assert report.startswith("Bug report: Vẫn chưa được, thử lại (") and said in report
    seen = store.detail(second)
    assert (seen["after"], seen["ask"]) == (first, "Vẫn chưa được, thử lại")


def test_no_follow_up_without_the_files(book: jobs.Jobs) -> None:
    store = store_of(book)
    key = book.start({"model": "lfm3-x", "task": "mp-dev-02"})
    write_log(book, key, partial=False, reward=0.0)
    end(book, key)
    assert not store.detail(key)["kept"]
    with pytest.raises(jobs.JobError, match="không giữ lại"):
        book.start({"model": "lfm3-x", "text": "làm tiếp đi nhé", "after": key}, store.find)


# --- the server --------------------------------------------------------------------------------


@pytest.fixture
def port(book: jobs.Jobs) -> Iterator[int]:
    httpd = server.make_server(store_of(book), 0, book.root)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd.server_address[1]
    httpd.shutdown()
    httpd.server_close()


def send(port: int, method: str, path: str, body: Any = None, **headers: str) -> tuple[int, Any]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    data = None if body is None else body if isinstance(body, str) else json.dumps(body)
    conn.request(method, path, data, {"Content-Type": "application/json", **headers} if method == "POST" else headers)
    reply = conn.getresponse()
    value = json.loads(reply.read())
    conn.close()
    return reply.status, value


def test_start_and_stop_over_http(port: int, book: jobs.Jobs) -> None:
    assert send(port, "GET", "/api/ready") == (200, {"models": ["lfm3-x"], "problem": "", "busy": None})
    status, got = send(port, "POST", "/api/start", {"model": "lfm3-x", "task": "mp-dev-02"}, Origin="http://127.0.0.1:5173")
    assert status == 200 and send(port, "GET", f"/api/runs/{got['key']}")[1]["status"] == "running"
    assert send(port, "GET", "/api/ready")[1]["busy"] == got["key"]
    assert send(port, "POST", "/api/start", {"model": "lfm3-x", "task": "mp-dev-02"})[0] == 409
    assert send(port, "POST", "/api/stop", {"key": got["key"]}) == (200, {"ok": True})


@pytest.mark.parametrize(
    ("body", "headers", "status"),
    [
        ({"task": "mp-dev-02"}, {"Origin": "https://evil.example"}, 403),
        ({"task": "mp-dev-02"}, {"Origin": "null"}, 403),
        ({"task": "mp-dev-02"}, {"Host": "evil.example"}, 403),
        ({"task": "mp-dev-02"}, {"Content-Type": "text/plain"}, 400),
        ("[1]", {}, 400),
        ("{", {}, 400),
        ("x" * (server.MAX_BODY + 1), {}, 400),
    ],
)
def test_other_pages_cannot_start_a_run(port: int, book: jobs.Jobs, body: Any, headers: dict[str, str], status: int) -> None:
    assert send(port, "POST", "/api/start", body, **headers)[0] == status
    assert not book.machine.started


def test_live_text(port: int, book: jobs.Jobs) -> None:
    key = "terminal/redrunner/mp-dev-02/0"  # also for a run that was not started here
    folder = write_log(book, key, partial=True, exit_reason="running")
    assert send(port, "GET", f"/api/live/{key}") == (200, None)
    live = folder / "trajectory_seed-0.live.json"
    live.write_text(json.dumps({"turn": 1, "think": "xem gai", "say": "", "tool": "Read", "chars": 7, "at": 1.0}))
    assert send(port, "GET", f"/api/live/{key}")[1] == {"turn": 1, "think": "xem gai", "say": "", "tool": "Read", "chars": 7}
    assert [r["key"] for r in store_of(book).index()["runs"]] == [key]  # the live file is no run
    old = time.time() - 300
    os.utime(live, (old, old))
    assert send(port, "GET", f"/api/live/{key}")[1] is None
    assert send(port, "GET", "/api/live/..%2f..%2fx/0")[1] is None
