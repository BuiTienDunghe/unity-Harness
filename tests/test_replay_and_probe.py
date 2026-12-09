"""G4 probe and G5 replay (scripts/probe_loop_controls.py, scripts/replay_states.py
run/summarize), with fake servers and clients: nothing here reaches a model."""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parents[1]


def _script(name: str):
    spec = importlib.util.spec_from_file_location(name, REPO / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    # Registered first: dataclasses look their module up while being created.
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


# --- probe ---------------------------------------------------------------------------


def _fake_server(*, penalty_works=True, effort_works=True, field="reasoning"):
    """A fake Ollama: answers /v1/chat/completions and /api/chat."""
    sent = []

    def post(path, body):
        sent.append((path, body))
        if path == "/api/chat":
            size = len(body["messages"][0]["content"]) // 4
            return {
                "prompt_eval_count": size,
                "prompt_eval_duration": int(size / 3500 * 1e9),
                "eval_count": 200,
                "eval_duration": int(200 / (80 - size / 2000) * 1e9),
            }
        messages = body["messages"]
        prompt = 100 + sum(len(str(m.get("content") or "")) for m in messages) // 4
        if effort_works and body.get("reasoning_effort") == "low":
            prompt += 20
        for message in messages:
            if message.get("role") == "assistant" and message.get(field):
                prompt += len(message[field]) // 4
        content = "apple " * 40
        if penalty_works and body.get("presence_penalty"):
            content = "apple pear plum fig kiwi lime"
        calls = (
            [{"id": "c", "function": {"name": "lookup", "arguments": "{}"}}]
            if body.get("tool_choice") == "required"
            else None
        )
        return {
            "choices": [
                {
                    "message": {
                        "content": content,
                        "reasoning": "r" * 50,
                        "tool_calls": calls,
                    }
                }
            ],
            "usage": {"prompt_tokens": prompt, "completion_tokens": 10},
        }

    return post, sent


def test_probe_reports_a_verdict_for_every_lever(tmp_path):
    probe = _script("probe_loop_controls")
    post, sent = _fake_server()
    out = tmp_path / "probe.json"
    report = probe.main(
        [
            "--model",
            "m",
            "--gpu-pause-c",
            "",
            "--contexts",
            "1000,54000",
            "--out",
            str(out),
        ],
        post=post,
    )
    assert report["presence_penalty"]["verdict"] == "honoured"
    assert report["reasoning_effort"]["verdict"] == "passed to the template"
    assert report["past_reasoning"]["shown"]["thinking_on"] == {
        "reasoning": True,
        "reasoning_content": False,
        "both": True,
    }
    assert report["tool_choice"]["verdict"] == "honoured"
    speeds = [row["decode_tok_per_s"] for row in report["speed"]["rows"]]
    assert speeds[0] > speeds[1]  # the fake slows down with context
    assert json.loads(out.read_text(encoding="utf-8"))["model"] == "m"
    # Thinking is off wherever it is not the point of the check: only the
    # effort check and the thinking-on half of the past-reasoning check think.
    v1 = [body for path, body in sent if path == "/v1/chat/completions"]
    thinking = [body for body in v1 if body.get("reasoning_effort") != "none"]
    assert len(thinking) == 2 + 4
    assert all(body["think"] is False for path, body in sent if path == "/api/chat")


def test_probe_says_ignored_and_refused_when_the_server_does():
    probe = _script("probe_loop_controls")
    post, _ = _fake_server(
        penalty_works=False, effort_works=False, field="reasoning_content"
    )

    def refusing(path, body):
        if body.get("tool_choice") == "required":
            raise RuntimeError("HTTP 400: tool_choice required is not supported")
        return post(path, body)

    report = probe.main(
        [
            "--model",
            "m",
            "--gpu-pause-c",
            "",
            "--checks",
            "presence_penalty,reasoning_effort,past_reasoning,tool_choice",
        ],
        post=refusing,
    )
    assert report["presence_penalty"]["verdict"] == "ignored"
    assert report["reasoning_effort"]["verdict"] == "not visible in the prompt"
    shown = report["past_reasoning"]["shown"]["thinking_off"]
    assert shown["reasoning"] is False and shown["reasoning_content"] is True
    assert report["tool_choice"]["verdict"] == "refused"
    with pytest.raises(SystemExit):
        probe.main(["--model", "m", "--checks", "vibes"], post=post)


# --- replay run and summarize --------------------------------------------------------


def _call(call_id, name, arguments):
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(arguments)},
    }


def _history(turns):
    messages = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "task"},
    ]
    for index in range(turns):
        if index % 3 == 2:
            call = _call(f"c{index}", "run_tests", {"mode": "PlayMode"})
            result = "PlayMode tests: 1/2 passed, 1 failed."
        else:
            call = _call(f"c{index}", "Read", {"file_path": f"/app/Assets/F{index}.cs"})
            result = "\n".join(f"line {n} of a long source file" for n in range(60))
        messages.append(
            {
                "role": "assistant",
                "content": "",
                "reasoning_content": f"thought {index} " * 30,
                "tool_calls": [call],
            }
        )
        messages.append(
            {"role": "tool", "tool_call_id": f"c{index}", "content": result}
        )
    return messages


def _replay_fixture(tmp_path):
    run = tmp_path / "m" / "run"
    (run / "trajectories" / "t1").mkdir(parents=True)
    messages = _history(22)
    trajectory = run / "trajectories" / "t1" / "trajectory_seed-0.json"
    trajectory.write_text(
        json.dumps(
            {
                "messages": messages,
                "tools": [
                    {"type": "function", "function": {"name": "Read"}},
                    {"type": "function", "function": {"name": "Edit"}},
                    {"type": "function", "function": {"name": "run_tests"}},
                ],
            }
        ),
        encoding="utf-8",
    )
    (run / "config.json").write_text(
        json.dumps(
            {
                "max_context_tokens": 122880,
                "model": {
                    "name": "m-tag",
                    "base_url": "http://localhost:11434/v1",
                    "temperature": 0.6,
                    "max_tokens_per_turn": 8192,
                    "timeout_sec": 1800,
                    "max_retries": 2,
                    "parallel_tool_calls": True,
                    "extra_body": {"max_tokens": 8192, "top_k": 20},
                },
            }
        ),
        encoding="utf-8",
    )
    expected = tmp_path / "expected.json"
    expected.write_text(
        json.dumps({"fault_locations": [{"file": "Assets/Scripts/Jump.cs"}]}),
        encoding="utf-8",
    )
    states = [
        {
            "id": f"m-tag/t1/s0/t{turn}",
            "model": "m-tag",
            "run_dir": str(run),
            "task": "t1",
            "seed": 0,
            "trajectory": str(trajectory),
            "turn": turn,
            "message_index": 2 + 2 * turn,
            "category": category,
            "expected": str(expected),
        }
        for turn, category in ((21, "pre_cut"), (13, "late"), (4, "late"))
    ]
    baseline = tmp_path / "baseline.json"
    baseline.write_text(
        json.dumps(
            {
                "cap_options_by_phase": {
                    "after_nav": {"caps": {"p95": {"cap_chars": 3000}}},
                    "after_test_fail": {"caps": {"p95": {"cap_chars": 9000}}},
                }
            }
        ),
        encoding="utf-8",
    )
    return states, baseline


class _FakeClient:
    """Acts on the faulty file when the history it gets is short."""

    def __init__(self, seed):
        self.seed = seed
        self.requests = []
        self.commits = []
        self.calls = []

    def complete(self, messages, *, tools, plan=None):
        self.calls.append((messages, plan))
        chars = sum(len(str(m.get("content") or "")) for m in messages)
        reasoning = 4000 if plan is None else 1500
        self.requests.append(
            {
                "sec": 2.0,
                "reasoning_chars": reasoning,
                "prompt_tokens": chars // 4,
                "completion_tokens": reasoning // 4,
            }
        )
        if plan is not None and plan.budget_chars:
            self.commits.append({"phase": plan.phase})
        target = "Assets/Scripts/Jump.cs" if chars < 12000 else "Assets/Other.cs"
        call = SimpleNamespace(
            id="x",
            function=SimpleNamespace(
                name="Read", arguments=json.dumps({"file_path": target})
            ),
        )
        message = SimpleNamespace(content="", tool_calls=[call])
        return SimpleNamespace(
            choices=[SimpleNamespace(message=message, finish_reason="tool_calls")]
        )


def _args(tmp_path, out, **extra):
    values = dict(
        out=out,
        samples=2,
        seed=1000,
        baseline=[],
        base_url="",
        max_tokens_per_turn=0,
        gpu_pause_c=None,
        gpu_resume_c=None,
    )
    values.update(extra)
    return argparse.Namespace(**values)


def test_replay_run_writes_one_row_per_state_arm_and_sample_and_resumes(tmp_path):
    replay = _script("replay_states")
    states, baseline = _replay_fixture(tmp_path)
    out = tmp_path / "results.jsonl"
    clients = []

    def factory(state, seed, args):
        clients.append(_FakeClient(seed))
        return clients[-1]

    arms = ["baseline", "mask_w5_k10_strip", "cap_p95"]
    args = _args(tmp_path, out, baseline=[f"m-tag={baseline}"])
    assert replay.run_states(states, arms, args, client_factory=factory) == 18
    rows = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 18 and not any("error" in row for row in rows)
    assert {row["seed"] for row in rows} == {1000, 1001}
    capped = [row for row in rows if row["arm"] == "cap_p95"]
    assert {row["phase"] for row in capped} == {"after_test_fail", "after_nav"}
    assert all(row["budget_chars"] in (3000, 9000) for row in capped)
    assert all(row["committed"] for row in capped)
    masked = next(
        row
        for row in rows
        if row["arm"] == "mask_w5_k10_strip" and row["category"] == "pre_cut"
    )
    assert masked["touches_fault"] is True  # the view is short enough
    base = next(
        row for row in rows if row["arm"] == "baseline" and row["category"] == "pre_cut"
    )
    assert base["touches_fault"] is False and base["reasoning_chars"] == 4000
    # The masked arm sent the elided, stripped view; the baseline the history.
    history, _ = replay.state_history(states[0])
    masked_view = replay.view_of(replay.ARMS["mask_w5_k10_strip"], history)
    sent = [c.calls[0][0] for c in clients]
    assert masked_view in sent and history in sent
    assert any("elided" in str(m.get("content")) for m in masked_view)
    assert not any(m.get("reasoning_content") for m in masked_view)
    # Rerun: nothing left to do.
    assert replay.run_states(states, arms, args, client_factory=factory) == 0

    # A failing request is kept as a row and the run goes on.
    def broken(state, seed, args):
        raise RuntimeError("connection refused")

    more = _args(tmp_path, tmp_path / "broken.jsonl")
    assert replay.run_states(states[:1], ["baseline"], more, client_factory=broken) == 2
    assert "connection refused" in (tmp_path / "broken.jsonl").read_text(
        encoding="utf-8"
    )


def test_capped_arms_need_each_models_baseline(tmp_path):
    replay = _script("replay_states")
    states, _ = _replay_fixture(tmp_path)
    with pytest.raises(SystemExit):
        replay.run_states(states, ["cap_p95"], _args(tmp_path, tmp_path / "r.jsonl"))
    with pytest.raises(SystemExit):
        replay.run_states(
            states, ["no_such_arm"], _args(tmp_path, tmp_path / "r.jsonl")
        )


def test_make_client_copies_the_presets_settings(tmp_path):
    replay = _script("replay_states")
    states, _ = _replay_fixture(tmp_path)
    args = _args(
        tmp_path,
        tmp_path / "r.jsonl",
        max_tokens_per_turn=4096,
        gpu_pause_c=72,
        gpu_resume_c=62,
    )
    client = replay.make_client(states[0], 1001, args)
    assert client.config.model == "m-tag" and client.config.max_tokens_per_turn == 4096
    assert client.config.extra_body == {"max_tokens": 4096, "top_k": 20, "seed": 1001}
    assert client.gpu_temp_pause_c == 72 and client._gate is not None


def test_summarize_pairs_arms_with_the_baseline_and_applies_the_rule():
    replay = _script("replay_states")
    rows = []
    for task in ("a", "b", "c"):
        for state in range(2):
            for sample in range(2):
                key = {
                    "model": "m",
                    "task": task,
                    "category": "late",
                    "sample": sample,
                    "id": f"{task}{state}",
                }
                rows.append(
                    {
                        **key,
                        "arm": "baseline",
                        "reasoning_chars": 1000,
                        "sec": 10,
                        "cut": False,
                        "acted": True,
                        "touches_fault": True,
                        "rereads_elided": False,
                    }
                )
                rows.append(
                    {
                        **key,
                        "arm": "good",
                        "reasoning_chars": 500,
                        "sec": 6,
                        "cut": False,
                        "acted": True,
                        "touches_fault": True,
                        "rereads_elided": False,
                    }
                )
                rows.append(
                    {
                        **key,
                        "arm": "careless",
                        "reasoning_chars": 300,
                        "sec": 4,
                        "cut": False,
                        "acted": True,
                        "touches_fault": state == 0,
                        "rereads_elided": True,
                    }
                )
    rows.append(
        {
            "model": "m",
            "task": "a",
            "category": "late",
            "sample": 0,
            "id": "z",
            "arm": "good",
            "error": "boom",
        }
    )
    result = replay.summarize(rows)
    arms = {entry["arm"]: entry for entry in result["arms"]}
    assert result["errors"] == 1
    assert arms["good"]["reasoning_reduction"] == 0.5 and arms["good"]["passes_rule"]
    assert arms["careless"]["passes_rule"] is False  # touches the fault half as often
    assert arms["careless"]["touches_fault"]["diff_ci95"][0] < -0.05
    assert arms["good"]["by_category"]["late"]["reasoning_chars"] == [1000.0, 500.0]


def test_dry_run_shows_plans_and_estimates_gpu_time(tmp_path):
    replay = _script("replay_states")
    states, baseline = _replay_fixture(tmp_path)
    caps = replay.load_baselines([f"m-tag={baseline}"])
    result = replay.dry_run(
        states, ["baseline", "cap_p95", "no_think_easy"], "chars", caps=caps
    )
    rows = {(r["id"], r["arm"]): r for r in result["rows"]}
    capped = rows[(states[1]["id"], "cap_p95")]
    assert (capped["phase"], capped["budget_chars"]) == ("after_nav", 3000)
    assert rows[(states[1]["id"], "baseline")]["phase"] is None
    assert result["est_gpu_sec_per_sample"] > 0
    assert all("est_gpu_sec_per_sample" in item for item in result["summary"])
    # A long logged turn costs less when its thinking is capped.
    plan = replay.ARMS["cap_p95"].policy(caps["m-tag"]).plan(_history(4))
    assert replay.estimate_sec(1000, 30000, plan, 8192) < replay.estimate_sec(
        1000, 30000, None, 8192
    )
    # Without baselines, capped arms are sized without a plan.
    plain = replay.dry_run(states[:1], ["cap_p95"], "chars")
    assert plain["rows"][0]["phase"] is None


def test_probe_speed_falls_back_to_streamed_v1_behind_a_proxy():
    probe = _script("probe_loop_controls")

    def proxy(path, body):
        if path == "/api/chat":
            raise RuntimeError("HTTP 403: path not allowed")
        raise AssertionError("only the speed check runs here")

    def stream(path, body):
        size = len(body["messages"][0]["content"]) // 4
        first = size / 4000
        yield first, {"choices": [{"delta": {"content": "1,"}}]}
        yield first + 2.0, {"choices": [{"delta": {"content": " 2"}}]}
        yield first + 2.0, {"usage": {"prompt_tokens": size, "completion_tokens": 201}}

    report = probe.main(
        [
            "--model",
            "m",
            "--gpu-pause-c",
            "",
            "--checks",
            "speed",
            "--contexts",
            "4000",
        ],
        post=proxy,
        stream=stream,
    )
    row = report["speed"]["rows"][0]
    assert report["speed"]["api"] == "v1_stream"
    assert row["decode_tok_per_s"] == 100.0 and row["prompt_tok_per_s"] == 4000.0
