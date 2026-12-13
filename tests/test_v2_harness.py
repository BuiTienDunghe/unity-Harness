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
