"""Loop control G0: turn records, the model request log, the P5 baseline and
the replay selection (scripts/loop_baseline.py, scripts/replay_states.py)."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from frognano.harness.leaf.ollama_client import OllamaChatClient
from frognano.harness.leaf_unity.analysis import step_mutated_project
from frognano.harness.leaf_unity.code_asset_graph import CounterexampleInput
from frognano.harness.leaf_unity.environment import ExtendedChatClient
from frognano.harness.leaf_unity.feedback import render_test_feedback
from frognano.harness.leaf_unity.turn_state import (
    classify_test_output,
    history_metrics,
    is_mutating_call,
    parse_history,
    phase_after,
)

REPO = Path(__file__).resolve().parents[1]


def _script(name: str):
    spec = importlib.util.spec_from_file_location(name, REPO / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    # Registered first: dataclasses look their module up while being created.
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _call(call_id, name, arguments):
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(arguments)},
    }


def _assistant(*calls, reasoning="", content="", field="reasoning_content"):
    message = {"role": "assistant", "content": content, field: reasoning}
    if calls:
        message["tool_calls"] = list(calls)
    return message


def _tool(call_id, text):
    return {"role": "tool", "tool_call_id": call_id, "content": text}


# --- run_tests outcomes -------------------------------------------------------


@pytest.mark.parametrize(
    "text, status, passed, total",
    [
        ("PlayMode tests: 13/14 passed, 1 failed.\n- Jump: no", "fail", 13, 14),
        ("PlayMode tests: 14/14 passed, 0 failed.", "pass", 14, 14),
        ("PASS", "pass", None, None),
        ("FAIL\n[12 turns left]", "fail", None, None),
        (
            "Warning: re-imported 2 assets\nPlayMode tests: 3/3 passed, 0 failed.",
            "pass",
            3,
            3,
        ),
        (
            "Compile errors (tests not run):\nA.cs(3,1): error CS1002",
            "compile_error",
            None,
            None,
        ),
        ("This project has no PlayMode tests.", "no_tests", None, None),
        ("ERROR: could not start tests: busy", "error", None, None),
        ("something else", "unknown", None, None),
    ],
)
def test_classify_test_output(text, status, passed, total):
    outcome = classify_test_output(text)
    assert (outcome.status, outcome.passed, outcome.total) == (status, passed, total)


def test_test_status_is_the_same_in_every_feedback_condition():
    failing = [
        CounterexampleInput(
            test_name="Jump_OnlyFromGround",
            violated="pressing Jump in the air boosts the character",
            expected="vy <= 9",
            actual="12",
            tick=52,
        )
    ]
    for condition in ("F0", "F1", "F2", "F3", "F4"):
        failed, _ = render_test_feedback(
            condition=condition,
            mode="PlayMode",
            total=14,
            passed=13,
            failed=1,
            counterexamples=failing,
        )
        passed, _ = render_test_feedback(
            condition=condition,
            mode="PlayMode",
            total=14,
            passed=14,
            failed=0,
            counterexamples=[],
        )
        assert classify_test_output(failed).status == "fail", condition
        assert classify_test_output(passed).status == "pass", condition


# --- history parsing ----------------------------------------------------------


def _history():
    return [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "task"},
        _assistant(
            _call("call_0", "run_tests", {"mode": "PlayMode"}), reasoning="plan"
        ),
        _tool("call_0", "PlayMode tests: 1/2 passed, 1 failed."),
        _assistant(
            _call("call_0", "Read", {"file_path": "/app/Assets/A.cs"}),
            _call(
                "call_1",
                "manage_prefabs",
                {"action": "get_info", "prefab_path": "Assets/P.prefab"},
            ),
            reasoning="look",
            field="reasoning",
        ),
        _tool("call_0", "class A {}"),
        _tool("call_1", "{fields}"),
        _assistant(_call("x", "Edit", {"file_path": "/app/Assets/Tests/T.cs"})),
        _tool("x", "ERROR: Assets/Tests is read-only"),
        _assistant(_call("y", "Edit", {"file_path": "/app/Assets/A.cs"})),
        _tool("y", "ok"),
        _assistant(_call("z", "run_tests", {"mode": "PlayMode"})),
        _tool("z", "PlayMode tests: 2/2 passed, 0 failed."),
        _assistant(_call("w", "run_tests", {"mode": "PlayMode"})),
        _tool("w", "PASS"),
        _assistant(content="done"),
    ]


def test_parse_history_matches_results_by_turn_even_with_repeated_ids():
    turns = parse_history(_history())
    assert [turn.index for turn in turns] == list(range(7))
    assert turns[0].test.status == "fail" and turns[0].reasoning == "plan"
    # call_0 is used again in the second turn: its result is that turn's.
    assert turns[1].calls[0].observation == "class A {}"
    assert turns[1].calls[1].observation == "{fields}"
    assert turns[1].reasoning == "look"  # Ollama's field name
    assert turns[1].paths == ("/app/Assets/A.cs", "Assets/P.prefab")
    assert not turns[2].mutated and turns[2].calls[0].failed
    assert turns[3].mutated
    assert turns[4].test.status == "pass"
    assert turns[6].calls == () and turns[6].content == "done"
    assert turns[3].message_index == 9


def test_phase_after_uses_what_the_previous_turn_returned():
    turns = parse_history(_history())
    assert phase_after(None) == "start"
    assert phase_after(turns[0]) == "after_test_fail"
    assert phase_after(turns[1]) == "after_nav"
    assert phase_after(turns[2]) == "after_nav"  # a refused edit changes nothing
    assert phase_after(turns[3]) == "after_edit"
    assert phase_after(turns[4]) == "after_test_pass"


def test_history_metrics_counts_stall_signals():
    turns = parse_history(_history())
    metrics = history_metrics(turns)
    assert metrics["test_runs"] == 3
    # The third run follows the second with no change in between.
    assert metrics["wasted_test_runs"] == 1
    assert metrics["duplicate_calls"] == 0  # run_tests repeats are not counted
    assert metrics["edit_turns"] == 1
    assert metrics["turns_since_edit"] == 3
    assert metrics["longest_no_edit_streak"] == 3
    repeated = parse_history(
        [
            _assistant(_call("a", "Read", {"file_path": "/app/A.cs"})),
            _tool("a", "x"),
            _assistant(_call("b", "Read", {"file_path": "/app/A.cs"})),
            _tool("b", "x"),
        ]
    )
    assert history_metrics(repeated)["duplicate_calls"] == 1


def test_mutation_definition_is_shared_with_the_gate_2_analysis():
    assert is_mutating_call("Bash", '{"command": "sed -i s/a/b/ A.cs"}', "ERROR: x")
    assert not is_mutating_call("Bash", '{"command": "cat A.cs"}', "")
    assert is_mutating_call("manage_prefabs", '{"action": "modify_contents"}', "ok")
    assert not is_mutating_call("manage_prefabs", '{"action": "get_info"}', "ok")
    assert not is_mutating_call("Write", "{}", "ERROR: denied")
    step = {
        "assistant": {"tool_calls": [_call("a", "manage_components", {})]},
        "observations": [{"observation": "ok"}],
    }
    assert step_mutated_project(step)


# --- model request log ----------------------------------------------------------


def _answer(*, finish="stop", reasoning="", content="", tool_calls=None, completion=10):
    message = SimpleNamespace(
        content=content, reasoning=reasoning, tool_calls=tool_calls
    )
    return SimpleNamespace(
        choices=[SimpleNamespace(message=message, finish_reason=finish)],
        usage=SimpleNamespace(prompt_tokens=1000, completion_tokens=completion),
    )


def _client(monkeypatch, answers, **options):
    from frognano.harness.leaf.agent import LeafConfig

    answers = iter(answers)
    monkeypatch.setattr(
        "frognano.harness.leaf.agent.OpenAIChatClient.complete",
        lambda self, messages, *, tools: next(answers),
    )
    config = LeafConfig(
        model="m",
        base_url="http://h/v1",
        api_key="k",
        max_tokens_per_turn=8192,
        max_context_tokens=65536,
    )
    return OllamaChatClient(config, **options)


def test_every_request_is_logged_with_its_turn_time_and_tokens(monkeypatch):
    call = [
        SimpleNamespace(id="c", function=SimpleNamespace(name="Read", arguments="{}"))
    ]
    cut = _answer(finish="length", reasoning="x" * 300, completion=8192)
    rescued = _answer(finish="tool_calls", tool_calls=call, completion=40)
    client = _client(monkeypatch, [cut, rescued], retry_thinking_cutoff=True)
    assert client.complete([], tools=[]) is rescued
    first, second = client.requests
    assert first["turn"] == second["turn"] == 1
    assert (first["thinking"], second["thinking"]) == (True, False)
    assert first["completion_tokens"] == 8192 and first["reasoning_chars"] == 300
    assert second["tool_calls"] == 1 and second["finish_reason"] == "tool_calls"
    assert first["prompt_tokens"] == 1000 and first["streamed"] is False
    assert first["sec"] >= 0
    wrapped = ExtendedChatClient(client)
    assert wrapped.model_requests == client.requests
    assert ExtendedChatClient(object()).model_requests == []
    assert object.__new__(OllamaChatClient).requests == ()


def test_a_stream_closed_early_logs_the_usage_it_saw(monkeypatch):
    class Stream:
        def __iter__(self):
            for _ in range(10):
                delta = SimpleNamespace(
                    reasoning="y" * 600,
                    reasoning_content=None,
                    content=None,
                    tool_calls=None,
                )
                yield SimpleNamespace(
                    choices=[SimpleNamespace(delta=delta, finish_reason=None)],
                    usage=None,
                )

        def close(self):
            pass

    monkeypatch.setattr(
        OllamaChatClient, "_create_stream", lambda self, messages, *, tools: Stream()
    )
    client = _client(
        monkeypatch, [_answer()], retry_thinking_cutoff=True, thinking_budget_chars=1500
    )
    client.complete([], tools=[])
    aborted = client.requests[0]
    assert aborted["streamed"] is True and aborted["early_abort"] == "thinking_budget"
    assert aborted["completion_tokens"] is None and aborted["reasoning_chars"] == 1800
    assert aborted["first_token_sec"] >= 0
    assert "first_token_sec" not in client.requests[1]  # the retry did not stream


# --- baseline and replay scripts ------------------------------------------------


def _fake_run(root: Path) -> Path:
    run = root / "m" / "redrunner-unity-128k"
    (run / "trajectories" / "t1").mkdir(parents=True)
    rows = []
    episodes = {
        0: (_history(), "agent", True, 120.0),
        1: (
            _history()[:4] + [_assistant(reasoning="loop " * 1000)],
            "max_tokens_per_turn",
            False,
            300.0,
        ),
        2: (_history()[:8], "max_turns", False, 90.0),
        3: (_history()[:12], "agent", False, 150.0),
    }
    for seed, (messages, exit_reason, clean, llm_sec) in episodes.items():
        path = run / "trajectories" / "t1" / f"trajectory_seed-{seed}.json"
        tokens = sum(len(json.dumps(m)) for m in messages) // 4
        path.write_text(
            json.dumps(
                {
                    "messages": messages,
                    "tools": [{"type": "function", "function": {"name": "Read"}}],
                    "exit_reason": exit_reason,
                    "context_tokens": tokens,
                    "unity_grade": {"clean_success": clean},
                }
            ),
            encoding="utf-8",
        )
        rows.append(
            {
                "instance_id": "t1",
                "seed": seed,
                "trajectory": str(root / "elsewhere.json"),  # moved run folder
                "timings": {"llm_sec": llm_sec},
            }
        )
    (run / "results.jsonl").write_text(
        "\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8"
    )
    (run / "summary.json").write_text(json.dumps({"token_counter": "chars"}))
    (run / "config.json").write_text(json.dumps({"model": {"name": "m-tag"}}))
    return run


def test_loop_baseline_reports_cuts_phases_stalls_and_time(tmp_path, capsys):
    baseline = _script("loop_baseline")
    run = _fake_run(tmp_path)
    out = tmp_path / "baseline.json"
    baseline.main([str(run), "--out", str(out)])
    result = json.loads(out.read_text(encoding="utf-8"))
    assert result["episodes"] == 4 and result["clean_success"] == 1
    assert result["cut_turns"] == 1
    assert result["cut_given_reasoning_at_least"]["1000"] == "1/1"
    assert result["past_reasoning"]["verdict"] in ("shown", "not_shown")
    assert set(result["reasoning_by_phase"]) <= {
        "start",
        "after_nav",
        "after_edit",
        "after_test_pass",
        "after_test_fail",
        "after_compile_error",
    }
    assert result["stall_signals"]["test_runs"] >= 3
    assert result["time"]["episodes"] == 4
    assert set(result["time"]["split"]) == {
        "prefill",
        "decode_thinking",
        "decode_acting",
    }
    assert len(result["cuts_by_seen_context_quartile"]) == 4
    assert '"episodes": 4' in capsys.readouterr().out
    # Two episodes are too few to fit time.
    short = baseline.analyse(run, "chars", time_first=2)
    assert short["time"]["note"] == "too few episodes to fit"


def test_replay_select_is_reproducible_and_dry_run_sizes_every_arm(tmp_path):
    replay = _script("replay_states")
    run = _fake_run(tmp_path)
    first, second = tmp_path / "a.json", tmp_path / "b.json"
    for out in (first, second):
        replay.main(
            ["select", str(run), "--out", str(out), "--late", "2", "--pre-edit", "1"]
        )
    manifest = json.loads(first.read_text(encoding="utf-8"))
    assert manifest == json.loads(second.read_text(encoding="utf-8"))
    categories = [state["category"] for state in manifest["states"]]
    assert categories.count("pre_cut") == 1
    assert categories.count("pre_edit") == 1 and categories.count("late") == 2
    assert len({state["id"] for state in manifest["states"]}) == len(categories)
    cut = next(s for s in manifest["states"] if s["category"] == "pre_cut")
    assert cut["model"] == "m-tag" and cut["turn"] == 1

    out = tmp_path / "dry.json"
    replay.main(["dry-run", str(first), "--out", str(out)])
    result = json.loads(out.read_text(encoding="utf-8"))
    assert result["token_counter"] == ["chars"]
    assert len(result["rows"]) == len(categories)
    row = next(r for r in result["rows"] if r["id"] == cut["id"])
    # The history before the cut turn: system, user, one turn and its result.
    assert row["messages"] == 4 and row["reasoning_in_history"] == 1
    with pytest.raises(SystemExit):
        replay.dry_run(manifest["states"], ["no-such-arm"], "chars")


def test_token_costs_carry_stall_signals_and_request_totals():
    from frognano.harness.leaf_unity.analysis import extract_token_costs

    trajectory = {
        "messages": _history(),
        "leaf_extension": {
            "model_requests": [
                {"sec": 1.5, "prompt_tokens": 100, "completion_tokens": 7},
                {"sec": 0.5, "prompt_tokens": None, "completion_tokens": None},
            ]
        },
    }
    costs = extract_token_costs(trajectory)
    assert costs["wasted_test_runs"] == 1 and costs["duplicate_calls"] == 0
    assert costs["longest_no_edit_streak"] == 3
    assert costs["model_requests"] == 2 and costs["model_request_sec"] == 2.0
    assert costs["prompt_tokens_sent"] == 100 and costs["completion_tokens"] == 7
    assert extract_token_costs({})["model_requests"] == 0


@pytest.mark.parametrize(
    "command, gate2, changes",
    [
        ("cd /app && sed -i 's/4/12/' Assets/A.cs", True, True),
        ("python3 -c \"print(open('Assets/P.prefab').read())\"", True, False),
        ('grep -n "a > b" Assets/A.cs', True, False),
        ("cat > /app/Assets/B.cs <<EOF\nclass B {}\nEOF", True, True),
        ("python3 -c \"open('a','w').write('x')\"", True, True),
        ("ls Assets", False, False),
    ],
)
def test_loop_control_counts_bash_as_a_change_only_when_it_writes(
    command, gate2, changes
):
    from frognano.harness.leaf_unity.turn_state import changes_project

    raw = json.dumps({"command": command})
    assert is_mutating_call("Bash", raw, "") is gate2
    turn = parse_history(
        [_assistant(_call("a", "Bash", {"command": command})), _tool("a", "")]
    )[0]
    assert changes_project(turn.calls[0]) is changes
    assert turn.mutated is changes
