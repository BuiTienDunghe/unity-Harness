"""Loop control G1-G2: thinking plans, the planned client path, the context
view, the controller and its wiring (frognano/harness/leaf_unity)."""

from __future__ import annotations

import copy
import inspect
import json
from types import SimpleNamespace

import pytest

from frognano.config import EvalConfig, LoopConfig
from frognano.harness.leaf.agent import LeafAgent, LeafConfig
from frognano.harness.leaf.ollama_client import (
    PLAN_NOTE_HEADER,
    LoopDetector,
    OllamaChatClient,
    TurnPlan,
    ensure_usage,
    plan_note,
    with_plan_note,
)
from frognano.harness.leaf_unity.code_asset_graph import CounterexampleInput
from frognano.harness.leaf_unity.context_view import ContextView
from frognano.harness.leaf_unity.environment import ExtendedChatClient
from frognano.harness.leaf_unity.extension import LeafExtension
from frognano.harness.leaf_unity.feedback import render_test_feedback
from frognano.harness.leaf_unity.loop_control import LoopController
from frognano.harness.leaf_unity.thinking_policy import ThinkingPolicy


def _call(call_id, name, arguments):
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(arguments)},
    }


def _assistant(*calls, reasoning=""):
    message = {"role": "assistant", "content": "", "reasoning_content": reasoning}
    if calls:
        message["tool_calls"] = list(calls)
    return message


def _tool(call_id, text):
    return {"role": "tool", "tool_call_id": call_id, "content": text}


def _episode(turns: int, test_text: str = "PlayMode tests: 1/2 passed, 1 failed."):
    """System, task, then `turns` turns: reads, with a test run every 4th turn
    and an edit every 6th."""
    messages = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "task"},
    ]
    for index in range(turns):
        call_id = f"c{index}"
        if index % 4 == 3:
            call, result = _call(call_id, "run_tests", {"mode": "PlayMode"}), test_text
        elif index % 6 == 5:
            call = _call(call_id, "Edit", {"file_path": f"/app/Assets/E{index}.cs"})
            result = "ok"
        else:
            call = _call(call_id, "Read", {"file_path": f"/app/Assets/F{index}.cs"})
            result = "\n".join(f"line {n} of file {index}" for n in range(30))
        messages.append(_assistant(call, reasoning=f"thinking {index} " * 20))
        messages.append(_tool(call_id, result))
    return messages


# --- thinking policy ---------------------------------------------------------------


def test_policy_plans_each_turn_from_the_phase_it_follows():
    policy = ThinkingPolicy(
        phase_budget_chars={"after_edit": 0, "after_test_fail": 20000},
        default_budget_chars=4000,
        commit_on_cut=True,
        loop_detector=LoopDetector(),
    )
    start = policy.plan(_episode(0))
    assert (start.phase, start.think, start.budget_chars) == ("start", True, 4000)
    after_nav = policy.plan(_episode(1))
    assert after_nav.phase == "after_nav" and after_nav.budget_chars == 4000
    after_fail = policy.plan(_episode(4))
    assert after_fail.phase == "after_test_fail" and after_fail.budget_chars == 20000
    after_edit = policy.plan(_episode(6))
    assert after_edit.phase == "after_edit"
    assert after_edit.think is False and after_edit.loop_detector is None
    assert after_fail.commit_on_cut and after_fail.loop_detector is not None


@pytest.mark.parametrize(
    "kwargs",
    [
        {"default_budget_chars": 4000},  # a budget without commit_on_cut
        {"loop_detector": LoopDetector()},  # a detector without commit_on_cut
        {"phase_budget_chars": {"after_lunch": 1}, "commit_on_cut": True},
        {"phase_budget_chars": {"after_nav": -1}, "commit_on_cut": True},
    ],
)
def test_policy_refuses_plans_that_would_end_episodes(kwargs):
    with pytest.raises(ValueError):
        ThinkingPolicy(**kwargs)
    ThinkingPolicy(phase_budget_chars={"after_edit": 0})  # thinking off needs no commit


# --- planned client path ---------------------------------------------------------


def _answer(*, finish="stop", reasoning="", content="", tool_calls=None, usage=True):
    message = SimpleNamespace(
        content=content, reasoning=reasoning, tool_calls=tool_calls
    )
    return SimpleNamespace(
        choices=[SimpleNamespace(message=message, finish_reason=finish)],
        usage=(
            SimpleNamespace(prompt_tokens=900, completion_tokens=50, total_tokens=950)
            if usage
            else None
        ),
    )


CALL = [SimpleNamespace(id="r", function=SimpleNamespace(name="Read", arguments="{}"))]


class _Stream:
    def __init__(self, pieces):
        self.pieces = pieces

    def __iter__(self):
        for piece in self.pieces:
            delta = SimpleNamespace(
                reasoning=piece, reasoning_content=None, content=None, tool_calls=None
            )
            yield SimpleNamespace(
                choices=[SimpleNamespace(delta=delta, finish_reason=None)], usage=None
            )

    def close(self):
        pass


def _planned_client(monkeypatch, answers, streams=()):
    sent = []
    answers, streams = iter(answers), iter(streams)

    def fake(self, messages, *, tools):
        sent.append(
            {"extra_body": dict(self.config.extra_body or {}), "messages": messages}
        )
        return next(answers)

    def stream(self, messages, *, tools):
        sent.append(
            {
                "extra_body": dict(self.config.extra_body or {}),
                "messages": messages,
                "stream": True,
            }
        )
        return next(streams)

    monkeypatch.setattr("frognano.harness.leaf.agent.OpenAIChatClient.complete", fake)
    monkeypatch.setattr(OllamaChatClient, "_create_stream", stream)
    config = LeafConfig(
        model="m",
        base_url="http://h/v1",
        api_key="k",
        max_tokens_per_turn=8192,
        max_context_tokens=65536,
    )
    return (
        OllamaChatClient(config, retry_thinking_cutoff=True, max_thinking_cutoffs=1),
        sent,
    )


def test_a_turn_planned_without_thinking_is_one_request_with_usage(monkeypatch):
    answer = _answer(finish="tool_calls", tool_calls=CALL, usage=False)
    client, sent = _planned_client(monkeypatch, [answer])
    history = _episode(2)
    out = client.complete(
        history, tools=[], plan=TurnPlan(phase="after_edit", think=False)
    )
    assert out is answer and len(sent) == 1
    assert sent[0]["extra_body"]["reasoning_effort"] == "none"
    assert out.usage.estimated is True and out.usage.total_tokens > 0
    assert client.requests[0]["thinking"] is False


def test_a_budget_stop_always_asks_again_to_act_with_the_notes(monkeypatch):
    acted = _answer(finish="tool_calls", tool_calls=CALL)
    pieces = ["Let me check Jump.cs next.\n" * 4] * 30
    client, sent = _planned_client(monkeypatch, [acted], [_Stream(pieces)])
    history = _episode(3)
    before = copy.deepcopy(history)
    plan = TurnPlan(phase="after_nav", budget_chars=1500, commit_on_cut=True)
    assert client.complete(history, tools=[], plan=plan) is acted
    assert history == before  # the agent's messages are untouched
    assert [s.get("stream", False) for s in sent] == [True, False]
    asked = sent[1]["messages"]
    assert len(asked) == len(history) and asked[-1]["role"] == "tool"
    assert PLAN_NOTE_HEADER in asked[-1]["content"]
    assert asked[-1]["content"].count("Let me check Jump.cs next.") == 1
    assert sent[1]["extra_body"]["reasoning_effort"] == "none"
    commit = client.commits[0]
    assert (commit["phase"], commit["reason"], commit["commit_tool_calls"]) == (
        "after_nav",
        "thinking_budget",
        1,
    )
    # The stopped thinking is kept in the record: it never enters the history.
    assert len(commit["reasoning"]) == commit["reasoning_chars"] >= 1500
    assert "Let me check Jump.cs next." in commit["reasoning"]
    # Commits are not rescues: thinking_cutoffs and its cap are left alone.
    assert client.thinking_cutoffs == []
    assert [r["purpose"] for r in client.requests] == ["turn", "commit"]


def test_a_loop_stop_and_a_natural_cut_are_committed_too(monkeypatch):
    loop = ["Actually, I think I need to check the scene again.\n"] * 400
    acted = _answer(finish="tool_calls", tool_calls=CALL)
    client, sent = _planned_client(monkeypatch, [acted], [_Stream(loop)])
    plan = TurnPlan(phase="after_nav", loop_detector=LoopDetector(), commit_on_cut=True)
    assert client.complete(_episode(1), tools=[], plan=plan) is acted
    assert client.commits[0]["reason"] == "duplicate_paragraph"

    cut = _answer(finish="length", reasoning="x" * 100, usage=True)
    cut.usage.completion_tokens = 8192
    silent = _answer(finish="stop", content="")  # the commit gave no action
    client, sent = _planned_client(monkeypatch, [cut, silent])
    plan = TurnPlan(phase="after_test_fail", commit_on_cut=True)
    assert client.complete(_episode(4), tools=[], plan=plan) is silent
    assert client.commits[0]["reason"] == "max_tokens_per_turn"
    assert client.commits[0]["commit_tool_calls"] == 0  # logged, ends the episode


def test_a_normal_planned_turn_is_one_request(monkeypatch):
    done = _answer(finish="tool_calls", reasoning="short", tool_calls=CALL)
    client, sent = _planned_client(monkeypatch, [done])
    plan = TurnPlan(phase="after_nav", commit_on_cut=True)
    assert client.complete(_episode(1), tools=[], plan=plan) is done
    assert len(sent) == 1 and client.commits == []


def test_plan_note_keeps_each_line_once_and_the_end():
    reasoning = "A first idea.\n" + "Let me check X.\n" * 50 + "Then open Y.\n"
    note = plan_note(reasoning)
    assert note == "A first idea.\nLet me check X.\nThen open Y."
    assert len(plan_note("z\n".join(str(i) for i in range(2000)), limit=100)) <= 100
    first = [{"role": "user", "content": "task"}]
    assert with_plan_note(first, "plan")[-1]["content"].startswith("task")
    assert first == [{"role": "user", "content": "task"}]
    assert with_plan_note([], "plan") == []


def test_ensure_usage_leaves_cuts_and_reported_usage_alone():
    reported = _answer(finish="tool_calls", tool_calls=CALL)
    assert ensure_usage(reported, [{"content": "x"}]).usage.total_tokens == 950
    cut = _answer(finish="length", usage=False)
    assert ensure_usage(cut, [{"content": "x"}]).usage is None
    agent = LeafAgent(LeafConfig(model="m", base_url="u", api_key="k"))
    assert agent._length_exit_reason(cut) == "max_tokens_per_turn"


# --- context view ----------------------------------------------------------------


def test_view_elides_old_results_in_blocks_and_never_the_last_turns():
    view = ContextView(obs_window=5, compact_every=10)
    assert [view.boundary(n) for n in (0, 9, 10, 19, 20, 25)] == [0, 0, 5, 5, 15, 15]
    history = _episode(23)
    before = copy.deepcopy(history)
    sent, stats = view.build_with_stats(history)
    assert history == before and len(sent) == len(history)
    assert stats.boundary == 15 and stats.sent_chars < stats.history_chars
    # Turn k's result is message 3 + 2k.
    for turn in range(23):
        result = sent[3 + 2 * turn]["content"]
        if turn >= 15:
            assert result == history[3 + 2 * turn]["content"]
    # Before the boundary: reads elided, edits kept, the latest test run kept.
    assert sent[3]["content"].startswith("[Read result of /app/Assets/F0.cs elided")
    assert sent[3 + 2 * 5]["content"] == "ok"  # turn 5 edited
    assert sent[3 + 2 * 11]["content"] == history[3 + 2 * 11]["content"]  # latest test
    assert sent[3 + 2 * 7]["content"].startswith(
        "[run_tests result from an earlier turn, elided: fail."
    )
    # Calls are kept, so the model knows what it already looked at.
    assert sent[4]["tool_calls"] == history[4]["tool_calls"]


def test_view_is_a_prefix_of_the_next_until_the_boundary_moves():
    for policy in ("as_served", "strip"):
        view = ContextView(obs_window=5, compact_every=10, past_reasoning=policy)
        history = _episode(30)
        previous = None
        for turns in range(1, 31):
            sent = view.build(history[: 2 + 2 * turns])
            if previous is not None and view.boundary(turns) == view.boundary(
                turns - 1
            ):
                assert sent[: len(previous)] == previous, (policy, turns)
            previous = sent


def test_old_test_results_get_the_same_stub_in_every_condition():
    failing = [
        CounterexampleInput(test_name="T", violated="v", expected="1", actual="2")
    ]
    stubs = set()
    for condition in ("F0", "F1", "F2", "F3", "F4"):
        text, _ = render_test_feedback(
            condition=condition,
            mode="PlayMode",
            total=3,
            passed=2,
            failed=1,
            counterexamples=failing,
        )
        history = _episode(23, test_text=text)
        sent = ContextView().build(history)
        stubs.add(sent[3 + 2 * 3]["content"])  # turn 3's test run, before the latest
    assert len(stubs) == 1


def test_past_reasoning_policies():
    history = _episode(4)
    stripped = ContextView(mask_observations=False, past_reasoning="strip").build(
        history
    )
    assert not any(
        "reasoning_content" in m for m in stripped if m["role"] == "assistant"
    )
    kept = ContextView(
        mask_observations=False, past_reasoning="keep_last", keep_reasoning_turns=1
    ).build(history)
    carrying = [m for m in kept if m.get("reasoning_content")]
    assert carrying == [history[-2]]
    served = ContextView(mask_observations=False).build(history)
    assert served == history and served[2] is history[2]
    with pytest.raises(ValueError):
        ContextView(past_reasoning="native")


# --- controller, config and wiring -------------------------------------------------


def test_loop_config_defaults_env_strings_and_refusals():
    assert LoopController.from_config(LoopConfig()) is None
    config = LoopConfig.from_dict(
        {
            "thinking_policy": "phase",
            "phase_budget_chars": {"after_edit": "0", "after_nav": "4000", "start": ""},
            "default_budget_chars": "",
            "commit_on_cut": "true",
            "detect_loops": "1",
            "loop_detector": {"min_chars": "3000", "duplicate_lines": ""},
            "context_view": "mask",
            "past_reasoning": "strip",
        }
    )
    assert config.phase_budget_chars == {"after_edit": 0, "after_nav": 4000}
    assert config.default_budget_chars is None and config.loop_detector == {
        "min_chars": 3000
    }
    controller = LoopController.from_config(config)
    assert controller.policy.loop_detector.min_chars == 3000
    assert controller.view.past_reasoning == "strip"
    for bad in (
        {"thinking_policy": "phase", "default_budget_chars": 4000},
        {"phase_budget_chars": {"lunch": 1}},
        {"loop_detector": {"speed": 1}},
        {"context_view": "fold"},
        {"obs_window": -2},
    ):
        with pytest.raises(ValueError):
            LoopConfig.from_dict(bad)
    off = EvalConfig.from_dict(
        {"dataset": "d", "model": {"name": "m", "base_url": "u"}}
    )
    assert off.loop == LoopConfig()


def test_controller_reads_the_phase_from_the_history_not_the_view():
    controller = LoopController(
        policy=ThinkingPolicy(phase_budget_chars={"after_test_fail": 0}),
        view=ContextView(obs_window=1, compact_every=1),
    )
    history = _episode(4)  # the last turn ran the tests, which failed
    sent, plan = controller.prepare(history)
    assert plan.phase == "after_test_fail" and plan.think is False
    assert (
        controller.log[0]["elided"] > 0
        and controller.log[0]["phase"] == "after_test_fail"
    )


class _PlainClient:
    def __init__(self):
        self.calls = []

    def complete(self, messages, *, tools):
        self.calls.append(messages)
        return _answer(finish="tool_calls", tool_calls=CALL, usage=False)


class _PlanClient(_PlainClient):
    def complete(self, messages, *, tools, plan=None):
        self.calls.append((messages, plan))
        return _answer(finish="tool_calls", tool_calls=CALL)


def test_extended_client_sends_the_view_and_plan_and_nothing_when_off():
    plain = _PlainClient()
    history = _episode(2)
    response = ExtendedChatClient(plain).complete(history, tools=[])
    assert plain.calls[0] is history and response.usage is None  # off: as P5

    with pytest.raises(ValueError):
        ExtendedChatClient(_PlainClient(), loop=LoopController(policy=ThinkingPolicy()))

    viewed = _PlainClient()
    wrapped = ExtendedChatClient(
        viewed, loop=LoopController(view=ContextView(past_reasoning="strip"))
    )
    out = wrapped.complete(history, tools=[])
    assert "reasoning_content" not in viewed.calls[0][2]
    assert out.usage.estimated is True  # Leaf counts what was sent

    planned = _PlanClient()
    loop = LoopController(policy=ThinkingPolicy(phase_budget_chars={"after_nav": 0}))
    ExtendedChatClient(planned, loop=loop).complete(history, tools=[])
    assert planned.calls[0][1].think is False
    assert "plan" in inspect.signature(OllamaChatClient.complete).parameters


def test_annotate_records_loop_control():
    config = EvalConfig.from_dict(
        {
            "dataset": "d",
            "model": {"name": "m", "base_url": "u"},
            "turns_left": True,
            "loop": {"past_reasoning": "strip"},
        }
    )
    extension = LeafExtension.open(config, {}, "run")
    agent = SimpleNamespace(client=_PlainClient())
    extension.attach(agent)
    agent.client.complete(_episode(1), tools=[])
    trajectory = {"seed": 0, "instance_id": "t"}
    extension.annotate(trajectory)
    record = trajectory["leaf_extension"]["loop_control"]
    assert record["turns"][0]["turn"] == 1 and record["commits"] == []


def test_token_costs_count_thinking_that_was_stopped(monkeypatch):
    from frognano.harness.leaf_unity.analysis import extract_token_costs

    acted = _answer(finish="tool_calls", tool_calls=CALL)
    client, _ = _planned_client(
        monkeypatch, [acted], [_Stream(["Let me check Jump.cs.\n" * 10] * 20)]
    )
    plan = TurnPlan(phase="after_nav", budget_chars=1500, commit_on_cut=True)
    client.complete(_episode(1), tools=[], plan=plan)
    trajectory = {
        "steps": [{"assistant": {"reasoning_content": "", "tool_calls": []}}],
        "messages": _episode(1),
        "leaf_extension": {"model_requests": client.requests},
    }
    costs = extract_token_costs(trajectory)
    # The stopped stream's thinking is counted although no message holds it.
    assert costs["reasoning_chars"] >= 1500 and costs["reasoning_chars_kept"] == 0


def test_views_render_with_the_qwen35_template():
    pytest.importorskip("jinja2")
    transformers = pytest.importorskip("transformers")
    try:
        tokenizer = transformers.AutoTokenizer.from_pretrained(
            "Qwen/Qwen3.5-4B", local_files_only=True
        )
    except Exception:  # noqa: BLE001 - not in the local cache
        pytest.skip("Qwen/Qwen3.5-4B tokenizer not cached")

    def render(messages):
        rendered = []
        for message in messages:
            message = dict(message)
            if message.get("tool_calls"):
                message["tool_calls"] = [
                    {
                        **call,
                        "function": {
                            **call["function"],
                            "arguments": json.loads(call["function"]["arguments"]),
                        },
                    }
                    for call in message["tool_calls"]
                ]
            rendered.append(message)
        return tokenizer.apply_chat_template(
            rendered, tokenize=False, add_generation_prompt=True
        )

    history = _episode(23)
    served = render(ContextView().build(history))
    stripped = render(ContextView(past_reasoning="strip").build(history))
    assert "thinking 0 thinking 0" in served
    assert "thinking 0" not in stripped
    # The template still opens an empty think block for each earlier turn of
    # the tool chain: `strip` shows the model that it thought nothing there.
    assert stripped.count("<think>\n\n</think>") >= 23
    assert "elided to keep the context short" in served
