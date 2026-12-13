"""Rescue-only loop control (2026-12-11, after the Qwen loop pilot): commit only
the turns that would end the episode, and ask a commit again when it repeats a
call made since the project last changed. Nothing here reaches a model."""

from __future__ import annotations

import importlib.util
import json
import sys
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace

import pytest

from frognano.config import LoopConfig
from frognano.harness.leaf.agent import LeafConfig
from frognano.harness.leaf.ollama_client import (
    LoopDetector,
    OllamaChatClient,
    TurnPlan,
    canonical_call,
    repeat_note,
)
from frognano.harness.leaf_unity.loop_control import LoopController
from frognano.harness.leaf_unity.thinking_policy import ThinkingPolicy
from frognano.harness.leaf_unity.turn_state import (
    calls_since_last_change,
    parse_history,
)

REPO = Path(__file__).resolve().parents[1]


def _script(name: str):
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, REPO / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # dataclasses look their module up while created
    spec.loader.exec_module(module)
    return module


def _call(call_id, name, arguments):
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(arguments)},
    }


def _history(*turns):
    """System, task, then one assistant turn per (name, arguments, result)."""
    messages = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "task"},
    ]
    for index, (name, arguments, result) in enumerate(turns):
        call_id = f"c{index}"
        messages.append(
            {
                "role": "assistant",
                "content": "",
                "reasoning_content": "thinking",
                "tool_calls": [_call(call_id, name, arguments)],
            }
        )
        messages.append({"role": "tool", "tool_call_id": call_id, "content": result})
    return messages


READ_JUMP = ("Read", {"file_path": "/app/Assets/Jump.cs"}, "line 1\nline 2")
TESTS = ("run_tests", {"mode": "PlayMode"}, "PlayMode tests: 1/2 passed, 1 failed.")
EDIT_JUMP = ("Edit", {"file_path": "/app/Assets/Jump.cs", "old_string": "a"}, "ok")


# --- what counts as a repeat --------------------------------------------------------


def test_a_call_is_the_same_whatever_its_key_order_or_spacing():
    a = canonical_call("Read", '{"file_path": "/a.cs", "limit": 5}')
    b = canonical_call("Read", '{ "limit":5,"file_path":"/a.cs" }')
    assert a == b
    assert canonical_call("Read", {"file_path": "/a.cs"}) == canonical_call(
        "Read", '{"file_path":"/a.cs"}'
    )
    assert canonical_call("Bash", "not json") == ("Bash", "not json")
    assert a != canonical_call("Read", '{"file_path": "/b.cs", "limit": 5}')


def test_calls_since_last_change_start_again_after_a_change():
    reads_then_edit = parse_history(_history(READ_JUMP, TESTS, EDIT_JUMP))
    assert calls_since_last_change(reads_then_edit) == frozenset()

    after = parse_history(_history(READ_JUMP, EDIT_JUMP, TESTS, READ_JUMP))
    made = calls_since_last_change(after)
    assert made == {
        canonical_call("run_tests", TESTS[1]),
        canonical_call("Read", READ_JUMP[1]),
    }
    # A Bash command that writes a file is a change; one that reads is not.
    write = ("Bash", {"command": "sed -i 's/a/b/' Assets/Jump.cs"}, "")
    read = ("Bash", {"command": "grep -n jump Assets/Jump.cs"}, "12: jump")
    assert calls_since_last_change(parse_history(_history(READ_JUMP, write))) == set()
    assert canonical_call("Bash", read[1]) in calls_since_last_change(
        parse_history(_history(write, read))
    )


# --- the policy --------------------------------------------------------------------


def test_the_policy_gives_the_calls_to_avoid_only_when_asked():
    history = _history(READ_JUMP, TESTS)
    plain = ThinkingPolicy(commit_on_cut=True).plan(history)
    assert plain.avoid_calls is None
    plan = ThinkingPolicy(commit_on_cut=True, avoid_repeats=True).plan(history)
    assert plan.avoid_calls == calls_since_last_change(parse_history(history))
    # No budget and no detector: asked as P5 until a real cut.
    assert plan.think and plan.budget_chars is None and plan.loop_detector is None
    assert plan.commit_on_cut
    with pytest.raises(ValueError):
        ThinkingPolicy(avoid_repeats=True)


def test_loop_config_reads_commit_avoid_repeats():
    config = LoopConfig.from_dict(
        {
            "thinking_policy": "phase",
            "commit_on_cut": True,
            "commit_avoid_repeats": "true",
        }
    )
    assert config.commit_avoid_repeats is True
    controller = LoopController.from_config(config)
    assert controller.policy.avoid_repeats is True
    assert controller.policy.loop_detector is None
    with pytest.raises(ValueError):
        LoopConfig.from_dict({"thinking_policy": "phase", "commit_avoid_repeats": True})
    assert LoopConfig().commit_avoid_repeats is False


# --- the client --------------------------------------------------------------------


def _answer(*, finish="stop", reasoning="", content="", calls=(), completion=50):
    tool_calls = [
        SimpleNamespace(
            id=f"r{index}",
            function=SimpleNamespace(name=name, arguments=json.dumps(arguments)),
        )
        for index, (name, arguments) in enumerate(calls)
    ] or None
    message = SimpleNamespace(content=content, reasoning=reasoning, tool_calls=tool_calls)
    return SimpleNamespace(
        choices=[SimpleNamespace(message=message, finish_reason=finish)],
        usage=SimpleNamespace(
            prompt_tokens=900, completion_tokens=completion, total_tokens=950
        ),
    )


def _cut():
    return _answer(finish="length", reasoning="Let me check Jump.cs.\n" * 40, completion=8192)


def _client(monkeypatch, answers):
    sent = []
    answers = iter(answers)

    def fake(self, messages, *, tools):
        sent.append(
            {"extra_body": dict(self.config.extra_body or {}), "messages": messages}
        )
        return next(answers)

    monkeypatch.setattr("frognano.harness.leaf.agent.OpenAIChatClient.complete", fake)
    config = LeafConfig(
        model="m",
        base_url="http://h/v1",
        api_key="k",
        max_tokens_per_turn=8192,
        max_context_tokens=65536,
    )
    return OllamaChatClient(config), sent


def _rescue_plan(history):
    return ThinkingPolicy(commit_on_cut=True, avoid_repeats=True).plan(history)


def test_a_cut_turn_is_asked_as_p5_then_committed(monkeypatch):
    history = _history(READ_JUMP, TESTS)
    acted = _answer(finish="tool_calls", calls=[EDIT_JUMP[:2]])
    client, sent = _client(monkeypatch, [_cut(), acted])
    assert client.complete(history, tools=[], plan=_rescue_plan(history)) is acted
    # The first request is the P5 request: not streamed, thinking as configured.
    assert "reasoning_effort" not in sent[0]["extra_body"]
    assert sent[1]["extra_body"]["reasoning_effort"] == "none"
    commit = client.commits[0]
    assert commit["reason"] == "max_tokens_per_turn"
    assert (commit["repeat"], commit["reasked"]) == (False, False)
    assert [r["purpose"] for r in client.requests] == ["turn", "commit"]


def test_a_commit_that_repeats_a_call_is_asked_once_more(monkeypatch):
    history = _history(READ_JUMP, TESTS)
    repeated = _answer(finish="tool_calls", calls=[READ_JUMP[:2]])
    different = _answer(finish="tool_calls", calls=[EDIT_JUMP[:2]])
    client, sent = _client(monkeypatch, [_cut(), repeated, different])
    out = client.complete(history, tools=[], plan=_rescue_plan(history))
    assert out is different
    note = sent[2]["messages"][-1]["content"]
    assert repeat_note(canonical_call("Read", READ_JUMP[1])) in note
    assert sent[2]["extra_body"]["reasoning_effort"] == "none"
    assert history[-1]["content"] == TESTS[2]  # the agent's history is untouched
    commit = client.commits[0]
    assert (commit["repeat"], commit["reasked"], commit["kept"]) == (True, True, "reask")
    assert (commit["reask_tool_calls"], commit["reask_repeat"]) == (1, False)
    assert [r["purpose"] for r in client.requests] == ["turn", "commit", "commit_reask"]


def test_a_reask_without_a_call_keeps_the_first_answer(monkeypatch):
    history = _history(READ_JUMP, TESTS)
    repeated = _answer(finish="tool_calls", calls=[TESTS[:2]])
    silent = _answer(finish="stop", content="I am done.")
    client, _ = _client(monkeypatch, [_cut(), repeated, silent])
    assert client.complete(history, tools=[], plan=_rescue_plan(history)) is repeated
    assert client.commits[0]["kept"] == "first"


def test_a_repeat_after_a_change_is_not_a_repeat(monkeypatch):
    history = _history(TESTS, EDIT_JUMP)  # the tests ran before the edit
    rerun = _answer(finish="tool_calls", calls=[TESTS[:2]])
    client, sent = _client(monkeypatch, [_cut(), rerun])
    assert client.complete(history, tools=[], plan=_rescue_plan(history)) is rerun
    assert len(sent) == 2 and client.commits[0]["repeat"] is False


def test_without_the_check_commits_are_as_before(monkeypatch):
    history = _history(READ_JUMP, TESTS)
    repeated = _answer(finish="tool_calls", calls=[READ_JUMP[:2]])
    client, sent = _client(monkeypatch, [_cut(), repeated])
    plan = TurnPlan(phase="after_test_fail", commit_on_cut=True)
    assert client.complete(history, tools=[], plan=plan) is repeated
    assert len(sent) == 2 and "repeat" not in client.commits[0]


def test_a_turn_that_ends_normally_is_one_request(monkeypatch):
    history = _history(READ_JUMP, TESTS)
    done = _answer(finish="tool_calls", reasoning="short", calls=[READ_JUMP[:2]])
    client, sent = _client(monkeypatch, [done])
    assert client.complete(history, tools=[], plan=_rescue_plan(history)) is done
    assert len(sent) == 1 and client.commits == []


# --- arms ---------------------------------------------------------------------------


def test_the_rescue_arms_and_the_earlier_arms_settings():
    run_matrix = _script("run_matrix")
    caps = {
        phase: {"caps": {"p95": {"cap_chars": chars}}}
        for phase, chars in (("after_nav", 3221), ("after_test_fail", 8726))
    }
    assert run_matrix.loop_settings_for_arm("cut_only", None) == {
        "thinking_policy": "phase",
        "phase_budget_chars": {},
        "default_budget_chars": None,
        "commit_on_cut": True,
        "detect_loops": False,
        "loop_detector": {},
        "commit_avoid_repeats": True,
    }
    rescue = run_matrix.loop_settings_for_arm("rescue", None)
    assert rescue["detect_loops"] is True
    assert rescue["loop_detector"] == asdict(LoopDetector())
    assert rescue["phase_budget_chars"] == {} and rescue["commit_avoid_repeats"]
    # The arms the loop pilot ran keep exactly their settings.
    assert run_matrix.loop_settings_for_arm("baseline", None) == {}
    assert run_matrix.loop_settings_for_arm("cap_p95", caps) == {
        "thinking_policy": "phase",
        "phase_budget_chars": {"after_nav": 3221, "after_test_fail": 8726},
        "default_budget_chars": None,
        "commit_on_cut": True,
        "detect_loops": True,
        "loop_detector": asdict(LoopDetector()),
    }


def test_replay_rows_say_whether_the_answer_repeats_a_call():
    replay = _script("replay_states")
    history = _history(READ_JUMP, TESTS)
    client = SimpleNamespace(requests=[], commits=[])
    repeated = _answer(finish="tool_calls", calls=[READ_JUMP[:2]])
    row = replay.answer_row(repeated, client, view=history, tools=[], files=[])
    assert row["repeats_call"] is True
    new = _answer(finish="tool_calls", calls=[EDIT_JUMP[:2]])
    assert replay.answer_row(new, client, view=history, tools=[], files=[])[
        "repeats_call"
    ] is False
    assert "repeats_call" in replay.METRICS
    assert replay.ARMS["cut_only"].policy(None).loop_detector is None
