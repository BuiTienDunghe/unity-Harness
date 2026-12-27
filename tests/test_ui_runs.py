"""The run viewer: log parsing (scripts/ui/runs.py) and its local server (scripts/ui/server.py)."""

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

from scripts.ui import runs, server

REPO = Path(__file__).resolve().parents[1]
REAL = REPO / "docs/reports/nanbeige-v8-2026-12-27/runs"

PROMPT = (
    "Bug report: The player cannot jump.\n\n"
    "The project is in /app; scripts are text files.\n\n---\n"
    "[harness] Current visible test result:\n"
    "EditMode tests: 1/3 passed, 2 failed.\n"
    "- JumpWorks, RunWorks:\n  Violated: x\n"
    "Measured in the project: Jump.height differs from its peers."
)
READ_OUT = (
    "Assets/A.cs\n1. int x;  # [harness] layer 'Default'\n\n"
    "[harness] Values saved for the fields of this script.\n- Assets/S.unity 'A': x = 1"
)
EDIT_OUT = (
    "Edited Assets/A.cs (1 replacement).\n"
    "old_string matched lines 1-2 only with different indentation; it was applied there.\n"
    "Lines 1-3 after the edit:\n1. a"
)
TESTS_OUT = (
    "EditMode tests: 3/3 passed, 0 failed.\n"
    "[harness] 3/3 visible tests pass (before: 1/3 visible tests pass). Change kept."
)


def call(cid: str, name: str, **args: Any) -> dict[str, Any]:
    return {
        "id": cid,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(args)},
    }


def reply(cid: str, content: str) -> dict[str, Any]:
    return {"role": "tool", "tool_call_id": cid, "content": content}


def say(content: str, *calls: dict[str, Any]) -> dict[str, Any]:
    return {"role": "assistant", "content": content, "tool_calls": list(calls)}


def write_log(
    root: Path,
    messages: list[dict[str, Any]],
    *,
    batch: str = "b1",
    game: str = "redrunner",
    task: str = "t1",
    seed: int = 0,
    partial: bool = False,
    **fields: Any,
) -> Path:
    folder = root / batch / game / "trajectories" / task
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"trajectory_seed-{seed}{'.partial' if partial else ''}.json"
    head = [{"role": "system", "content": "SYS"}, {"role": "user", "content": PROMPT}]
    data = {
        "messages": head + messages,
        "exit_reason": "agent",
        "elapsed_sec": 12.34,
        "partial": partial,
        **fields,
    }
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def full_run(root: Path, **fields: Any) -> Path:
    messages = [
        say(
            "<think>look first</think>I read it.",
            call("c1", "Read", file_path="/app/Assets/A.cs"),
            call(
                "c2",
                "Edit",
                file_path="/app/Assets/A.cs",
                old_string="a\nb",
                new_string="a\nc\nd",
            ),
        ),
        reply("c1", READ_OUT),
        reply("c2", EDIT_OUT),
        say("", call("c3", "run_tests")),
        reply("c3", TESTS_OUT),
    ]
    extension = {
        "model_requests": [
            {"turn": 1, "sec": 2.04, "prompt_tokens": 100},
            {"turn": 2, "sec": 3.0, "prompt_tokens": 250},
        ],
        "v8": {"compile_checks": 1, "state_log": [{"step": 2, "text": "[state] now"}]},
    }
    grade = {"outcomes": {"a": "passed", "b": "failed", "c": "passed"}}
    return write_log(
        root,
        messages,
        reward=1.0,
        leaf_extension=extension,
        unity_grade=grade,
        **fields,
    )


def only(store: runs.RunStore) -> dict[str, Any]:
    keys = [r["key"] for r in store.index()["runs"]]
    assert len(keys) == 1
    detail = store.detail(keys[0])
    assert detail is not None
    return detail


def kinds(turn: dict[str, Any]) -> list[str]:
    return [n["kind"] for n in turn["notes"]]


# --- a full run ---------------------------------------------------------------------


def test_full_run(tmp_path: Path) -> None:
    full_run(tmp_path)
    detail = only(runs.RunStore([tmp_path], repo=tmp_path))
    assert detail["key"] == "b1/redrunner/t1/0"
    assert (detail["status"], detail["exit"], detail["turns"]) == ("passed", "agent", 2)
    assert detail["elapsed"] == 12.3
    assert detail["first"] == {"p": 1, "t": 3, "f": ["JumpWorks", "RunWorks"]}
    assert detail["last"] == {"p": 3, "t": 3, "f": []}
    assert detail["hidden"] == {"p": 2, "t": 3}
    assert detail["report"] == "The player cannot jump."
    assert detail["pretest"].startswith("[harness] Current visible test result")
    assert detail["peers"].startswith("Measured in the project")
    assert detail["system"] == "SYS"
    one, two = detail["steps"]
    assert (one["sec"], one["ctx"], one["think"], one["say"]) == (
        2.0,
        100,
        "look first",
        "I read it.",
    )
    read, edit = one["calls"]
    assert read["file"] == "Assets/A.cs" and read["ok"] is True and "edit" not in read
    assert read["out"].endswith("layer 'Default'") and "Values saved" not in read["out"]
    assert edit["ok"] is True and edit["edit"] == {
        "old": "a\nb",
        "new": "a\nc\nd",
        "add": 2,
        "del": 1,
    }
    assert sorted(kinds(one)) == [
        "compile_check",
        "edit_reindent",
        "read_annotations",
        "saved_values",
    ]
    assert [n["text"] for n in one["notes"] if n["kind"] == "compile_check"] == [""]
    assert kinds(two) == ["state_block", "ledger"]
    assert two["calls"][0]["test"] == {"p": 3, "t": 3, "f": []}
    assert two["test"] == {"p": 3, "t": 3, "f": []}
    assert one["test"] is None


@pytest.mark.parametrize("field", ["reasoning_content", "reasoning"])
def test_thinking_in_a_field_of_its_own(tmp_path: Path, field: str) -> None:
    write_log(tmp_path, [{**say(""), field: "Look at the spike.\n"}, say("<think>a</think>b")])
    first, second = only(runs.RunStore([tmp_path]))["steps"]
    assert (first["think"], first["say"]) == ("Look at the spike.", "")
    assert (second["think"], second["say"]) == ("a", "b")


def test_compile_error_and_background_note(tmp_path: Path) -> None:
    errors = "Compile errors (tests not run):\n- A.cs(1,1): error CS1002"
    background = "[harness] Test run after your last edit:\nEditMode tests: 2/3 passed, 1 failed.\n- RunWorks:\n  x"
    messages = [
        say(
            "",
            call("c1", "Edit", file_path="Assets/A.cs", old_string="a", new_string="b"),
        ),
        reply("c1", f"Edited Assets/A.cs (1 replacement).\n{errors}"),
        say("", call("c2", "Read", file_path="Assets/A.cs")),
        reply("c2", f"Assets/A.cs\n1. x\n\n{background}"),
        say("", call("c3", "Read", file_path="Assets/A.cs")),
        # the background note holds the same block: it is not a compile check
        reply("c3", f"Assets/A.cs\n1. x\n\n{background}\n{errors}"),
    ]
    write_log(
        tmp_path, messages, reward=0.0, leaf_extension={"v8": {"compile_checks": 1}}
    )
    one, two, three = only(runs.RunStore([tmp_path], repo=tmp_path))["steps"]
    assert kinds(one) == ["compile_check"] and one["notes"][0]["text"] == errors
    assert (
        one["calls"][0]["ok"] is True and "Compile errors" not in one["calls"][0]["out"]
    )
    assert kinds(two) == ["background"]
    assert two["test"] == {"p": 2, "t": 3, "f": ["RunWorks"]}
    assert two["calls"][0]["out"] == "Assets/A.cs\n1. x"
    assert kinds(three) == ["background"] and errors in three["notes"][0]["text"]


def test_long_text_is_cut_but_edit_strings_are_not(tmp_path: Path) -> None:
    big = "x" * 5000
    messages = [
        say(
            "<think>" + "t" * 25000 + "</think>",
            call("c1", "Edit", file_path="f", old_string=big, new_string=big + "y"),
        ),
        reply("c1", "Edited f (1 replacement).\n" + big),
    ]
    write_log(tmp_path, messages, reward=0.0)
    turn = only(runs.RunStore([tmp_path], repo=tmp_path))["steps"][0]
    assert turn["think"].endswith("\n… còn 5000 ký tự") and len(turn["think"]) < 20100
    assert turn["calls"][0]["out"].endswith("\n… còn 1026 ký tự")
    assert len(turn["calls"][0]["edit"]["old"]) == 5000


# --- partial logs, odd logs ---------------------------------------------------------


def test_partial_running_and_stale(tmp_path: Path) -> None:
    messages = [say("thinking", call("c1", "Read", file_path="f"))]
    fresh = write_log(
        tmp_path,
        messages,
        task="fresh",
        partial=True,
        exit_reason="running",
        context_tokens=999,
    )
    old = write_log(tmp_path, messages, task="old", partial=True, exit_reason="running")
    done = write_log(
        tmp_path, messages, task="done", partial=True, exit_reason="max_time"
    )
    os.utime(old, (time.time() - 3600,) * 2)
    status = {
        r["task"]: r["status"]
        for r in runs.RunStore([tmp_path], repo=tmp_path).index()["runs"]
    }
    assert status == {"fresh": "running", "old": "stopped", "done": "ungraded"}
    detail = runs.RunStore([tmp_path], repo=tmp_path).detail("b1/redrunner/fresh/0")
    assert detail is not None
    turn = detail["steps"][0]
    assert (turn["sec"], turn["ctx"], detail["hidden"]) == (None, None, None)
    assert turn["calls"][0]["out"] == "" and turn["calls"][0]["ok"] is None
    assert fresh.exists() and done.exists()


def test_a_new_file_in_a_report_is_not_a_running_run(tmp_path: Path) -> None:
    """After a git clone every log is new, also one that stopped halfway."""
    for root, status in ((tmp_path / "x-2026-12-27" / "runs", "stopped"), (tmp_path / "uw" / "runs", "running")):
        write_log(root, [say("a")], partial=True, exit_reason="running")
        assert only(runs.RunStore([root]))["status"] == status


def test_full_beats_partial_and_newer_root_wins(tmp_path: Path) -> None:
    a, b = tmp_path / "a", tmp_path / "b"
    write_log(a, [say("p")], partial=True, exit_reason="running")
    old = full_run(a)
    assert runs.RunStore([a]).index()["runs"][0]["status"] == "passed"
    new = full_run(b, elapsed_sec=99.0)
    os.utime(old, (time.time() - 100,) * 2)
    runs_ = runs.RunStore([a, b]).index()["runs"]
    assert len(runs_) == 1 and runs_[0]["elapsed"] == 99.0
    assert new.exists()


def test_unanswered_extra_and_misordered_tool_messages(tmp_path: Path) -> None:
    messages = [
        reply("lost", "before any assistant message"),
        say(
            "",
            call("c1", "Read", file_path="a"),
            call("c2", "Search", query="q", path="Assets"),
        ),
        reply("c2", "Nothing in Assets matches 'q'."),
        reply("zzz", "FileNotFoundError: [Errno 2] No such file"),
        reply("c9", "one too many"),
    ]
    write_log(tmp_path, messages, reward=0.0)
    first, second = only(runs.RunStore([tmp_path], repo=tmp_path))["steps"][0]["calls"]
    assert second["out"].startswith("Nothing in Assets") and second["file"] == "Assets"
    assert first["out"].startswith("FileNotFoundError") and first["ok"] is False


def test_broken_json_keeps_last_good_parse(tmp_path: Path) -> None:
    path = full_run(tmp_path)
    store = runs.RunStore([tmp_path], repo=tmp_path)
    assert store.index()["runs"][0]["turns"] == 2
    path.write_text('{"messages": [', encoding="utf-8")
    assert store.index()["runs"][0]["turns"] == 2
    assert store.detail("b1/redrunner/t1/0") is not None
    # a log that never parsed is skipped
    write_log(tmp_path, [], task="t2").write_text("{", encoding="utf-8")
    assert [r["task"] for r in store.index()["runs"]] == ["t1"]


def test_visible_test_names_need_to_match_the_report(tmp_path: Path) -> None:
    source = tmp_path / "games/redrunner/Assets/Tests/Visible/VisibleKeypointTests.cs"
    source.parent.mkdir(parents=True)
    methods = "\n".join(
        f"public void {n}() {{}}" for n in ("JumpWorks", "RunWorks", "Third")
    )
    source.write_text(methods, encoding="utf-8")
    full_run(tmp_path)
    assert only(runs.RunStore([tmp_path], repo=tmp_path))["names"] == [
        "JumpWorks",
        "RunWorks",
        "Third",
    ]
    source.write_text(methods + "\npublic void Fourth() {}", encoding="utf-8")
    runs._names_in.cache_clear()
    assert only(runs.RunStore([tmp_path], repo=tmp_path))["names"] == []


def test_harness_info_and_counts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = tmp_path / "c.yaml"
    config.write_text(
        "max_steps: 50\nmax_total_time_sec: ${NOPE_TIME:-1800}\nmax_context_tokens: ${NOPE_CTX:-100}\n"
        "unity:\n  v8: true\n  keep: false\n  note: text\n  v8_off: [revert]\n"
        "model:\n  max_tokens_per_turn: 15000\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("NOPE_CTX", "200")
    full_run(tmp_path / "logs")
    info = runs.RunStore([tmp_path / "logs"], repo=tmp_path, config=config).harness()
    assert info["limits"] == {
        "steps": 50,
        "seconds": 1800,
        "context": 200,
        "output": 15000,
    }
    assert info["flags"] == {"v8": True, "keep": False} and info["off"] == ["revert"]
    assert info["counts"]["saved_values"] == 1 and info["counts"]["state_block"] == 1
    assert info["counts"]["background"] == 0
    assert (info["counts"]["pretest"], info["counts"]["consistency"]) == (1, 1)
    with pytest.raises(runs.ConfigError):
        runs.RunStore([], repo=tmp_path, config=tmp_path / "missing.yaml").harness()


# --- the server ---------------------------------------------------------------------


@pytest.fixture
def web(tmp_path: Path) -> Iterator[tuple[int, Path]]:
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text(
        "<!doctype html><title>app</title>", encoding="utf-8"
    )
    (dist / "assets" / "app.js").write_text("let a = 1;", encoding="utf-8")
    (dist / "clip.mp4").write_bytes(bytes(range(100)))
    (tmp_path / "secret.txt").write_text("secret", encoding="utf-8")
    full_run(tmp_path / "logs")
    store = runs.RunStore(
        [tmp_path / "logs"], repo=tmp_path, config=tmp_path / "none.yaml"
    )
    httpd = server.make_server(store, 0, dist)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield httpd.server_address[1], dist
    httpd.shutdown()
    httpd.server_close()


def fetch(port: int, path: str, **headers: str) -> tuple[int, dict[str, str], bytes]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.request("GET", path, headers=headers)
    response = conn.getresponse()
    body = response.read()
    conn.close()
    return response.status, {k.lower(): v for k, v in response.getheaders()}, body


def test_api(web: tuple[int, Path]) -> None:
    port, _ = web
    status, headers, body = fetch(port, "/api/index")
    assert status == 200 and headers["cache-control"] == "no-store"
    assert headers["content-type"] == "application/json; charset=utf-8"
    assert json.loads(body)["runs"][0]["key"] == "b1/redrunner/t1/0"
    status, _, body = fetch(port, "/api/runs/b1/redrunner/t1/0")
    assert (
        status == 200
        and json.loads(body)["steps"][1]["calls"][0]["tool"] == "run_tests"
    )
    status, _, body = fetch(port, "/api/runs/b1/redrunner/nope/0")
    assert status == 404 and "error" in json.loads(body)
    assert fetch(port, "/api/runs/..%2f..%2fsecret/0")[0] == 404
    assert fetch(port, "/api/harness")[0] == 503  # no config in the temporary repo
    status, headers, body = fetch(port, "/api/index", **{"Accept-Encoding": "gzip"})
    assert headers["content-encoding"] == "gzip" and body[:2] == b"\x1f\x8b"


def test_bad_host_is_refused(web: tuple[int, Path]) -> None:
    port, _ = web
    assert fetch(port, "/api/index", Host="evil.example")[0] == 403
    assert fetch(port, "/api/index", Host="localhost.evil.example:80")[0] == 403
    assert fetch(port, "/", Host="evil.example")[0] == 403
    assert fetch(port, "/api/index", Host=f"localhost:{port}")[0] == 200


def test_static_files(web: tuple[int, Path]) -> None:
    port, dist = web
    status, headers, body = fetch(port, "/assets/app.js")
    assert status == 200 and headers["content-type"].startswith("text/javascript")
    assert (
        fetch(port, "/")[2]
        == fetch(port, "/some/route")[2]
        == (dist / "index.html").read_bytes()
    )
    assert fetch(port, "/assets/missing.js")[0] == 404
    status, headers, body = fetch(port, "/clip.mp4", Range="bytes=10-19")
    assert status == 206 and body == bytes(range(10, 20))
    assert headers["content-range"] == "bytes 10-19/100"


@pytest.mark.parametrize(
    "path",
    [
        "/../secret.txt",
        "/assets/../../secret.txt",
        "/%2e%2e/secret.txt",
        "/..%2fsecret.txt",
        "/a%5c..%5csecret.txt",
    ],
)
def test_traversal_is_refused(web: tuple[int, Path], path: str) -> None:
    port, _ = web
    status, _, body = fetch(port, path)
    assert status in (403, 404) and b"secret" not in body


def test_page_that_says_to_build(tmp_path: Path) -> None:
    httpd = server.make_server(runs.RunStore([], repo=tmp_path), 0, tmp_path / "none")
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        status, headers, body = fetch(httpd.server_address[1], "/")
    finally:
        httpd.shutdown()
        httpd.server_close()
    assert status == 200 and headers["content-type"].startswith("text/plain")
    assert (
        b"npm install" in body
        and b"npm run build" in body
        and "Chưa có".encode() in body
    )
    assert httpd.server_address[0] == "127.0.0.1"


# --- the real logs of 2026-12-27 ----------------------------------------------------

real = pytest.mark.skipif(
    not REAL.is_dir(), reason="saved runs are not in this checkout"
)
EXPECTED_STATUS = {
    "nanbeige-v8-df-mf10/coin-arena/mf-ca-7/0": "passed",
    "nanbeige-v8-df-mf10/redrunner/mf-rr-10/0": "failed",
    "nanbeige-v8-df-mp8/coin-arena/mp-dev-03/0": "passed",
    "nanbeige-v8-df-mp8/coin-arena/mp-dev-04/0": "failed",
    "nanbeige-v8-df-mp8/coin-arena/mp-dev-07/0": "passed",
    "nanbeige-v8-df-mp8/redrunner/mp-dev-01/0": "ungraded",
    "nanbeige-v8-df-mp8/redrunner/mp-dev-02/0": "passed",
    "nanbeige-v8-df-mp8/redrunner/mp-dev-05/0": "passed",
    "nanbeige-v8-df-mp8/redrunner/mp-dev-06/0": "ungraded",
    "nanbeige-v8-df-mp8/redrunner/mp-dev-08/0": "passed",
    "nanbeige-v8-mf10/coin-arena/mf-ca-7/0": "passed",
    "nanbeige-v8-mf10/redrunner/mf-rr-10/0": "failed",
    "nanbeige-v8-mp8/redrunner/mp-dev-06/0": "stopped",
}


@real
def test_real_runs_have_the_expected_status() -> None:
    index = runs.RunStore([REAL]).index()
    assert {r["key"]: r["status"] for r in index["runs"]} == EXPECTED_STATUS
    assert [(t["id"], t["faults"]) for t in index["tasks"]][-2:] == [
        ("mf-ca-7", 7),
        ("mf-rr-10", 10),
    ]


@real
def test_real_runs_agree_with_the_telemetry_of_the_log() -> None:
    store = runs.RunStore([REAL])
    checked = 0
    for found, run, _ in store.runs():
        data = json.loads(found.path.read_text(encoding="utf-8"))
        assistants = sum(m["role"] == "assistant" for m in data["messages"])
        assert run.summary["turns"] == len(run.extra["steps"]) == assistants, found.key
        extension = data.get("leaf_extension")
        if not extension:
            continue  # a partial log has no telemetry
        checked += 1
        v8 = extension["v8"]
        notes = [n for t in run.extra["steps"] for n in t["notes"]]
        count = lambda kind: [n for n in notes if n["kind"] == kind]  # noqa: E731
        assert len(count("edit_reindent")) == extension["edit_reindent"], found.key
        assert len(count("saved_values")) == v8["saved_value_notes"], found.key
        assert len(count("state_block")) == len(v8["state_log"]), found.key
        assert len(count("compile_check")) == v8["compile_checks"], found.key
        assert (
            len([n for n in count("compile_check") if n["text"]])
            == v8["compile_errors"]
        ), found.key
        # read_annotations is counted by the harness as the reads of both annotation kinds
        reads = extension["read_annotations"]["reads"] + extension["line_runs"]["reads"]
        assert len(count("read_annotations")) == reads, found.key
    assert checked == 10


@real
def test_real_runs_serve_valid_json_and_names() -> None:
    store = runs.RunStore([REAL])
    for summary in store.index()["runs"]:
        detail = store.detail(summary["key"])
        assert detail is not None
        json.dumps(detail, ensure_ascii=False)
        assert len(detail["names"]) == detail["first"]["t"], summary["key"]
    assert store.harness()["off"] == ["revert", "green_stop"]


def test_failures_past_the_first_kinds_are_named() -> None:
    report = (
        "PlayMode tests: 1/4 passed, 3 failed.\n"
        "- A_One, B_Two:\n  Violated: x\n"
        "... 1 more kinds of failure\n"
        "Logged when A_One failed: x = 1\n"
        "Logged when C_Three failed: x = 2\n"
    )
    assert runs.parse_tests(report) == {
        "p": 1,
        "t": 4,
        "f": ["A_One", "B_Two", "C_Three"],
    }


def test_real_logs_name_every_failing_test() -> None:
    store = runs.RunStore(runs.default_roots())
    for found, run, _ in store.runs():
        results = [run.summary["first"], *(s["test"] for s in run.extra["steps"])]
        for result in filter(None, results):
            assert len(result["f"]) == result["t"] - result["p"], found.key


def test_first_message_with_a_record_of_earlier_rounds() -> None:
    result = "PlayMode tests: 13/14 passed, 1 failed.\n- A_One:\n  Violated: x"
    for heading in (
        "---\n[harness] Current visible test result:",
        "The harness has run the visible tests. The result:",
    ):
        text = (
            "Bug report: It breaks.\n\nThe project is in /app; fix it.\n\n---\n"
            "[harness] Previous attempt record (not part of the bug report):\n"
            f"- a.cs line 3: x -> y\n\n{heading}\n{result}\n"
            "Measured in the project:\n- 'Middle' differs"
        )
        report, prompt, record, pretest, peers = runs._first_message(text)
        assert report == "It breaks."
        assert prompt.endswith("fix it.")
        assert record.startswith("[harness] Previous attempt") and "x -> y" in record
        assert runs.parse_tests(pretest) == {"p": 13, "t": 14, "f": ["A_One"]}
        assert peers.startswith("Measured in the project:")


def test_model_and_date_come_from_the_files_next_to_the_log(tmp_path: Path) -> None:
    root = tmp_path / "report-2026-12-27" / "runs"
    log = root / "b" / "redrunner" / "trajectories" / "t" / "trajectory_seed-0.json"
    log.parent.mkdir(parents=True)
    log.write_text(json.dumps({"messages": [], "reward": 1.0}), encoding="utf-8")
    config = root / "b" / "redrunner" / "config.json"
    config.write_text(json.dumps({"model": {"name": "lfm3-1.7b"}}), encoding="utf-8")
    [run] = runs.RunStore([root]).index()["runs"]
    assert (run["model"], run["date"]) == ("lfm3-1.7b", "2026-12-27")
    assert run["rounds"] == {"of": 1, "turns": None, "elapsed": None}
