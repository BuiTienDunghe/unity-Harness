"""Live text of the turn being generated, and cancel from outside."""

import json
import threading
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from frognano import runner
from frognano.config import EvalConfig
from frognano.harness.leaf import live_text
from frognano.harness.leaf.agent import LeafAgent, LeafConfig
from frognano.harness.leaf.live_text import LiveText
from frognano.harness.leaf.ollama_client import (
    OllamaChatClient,
    RunCancelled,
    StoppedByHarness,
)

CONFIG = LeafConfig(
    model="m", base_url="http://h/v1", api_key="k",
    max_tokens_per_turn=8192, max_context_tokens=65536,
)


class FakeStream:
    def __init__(self, chunks, on_chunk=None):
        self._chunks = list(chunks)
        self._on_chunk = on_chunk
        self.closed = False

    def __iter__(self):
        for number, item in enumerate(self._chunks, start=1):
            if self.closed:
                break
            if self._on_chunk is not None:
                self._on_chunk(number)
            yield item

    def close(self):
        self.closed = True


def chunk(*, reasoning=None, content=None, tool_delta=None, finish=None):
    delta = SimpleNamespace(
        reasoning=reasoning, reasoning_content=None, content=content, tool_calls=tool_delta
    )
    return SimpleNamespace(
        choices=[SimpleNamespace(delta=delta, finish_reason=finish)], usage=None
    )


def call_delta(*, name=None, arguments=None, id=None):
    return [SimpleNamespace(index=0, id=id, function=SimpleNamespace(name=name, arguments=arguments))]


def a_turn():
    return [
        chunk(reasoning="think "),
        chunk(reasoning="more "),
        chunk(content="say "),
        chunk(content="this", tool_delta=call_delta(name="Read", arguments='{"file', id="c1")),
        chunk(tool_delta=call_delta(arguments='_path":"a.cs"}'), finish="tool_calls"),
    ]


def client_for(monkeypatch, stream):
    monkeypatch.setattr(OllamaChatClient, "_create_stream", lambda self, messages, *, tools: stream)
    # abort_thinking_loop makes the client stream the turn.
    return OllamaChatClient(CONFIG, abort_thinking_loop=True)


def shape(response):
    message = response.choices[0].message
    calls = [(c.id, c.function.name, c.function.arguments) for c in message.tool_calls or []]
    return (message.content, message.reasoning_content, calls, response.choices[0].finish_reason)


def test_a_streamed_turn_is_written_to_the_live_file(tmp_path, monkeypatch):
    path = tmp_path / "trajectory_seed-0.live.json"
    stream = FakeStream(a_turn())
    client = client_for(monkeypatch, stream)
    client.live = LiveText(path, every_sec=0)

    client.complete([], tools=[])

    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["turn"] == 1
    assert saved["think"] == "think more "
    assert saved["say"] == "say this"
    assert saved["tool"] == "Read"
    assert saved["chars"] == len("think more ") + len("say this")
    assert not list(tmp_path.glob(".*.tmp"))


def test_the_file_keeps_the_last_6000_characters_and_the_full_count(tmp_path):
    path = tmp_path / "x.live.json"
    LiveText(path).update(3, "é" * 7000 + "END", "s" * 10, "")
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert len(saved["think"]) == 6000 and saved["think"].endswith("éEND")
    assert saved["chars"] == 7003 + 10
    assert "é" in path.read_text(encoding="utf-8")  # ensure_ascii=False


def test_many_chunks_make_few_writes(tmp_path, monkeypatch):
    now = [100.0]
    monkeypatch.setattr(
        live_text, "time", SimpleNamespace(monotonic=lambda: now[0], time=lambda: 1.0)
    )
    writes = []
    real_replace = live_text.os.replace
    monkeypatch.setattr(live_text.os, "replace", lambda a, b: (writes.append(b), real_replace(a, b)))
    path = tmp_path / "x.live.json"
    stream = FakeStream([chunk(reasoning="x") for _ in range(200)], on_chunk=lambda n: now.__setitem__(0, now[0] + 0.1))
    client = client_for(monkeypatch, stream)
    client.live = LiveText(path, every_sec=0.4)

    client.complete([], tools=[])

    # 200 chunks, 0.1 s apart: one write at the start, then one per 0.4 s.
    assert 1 < len(writes) <= 200 * 0.1 / 0.4 + 2
    assert json.loads(path.read_text())["chars"] < 200  # not written at every chunk


class _Raises(LiveText):
    def due(self):
        return True

    def update(self, *args):
        raise RuntimeError("disk on fire")


@pytest.mark.parametrize("failure", ["update_raises", "replace_denied"])
def test_a_failing_writer_does_not_change_the_response(tmp_path, monkeypatch, failure):
    plain = client_for(monkeypatch, FakeStream(a_turn()))
    expected = shape(plain.complete([], tools=[]))

    if failure == "update_raises":
        live = _Raises(tmp_path / "x.live.json")
    else:
        live = LiveText(tmp_path / "x.live.json", every_sec=0)

        def denied(src, dst):
            raise PermissionError("a reader has the file open")

        monkeypatch.setattr(live_text.os, "replace", denied)
    watched = client_for(monkeypatch, FakeStream(a_turn()))
    watched.live = live

    assert shape(watched.complete([], tools=[])) == expected
    assert not (tmp_path / "x.live.json").exists()


def test_a_write_that_failed_is_tried_again_by_a_later_update(tmp_path, monkeypatch):
    path = tmp_path / "x.live.json"
    live = LiveText(path, every_sec=0)
    real_replace = live_text.os.replace
    monkeypatch.setattr(live_text.os, "replace", lambda a, b: (_ for _ in ()).throw(PermissionError()))
    live.update(1, "a", "", "")
    assert not path.exists()
    monkeypatch.setattr(live_text.os, "replace", real_replace)
    live.update(1, "ab", "", "")
    assert json.loads(path.read_text())["think"] == "ab"
    live.clear()
    assert not path.exists() and not live.tmp.exists()
    live.clear()  # nothing left: still no error


def test_cancel_in_mid_stream_raises_and_closes_the_stream(monkeypatch):
    assert not issubclass(RunCancelled, StoppedByHarness)  # v8 would read that as "all tests pass"
    seen = []
    stream = FakeStream([chunk(reasoning="x") for _ in range(10)], on_chunk=seen.append)
    client = client_for(monkeypatch, stream)
    client.cancelled = lambda: len(seen) >= 3

    with pytest.raises(RunCancelled):
        client.complete([], tools=[])

    assert stream.closed is True
    assert len(seen) == 3  # stopped at the chunk after the flag turned true


class _Environment:
    def instruction(self):
        return "Fix it."

    def patch(self):
        return "diff"

    def execute(self, name, arguments):
        return "ok"


def test_the_agent_ends_a_cancelled_turn_with_exit_reason_cancelled(monkeypatch):
    stop = threading.Event()
    stream = FakeStream([chunk(reasoning="x") for _ in range(10)], on_chunk=lambda n: stop.set() if n == 4 else None)
    client = client_for(monkeypatch, stream)
    client.cancelled = stop.is_set
    checkpoints = []

    result = LeafAgent(CONFIG, client=client).run(
        _Environment(), instance_id="t", seed=0, checkpoint_callback=checkpoints.append, stop_event=stop
    )

    assert stream.closed is True
    assert result["exit_reason"] == "cancelled"
    assert result["error"] is None
    assert result["output_patch"] == ""
    assert checkpoints[-1]["exit_reason"] == "cancelled" and checkpoints[-1]["partial"] is True


def test_an_error_without_cancel_is_still_an_llm_query_error(monkeypatch):
    client = client_for(monkeypatch, FakeStream([]))
    monkeypatch.setattr(OllamaChatClient, "_create_stream", lambda self, messages, *, tools: (_ for _ in ()).throw(ConnectionError("down")))
    result = LeafAgent(CONFIG, client=client).run(
        _Environment(), instance_id="t", seed=0, stop_event=threading.Event()
    )
    assert result["exit_reason"] == "llm_query_error"
    assert "ConnectionError" in result["error"]


def _eval_config(tmp_path: Path) -> EvalConfig:
    return EvalConfig.from_dict(
        {
            "dataset": "swebench_verified",
            "output_dir": str(tmp_path),
            "model": {"name": "model", "base_url": "http://model/v1", "api_key_env": "TEST_MODEL_KEY"},
            "kubernetes": {},
            "max_workers": 2,
        }
    )


def test_run_evaluation_with_a_set_stop_event_starts_no_job(tmp_path, monkeypatch):
    monkeypatch.setenv("TEST_MODEL_KEY", "secret")
    monkeypatch.setattr(
        runner, "load_dataset",
        lambda *a, **k: [{"instance_id": "task-a", "agent_timeout_sec": 300, "source": {}}],
    )
    started = []

    class Runtime:
        def __init__(self, *args, **kwargs):
            started.append(1)

    monkeypatch.setattr(runner, "KubernetesTaskRuntime", Runtime)
    stop = threading.Event()
    stop.set()

    summary = runner.run_evaluation(_eval_config(tmp_path), stop)

    assert started == []
    rows = [json.loads(line) for line in (tmp_path / "results.jsonl").read_text().splitlines()]
    assert [row["exit_reason"] for row in rows] == ["cancelled"]
    assert summary["jobs_completed"] == 0
    assert not list(tmp_path.rglob("*.live.json"))


def _fake_job(monkeypatch, seen, *, update=True):
    class Runtime:
        def __init__(self, task, config, *, run_id):
            pass

        def compute_reward(self):
            return 1.0, "passed"

        def close(self):
            pass

    class Agent:
        def __init__(self, config):
            self.client = OllamaChatClient(config)

        def run(self, environment, *, instance_id, seed, checkpoint_callback, stop_event):
            seen["client"] = self.client
            live = self.client.live
            if live is not None:
                live.update(1, "thinking", "", "")
                seen["file_during_run"] = live.path.is_file()
            seen["cancelled_before"] = self.client.cancelled()
            stop_event.set()
            seen["cancelled_after"] = self.client.cancelled()
            return {"exit_reason": "agent", "output_patch": ""}

    monkeypatch.setattr(runner, "KubernetesTaskRuntime", Runtime)
    monkeypatch.setattr(runner, "LeafEnvironment", lambda runtime: runtime)
    monkeypatch.setattr(runner, "LeafAgent", Agent)
    monkeypatch.setattr(
        runner, "_create_agent", lambda config, leaf_config: Agent(leaf_config)
    )


TASK = {"instance_id": "task-a", "agent_timeout_sec": 300, "source": {}}


def test_the_live_file_is_written_during_a_job_and_gone_after_it(tmp_path, monkeypatch):
    monkeypatch.delenv("FROGNANO_LIVE_TEXT", raising=False)
    seen = {}
    _fake_job(monkeypatch, seen)

    result = runner._run_job(_eval_config(tmp_path), TASK, 0, "key", threading.Event())

    assert result["status"] == "completed"
    assert seen["file_during_run"] is True
    assert seen["cancelled_before"] is False and seen["cancelled_after"] is True
    assert not list((tmp_path / "trajectories/task-a").glob("*live*"))  # nor a .tmp file


def test_the_live_file_is_gone_after_a_failed_job(tmp_path, monkeypatch):
    monkeypatch.delenv("FROGNANO_LIVE_TEXT", raising=False)
    seen = {}
    _fake_job(monkeypatch, seen)
    monkeypatch.setattr(
        runner, "_create_agent",
        lambda config, leaf_config: (_ for _ in ()).throw(RuntimeError("no agent")),
    )
    task_dir = tmp_path / "trajectories/task-a"
    task_dir.mkdir(parents=True)
    (task_dir / "trajectory_seed-0.live.json").write_text("{}")  # left by an earlier crash

    result = runner._run_job(replace(_eval_config(tmp_path), max_attempts=1), TASK, 0, "key", threading.Event())

    assert result["status"] == "failed"
    assert not list(task_dir.glob("*live*"))


def test_live_text_can_be_switched_off_by_env(tmp_path, monkeypatch):
    monkeypatch.setenv("FROGNANO_LIVE_TEXT", "0")
    seen = {}
    _fake_job(monkeypatch, seen)

    runner._run_job(_eval_config(tmp_path), TASK, 0, "key", threading.Event())

    assert seen["client"].live is None
    assert not list(tmp_path.rglob("*live*"))
