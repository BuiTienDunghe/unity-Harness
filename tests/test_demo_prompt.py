"""Tests for the prompt mode of the demo studio (scripts/demo/prompt_runner.py)."""

from __future__ import annotations

import json
import tempfile
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from frognano.datasets.workspace import task_workspace
from frognano.unity.grading import solved_assets
from scripts.demo import prompt_runner as pr
from scripts.demo.server import DemoState, make_handler


@pytest.fixture
def server(monkeypatch, tmp_path):
    monkeypatch.setattr(pr, "RUNS_ROOT", tmp_path / "runs")
    started = []
    monkeypatch.setattr(pr.PromptRunner, "run", lambda self: started.append(self))
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(DemoState()))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}", started
    httpd.shutdown()
    httpd.server_close()


@pytest.fixture
def short_dir():
    """tmp_path is too long for the game's files on Windows (260 characters)."""
    with tempfile.TemporaryDirectory(prefix="fu", ignore_cleanup_errors=True) as tmp:
        yield Path(tmp)


def call(url, payload=None, **headers):
    data = None if payload is None else json.dumps(payload).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data, headers), timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


def test_presets_are_complete_and_their_buggy_games_exist():
    rows = pr.presets()
    assert len(rows) == 30 and len({r["id"] for r in rows}) == 30
    for row in rows:
        assert pr.check_prompt(row["vi"]) and pr.check_prompt(row["en"])
        if row["start"]:
            assert row["start_title"] and pr.bug_task_dir(row["start"]).is_dir()


def test_prompt_length_is_checked():
    assert pr.check_prompt("  đổi màu\n nền trời ") == "đổi màu nền trời"
    for bad in (None, "", "ngắn", "x" * (pr.MAX_PROMPT + 1)):
        with pytest.raises(ValueError):
            pr.check_prompt(bad)


def test_a_prompt_on_a_buggy_game_starts_from_that_game(monkeypatch, short_dir):
    monkeypatch.setenv("FROGNANO_WORKSPACE_CACHE", str(short_dir / "c"))
    run_dir = short_dir / "free-ui-1"
    run_dir.mkdir()
    task = pr.build_prompt_task("Màn hình kết thúc hiện sau 2 giây.", "rr-test-c4-end-delay", run_dir)
    rel = "Assets/Scripts/RedRunner/GameManager.cs"
    built = (task_workspace(task).path / rel).read_text(encoding="utf-8")
    bug = pr.bug_task_dir("rr-test-c4-end-delay") / "workspace" / rel
    assert built == bug.read_text(encoding="utf-8")
    assert built != (pr.ft.BASE / rel).read_text(encoding="utf-8")
    assert "Màn hình kết thúc hiện sau 2 giây." in (task / "instruction-unity.md").read_text(encoding="utf-8")
    # The grader needs a reference that passes every hidden test: the bug's fix, not the buggy game.
    with tempfile.TemporaryDirectory(prefix="fv", ignore_cleanup_errors=True) as tmp:
        solved = (solved_assets(task, Path(tmp)) / rel.removeprefix("Assets/")).read_text("utf-8")
    assert "WaitForSeconds(1.5f)" in solved


@pytest.mark.parametrize("start", sorted(pr.buggy_starts()))
def test_every_buggy_start_has_a_fix_that_restores_the_game(start):
    bug = pr.bug_task_dir(start)
    fault = {p.relative_to(bug / "workspace") for p in (bug / "workspace").rglob("*") if p.is_file()}
    deleted = json.loads((bug / "workspace.json").read_text("utf-8")).get("deleted") or []
    fault |= {Path(d) for d in deleted}
    assert fault
    for rel in fault:
        fixed = bug / "solution" / "files" / rel
        original = (pr.ft.BASE / rel).read_bytes().replace(b"\r\n", b"\n")
        assert fixed.read_bytes().replace(b"\r\n", b"\n") == original


def test_outcome_never_calls_an_unchanged_game_done():
    ep = {
        "status": "completed", "error": None, "files": [], "graded": True,
        "compile_errors": [], "failed_tests": [],
    }  # fmt: skip
    assert pr.outcome(ep, "")[0] == "bad"
    assert pr.outcome({**ep, "files": [{"path": "a"}]}, "")[0] == "ok"
    assert pr.outcome({**ep, "files": [{"path": "a"}], "failed_tests": ["T"]}, "")[0] == "warn"
    assert pr.outcome({**ep, "files": [{"path": "a"}], "compile_errors": ["x"]}, "")[0] == "bad"


def test_a_prompt_runs_only_from_this_machine(server):
    url, started = server
    body = {"mode": "prompt", "prompt": "Tăng tốc độ tối đa lên 12.", "on_this_machine": True}
    for header in ({"Host": "x.trycloudflare.com"}, {"Cf-Connecting-Ip": "1.2.3.4"}):
        status, reply = call(url + "/api/start", body, **header)
        assert status == 400 and not reply["ok"]
        assert call(url + "/api/prompts", **header)[1]["allowed"] is False
    assert not started
    assert call(url + "/api/start", body)[0] == 200
    assert call(url + "/api/prompts")[1]["allowed"] is True
    assert [r.prompt for r in started] == ["Tăng tốc độ tối đa lên 12."]


def test_bad_start_or_model_is_refused(server):
    url, started = server
    body = {"mode": "prompt", "prompt": "Tăng tốc độ tối đa lên 12."}
    assert call(url + "/api/start", {**body, "start": "../x"})[0] == 400
    assert call(url + "/api/start", {**body, "model_name": "other"})[0] == 400
    assert not started


def test_leftovers_of_a_stopped_run_go_and_others_stay(monkeypatch, tmp_path):
    class Done:
        stdout = ""

    monkeypatch.setattr(pr.subprocess, "run", lambda *a, **k: Done())
    monkeypatch.setenv("FROGNANO_UNITY_WORKSPACES", str(tmp_path))
    for name in ("free-ui-1-0-1-ab", "free-ui-12-0-1-ab"):
        (tmp_path / "fs" / name / "Assets").mkdir(parents=True)
        (tmp_path / "fs" / f"{name}.editor.log").write_text("", encoding="utf-8")
    pr.remove_leftovers("free-ui-1")
    left = sorted(p.name for p in (tmp_path / "fs").iterdir())
    assert left == ["free-ui-12-0-1-ab", "free-ui-12-0-1-ab.editor.log"]


def test_a_link_visitor_can_only_watch_a_stored_run(server, monkeypatch):
    from scripts.demo import server as srv

    url, _ = server
    launched = []
    monkeypatch.setattr(srv.DemoState, "_launch", lambda self, runner, mode: launched.append((mode, runner)))
    monkeypatch.setattr(srv, "list_available_tasks", lambda **kw: ["rr-test-a4-water-trigger"])
    away = {"Cf-Connecting-Ip": "1.2.3.4"}
    for body in ({"mode": "live"}, {"mode": "replay", "dry_run": False}):
        status, reply = call(url + "/api/start", {**body, "on_this_machine": True}, **away)
        assert status == 400 and not reply["ok"]
    assert not launched
    assert call(url + "/api/start", {"mode": "replay", "dry_run": True}, **away)[0] == 200
    assert [(m, r.dry_run) for m, r in launched] == [("replay", True)]

    # while this machine runs something with Unity, a visitor can neither replace nor stop it
    monkeypatch.setattr(srv.DemoState, "held_by_this_machine", lambda self: True)
    assert call(url + "/api/start", {"mode": "replay", "dry_run": True}, **away)[0] == 400
    assert call(url + "/api/stop", {}, **away)[0] == 403
    assert call(url + "/api/pause", {"paused": True}, **away)[0] == 403
    assert call(url + "/api/stop", {})[0] == 200
    assert len(launched) == 1


def test_only_a_running_unity_or_model_run_is_held(monkeypatch):
    from scripts.demo import server as srv

    class Alive:
        def is_alive(self):
            return True

    state = srv.DemoState()
    assert state.held_by_this_machine() is False
    dry = srv.GuidedReplayRunner(task_id="t", arm_key="q-v5", dry_run=True, emit=lambda e: None)
    gui = srv.GuidedReplayRunner(task_id="t", arm_key="q-v5", dry_run=False, emit=lambda e: None)
    state._thread = Alive()
    state._runner = dry
    assert state.held_by_this_machine() is False
    state._runner = gui
    assert state.held_by_this_machine() is True


def test_a_link_visitor_never_sees_the_account_name_in_a_path(server, monkeypatch):
    from scripts.demo import server as srv

    url, _ = server
    monkeypatch.setattr(srv, "ACCOUNT_NAME", "somebody")
    monkeypatch.setattr(srv, "load_latest_benchmark", lambda: {"note": r"C:\Users\somebody\uw\p"})
    away = call(url + "/api/meta", **{"Cf-Connecting-Ip": "1.2.3.4"})[1]
    assert away["latest"]["note"] == r"C:\Users\user\uw\p"
    assert call(url + "/api/meta")[1]["latest"]["note"] == r"C:\Users\somebody\uw\p"


def test_poll_returns_the_events_after_a_number(server):
    from scripts.demo import server as srv

    url, _ = server
    state = srv.DemoState()
    for i in range(srv.MAX_HISTORY + 5):
        state.emit({"n": i})
    seq, events = state.events_since(srv.MAX_HISTORY + 3)
    assert seq == srv.MAX_HISTORY + 5 and [e["n"] for e in events] == [srv.MAX_HISTORY + 3, srv.MAX_HISTORY + 4]
    assert len(state.events_since(0)[1]) == srv.MAX_HISTORY  # bounded

    reply = call(url + "/api/poll?since=abc")[1]
    assert reply == {"seq": 0, "events": []}
    status, started = call(url + "/api/start", {"mode": "prompt", "prompt": "Tăng tốc độ tối đa lên 12."})
    assert status == 200 and started["since"] == 0
