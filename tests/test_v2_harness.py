"""Harness v2 additions: Edit re-indentation (R5) and run_tests before turn 1 (R1)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from frognano.config import UnityConfig, load_config
from frognano.harness.leaf import environment as leaf_environment
from frognano.harness.leaf import tool_runner
from frognano.harness.leaf_unity import ExtendedLeafEnvironment, UnityToolbox
from frognano.harness.leaf_unity.edit_reindent import reindent_note, reindented
from frognano.harness.leaf_unity.extension import PRETEST_HEADER, with_pretest

REPO = Path(__file__).resolve().parents[1]

CS = (
    "namespace A\n"
    "{\n"
    "\tpublic class Chest\n"
    "\t{\n"
    "\t\t[SerializeField]\n"
    "\t\tprotected int m_MinimumCoins = 4;\n"
    "\t\tpublic void Open ()\n"
    "\t\t{\n"
    "\t\t\tint n = Random.Range (m_MinimumCoins, m_MaximumCoins);\n"
    "\t\t}\n"
    "\t}\n"
    "}\n"
)

YAML = (
    "MonoBehaviour:\n"
    "  m_Name: \n"
    "  m_MaxRunSpeed: 9\n"
    "  m_RunSpeed: 4.5\n"
    "  m_JumpStrength: 8\n"
    "  m_Actions:\n"
    "  - Kick\n"
)


# --- R5: the pure function ----------------------------------------------------


def test_tabs_in_the_file_spaces_in_old_string_are_shifted_back_to_tabs():
    old = "    [SerializeField]\n    protected int m_MinimumCoins = 4;"
    new = "    [SerializeField]\n    protected int m_MinimumCoins = 5;"
    out = reindented(CS, old, new)
    assert out is not None
    exact, shifted, span = out
    assert exact == "\t\t[SerializeField]\n\t\tprotected int m_MinimumCoins = 4;"
    assert shifted == "\t\t[SerializeField]\n\t\tprotected int m_MinimumCoins = 5;"
    assert span == (5, 6)
    assert CS.replace(exact, shifted).count("m_MinimumCoins = 5") == 1


def test_new_lines_deeper_than_old_keep_the_same_shift():
    old = "\tpublic void Open ()\n\t{"
    new = "\tpublic void Open ()\n\t{\n\t\tLog ();"
    exact, shifted, _ = reindented(CS, old, new)
    assert exact == "\t\tpublic void Open ()\n\t\t{"
    assert shifted == "\t\tpublic void Open ()\n\t\t{\n\t\t\tLog ();"


def test_yaml_with_a_missing_indent_gets_it_back():
    old = "m_RunSpeed: 4.5\nm_JumpStrength: 8\n"
    new = "m_RunSpeed: 4.5\nm_JumpStrength: 12\n"
    exact, shifted, span = reindented(YAML, old, new)
    assert exact == "  m_RunSpeed: 4.5\n  m_JumpStrength: 8\n"
    assert shifted == "  m_RunSpeed: 4.5\n  m_JumpStrength: 12\n"
    assert span == (4, 5)


@pytest.mark.parametrize(
    ("old", "why"),
    [
        ("  m_JumpStrength: 8", "already exact: Leaf applies it"),
        ("  m_JumpStrength:  8", "space inside the line"),
        ("m_RunSpeed: 4.5\n    m_JumpStrength: 8", "the shift is not constant"),
        ("\nm_JumpStrength: 8", "blank line first"),
        ("m_Missing: 1", "not in the file"),
    ],
)
def test_refused(old, why):
    assert reindented(YAML, old, "x") is None, why


def test_two_places_are_refused():
    text = "a:\n  b: 1\nc:\n  b: 1\n"
    assert reindented(text, "b: 1", "b: 2") is None


def test_a_mixed_file_refuses_a_new_indentation_it_cannot_write():
    text = "x\n\t  a = 1;\n\t  b = 2;\ny\n"
    assert reindented(text, "  a = 1;\n  b = 2;", "  a = 1;\n      c = 3;") is None
    # Lines that reuse old_string's indentation are fine.
    exact, shifted, _ = reindented(text, "  a = 1;\n  b = 2;", "  a = 1;\n  c = 3;")
    assert shifted == "\t  a = 1;\n\t  c = 3;"


def test_a_shift_below_column_zero_is_refused():
    text = "a:\n  b: 1\n"
    # old_string has 4 spaces where the file has 2: a new line at column 0
    # would have to move to column -2.
    assert reindented(text, "    b: 1", "    b: 1\nc: 2") is None
    assert reindented(text, "    b: 1", "    b: 2")[1] == "  b: 2"


# --- R5: inside the environment ---------------------------------------------


def _workspace(tmp_path: Path) -> Path:
    scripts = tmp_path / "Assets" / "Scripts"
    scripts.mkdir(parents=True)
    (scripts / "Chest.cs").write_bytes(CS.encode("utf-8"))
    return tmp_path


def _environment(monkeypatch, workspace, *, edit_reindent=True, edit_feedback=True):
    def run(self, name, arguments):
        local = dict(arguments)
        local["file_path"] = str(
            workspace / str(arguments["file_path"]).removeprefix("/app/")
        )
        return tool_runner.run_tool(name, local) + "\n", 0

    monkeypatch.setattr(leaf_environment.LeafEnvironment, "_provision", lambda self: 0)
    monkeypatch.setattr(leaf_environment.LeafEnvironment, "_execute", run)
    session = SimpleNamespace(workspace=str(workspace), repo_path="/app")
    toolbox = UnityToolbox(session, open_scene="Assets/Scenes/Play.unity")
    runtime = SimpleNamespace(
        task={"repo_path": "/app"},
        logger=SimpleNamespace(warning=lambda *a, **k: None),
        get_task_instruction=lambda: "Fix it.\n",
    )
    return ExtendedLeafEnvironment(
        runtime,
        toolbox=toolbox,
        edit_feedback=edit_feedback,
        edit_reindent=edit_reindent,
    )


ARGS = {
    "file_path": "/app/Assets/Scripts/Chest.cs",
    "old_string": "    protected int m_MinimumCoins = 4;",
    "new_string": "    protected int m_MinimumCoins = 5;",
}


def test_the_environment_applies_and_says_so(monkeypatch, tmp_path):
    workspace = _workspace(tmp_path)
    env = _environment(monkeypatch, workspace)
    observation = env.execute("Edit", dict(ARGS))
    lines = observation.splitlines()
    assert lines[0].startswith("Edited ")
    assert lines[1] == reindent_note(6, 6)
    assert "6. \t\tprotected int m_MinimumCoins = 5;" in lines
    text = (workspace / "Assets" / "Scripts" / "Chest.cs").read_text(encoding="utf-8")
    assert "\t\tprotected int m_MinimumCoins = 5;\n" in text
    assert env.reindented_edits == 1


def test_off_keeps_leafs_refusal(monkeypatch, tmp_path):
    workspace = _workspace(tmp_path)
    env = _environment(monkeypatch, workspace, edit_reindent=False)
    observation = env.execute("Edit", dict(ARGS))
    assert observation.startswith("ValueError: old_string was not found")
    assert "different whitespace at lines 6-6" in observation
    assert env.reindented_edits == 0


def test_replace_all_is_left_alone(monkeypatch, tmp_path):
    workspace = _workspace(tmp_path)
    env = _environment(monkeypatch, workspace)
    observation = env.execute("Edit", {**ARGS, "replace_all": True})
    assert observation.startswith("ValueError: old_string was not found")


def test_reindent_needs_a_toolbox(monkeypatch):
    monkeypatch.setattr(leaf_environment.LeafEnvironment, "_provision", lambda self: 0)
    runtime = SimpleNamespace(task={"repo_path": "/app"}, logger=None)
    assert ExtendedLeafEnvironment(runtime, edit_reindent=True).edit_reindent is False


# --- R1: run_tests before the first turn --------------------------------------


class _Toolbox:
    def __init__(self, results):
        self.results = list(results)
        self.calls = []

    def execute(self, name, arguments):
        self.calls.append((name, dict(arguments)))
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


def test_pretest_puts_the_result_under_the_instruction():
    box = _Toolbox(["PlayMode tests: 13/14 passed, 1 failed.\n- Jump: ..."])
    text, record = with_pretest("Fix the jump.\n", box)
    assert box.calls == [("run_tests", {"mode": "PlayMode"})]
    assert text == (
        f"Fix the jump.\n\n{PRETEST_HEADER}\n"
        "PlayMode tests: 13/14 passed, 1 failed.\n- Jump: ...\n"
    )
    assert record["mode"] == "PlayMode" and record["shown"] is True


def test_pretest_at_f0_shows_only_fail():
    text, record = with_pretest("Fix it.", _Toolbox(["FAIL"]))
    assert text.endswith(f"{PRETEST_HEADER}\nFAIL\n") and record["chars"] == 4


def test_pretest_falls_back_to_editmode():
    box = _Toolbox(["This project has no PlayMode tests.", "EditMode tests: 3/4 passed"])
    text, record = with_pretest("Fix it.", box)
    assert [c[1]["mode"] for c in box.calls] == ["PlayMode", "EditMode"]
    assert "(mode EditMode)" in text and record["mode"] == "EditMode"


@pytest.mark.parametrize("result", ["ERROR: could not start tests: x", RuntimeError("down")])
def test_pretest_failure_leaves_the_instruction(result):
    text, record = with_pretest("Fix it.", _Toolbox([result]))
    assert text == "Fix it." and record["shown"] is False


# --- configuration --------------------------------------------------------------


def test_both_are_off_by_default_and_in_the_locked_presets():
    assert UnityConfig().edit_reindent is False and UnityConfig().pretest is False
    assert UnityConfig.from_dict({}).pretest is False
    for name in ("redrunner-unity-128k.yaml", "redrunner-test-128k.yaml"):
        unity = load_config(REPO / "configs" / name).unity
        assert unity.edit_reindent is False and unity.pretest is False


def test_both_are_read_from_the_unity_section():
    unity = UnityConfig.from_dict({"edit_reindent": True, "pretest": True})
    assert unity.edit_reindent is True and unity.pretest is True


# --- v2 client: token-repeat aborts and token estimates (2026-12-13) ---------------

import json as _json  # noqa: E402
from types import SimpleNamespace as _NS  # noqa: E402

from frognano.config import ModelConfig  # noqa: E402
from frognano.harness.leaf.agent import LeafConfig, LeafAgent  # noqa: E402
from frognano.harness.leaf.ollama_client import (  # noqa: E402
    REPEAT_ABORT,
    OllamaChatClient,
    estimate_tokens,
    is_ollama_repeat_abort,
)
from frognano.harness.leaf_unity.thinking_policy import ThinkingPolicy  # noqa: E402


class _StatusError(Exception):
    def __init__(self, status, message):
        super().__init__(f"Error code: {status} - {{'error': {{'message': '{message}'}}}}")
        self.status_code = status


def _repeat_abort():
    return _StatusError(500, "prediction aborted, token repeat limit reached")


def _acted():
    call = _NS(id="c1", function=_NS(name="Read", arguments=_json.dumps({"file_path": "/app/a.cs"})))
    message = _NS(content="", reasoning="", tool_calls=[call])
    return _NS(
        choices=[_NS(message=message, finish_reason="tool_calls")],
        usage=_NS(prompt_tokens=900, completion_tokens=40, total_tokens=940),
    )


def _ollama(monkeypatch, outcomes, *, repeat_abort_as_cut=True):
    """An OllamaChatClient whose server gives `outcomes` in turn (an exception is
    raised); records each request's SDK max_retries and extra_body."""
    sent = []
    outcomes = iter(outcomes)

    def fake(self, messages, *, tools):
        sent.append(
            {"max_retries": self.client.max_retries, "extra_body": dict(self.config.extra_body or {})}
        )
        out = next(outcomes)
        if isinstance(out, Exception):
            raise out
        return out

    monkeypatch.setattr("frognano.harness.leaf.agent.OpenAIChatClient.complete", fake)
    config = LeafConfig(
        model="m", base_url="http://h/v1", api_key="k",
        max_tokens_per_turn=8192, max_context_tokens=65536,
    )
    return OllamaChatClient(config, repeat_abort_as_cut=repeat_abort_as_cut), sent


def test_repeat_abort_is_recognised_only_by_its_message():
    assert is_ollama_repeat_abort(_repeat_abort())
    assert not is_ollama_repeat_abort(_StatusError(500, "model runner has unexpectedly stopped"))


def test_without_the_option_a_repeat_abort_is_raised_as_before(monkeypatch):
    client, sent = _ollama(monkeypatch, [_repeat_abort()], repeat_abort_as_cut=False)
    with pytest.raises(_StatusError):
        client.complete([{"role": "user", "content": "task"}], tools=[])
    assert sent[0]["max_retries"] == 5  # the SDK's own retries, unchanged


def test_a_repeat_abort_becomes_a_cut_sent_once(monkeypatch):
    client, sent = _ollama(monkeypatch, [_repeat_abort()])
    response = client.complete([{"role": "user", "content": "task"}], tools=[])
    assert len(sent) == 1 and sent[0]["max_retries"] == 0
    choice = response.choices[0]
    assert choice.finish_reason == "length" and not choice.message.tool_calls
    assert response.usage is None  # LeafAgent reads this as a per-turn cut
    assert LeafAgent(client.config, client=client)._length_exit_reason(response) == "max_tokens_per_turn"
    assert client.requests[-1]["early_abort"] == REPEAT_ABORT
    assert client.client.max_retries == 5  # restored


def test_a_repeat_abort_is_committed_like_any_cut(monkeypatch):
    acted = _acted()
    client, sent = _ollama(monkeypatch, [_repeat_abort(), acted])
    plan = ThinkingPolicy(commit_on_cut=True).plan(
        [{"role": "system", "content": "s"}, {"role": "user", "content": "task"}]
    )
    assert client.complete([{"role": "user", "content": "task"}], tools=[], plan=plan) is acted
    assert sent[1]["extra_body"]["reasoning_effort"] == "none"
    assert client.commits[0]["reason"] == REPEAT_ABORT
    assert [r["purpose"] for r in client.requests] == ["turn", "commit"]


def test_other_retryable_errors_still_get_the_sdk_retries(monkeypatch):
    acted = _acted()
    client, sent = _ollama(monkeypatch, [_StatusError(503, "busy"), acted])
    assert client.complete([{"role": "user", "content": "task"}], tools=[]) is acted
    assert [s["max_retries"] for s in sent] == [0, 5]


def test_errors_the_sdk_would_not_retry_are_raised_at_once(monkeypatch):
    client, sent = _ollama(monkeypatch, [_StatusError(400, "bad request")])
    with pytest.raises(_StatusError):
        client.complete([{"role": "user", "content": "task"}], tools=[])
    assert len(sent) == 1


class _AbortingStream:
    """A stream that sends some thinking, then Ollama's abort."""

    def __init__(self, pieces):
        self.pieces = pieces
        self.closed = False

    def __iter__(self):
        for piece in self.pieces:
            delta = _NS(reasoning=piece, content=None, tool_calls=None)
            yield _NS(usage=None, choices=[_NS(finish_reason=None, delta=delta)])
        raise _repeat_abort()

    def close(self):
        self.closed = True


def test_a_repeat_abort_mid_stream_keeps_the_thinking_so_far(monkeypatch):
    client, _ = _ollama(monkeypatch, [])
    stream = _AbortingStream(["Let me check ", "the prefab. "])
    monkeypatch.setattr(OllamaChatClient, "_create_stream", lambda self, messages, *, tools: stream)
    response, early = client._complete_stream(
        [{"role": "user", "content": "task"}], tools=[], budget_chars=None, loop_detector=None
    )
    assert early == REPEAT_ABORT and stream.closed
    assert response.choices[0].finish_reason == "length"
    assert response.choices[0].message.reasoning_content == "Let me check the prefab. "
    assert response.usage is None


def test_a_stream_closed_early_gets_an_estimated_token_count(monkeypatch):
    monkeypatch.delenv("FROGNANO_TOKENIZER", raising=False)
    client, _ = _ollama(monkeypatch, [])
    stream = _AbortingStream(["x" * 400])
    monkeypatch.setattr(OllamaChatClient, "_create_stream", lambda self, messages, *, tools: stream)
    client._request([{"role": "user", "content": "task"}], [], loop_detector=object())
    record = client.requests[-1]
    assert record["streamed"] and record["completion_tokens"] is None
    assert (record["completion_tokens_est"], record["completion_tokens_source"]) == (100, "bytes/4")


def test_a_request_with_server_usage_has_no_estimate(monkeypatch):
    client, _ = _ollama(monkeypatch, [_acted()])
    client.complete([{"role": "user", "content": "task"}], tools=[])
    assert client.requests[-1]["completion_tokens"] == 40
    assert "completion_tokens_est" not in client.requests[-1]


def test_estimate_tokens_falls_back_to_bytes(monkeypatch):
    monkeypatch.delenv("FROGNANO_TOKENIZER", raising=False)
    assert estimate_tokens("") == (0, "empty")
    assert estimate_tokens("abcdefgh") == (2, "bytes/4")


def test_episode_cost_counts_estimates_when_the_server_gave_none():
    from frognano.harness.leaf_unity import analysis

    trajectory = {
        "steps": [],
        "leaf_extension": {
            "model_requests": [
                {"completion_tokens": 40, "reasoning_chars": 10},
                {"completion_tokens": None, "completion_tokens_est": 25, "reasoning_chars": 90},
            ]
        },
    }
    cost = analysis.extract_token_costs(trajectory)
    assert cost["completion_tokens"] == 65
    assert cost["completion_tokens_estimated"] == 1


def test_repeat_abort_option_is_off_by_default_and_read_from_config():
    base = {"name": "m", "base_url": "http://h/v1"}
    assert ModelConfig.from_dict(base).repeat_abort_as_cut is False
    assert ModelConfig.from_dict({**base, "repeat_abort_as_cut": True}).repeat_abort_as_cut is True
