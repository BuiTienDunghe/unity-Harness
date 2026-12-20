"""unity.edit_feedback: what an Edit shows after its one-line result (C1/C2)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from frognano.config import UnityConfig, load_config
from frognano.harness.leaf import environment as leaf_environment
from frognano.harness.leaf import tool_runner
from frognano.harness.leaf_unity import (
    ExtendedLeafEnvironment,
    StepBudget,
    UnityToolbox,
)
from frognano.harness.leaf_unity.edit_feedback import (
    CONTEXT_LINES,
    MAX_LINES,
    MAX_PLACES,
    edit_note,
    failure_note,
    most_similar,
    success_note,
    whitespace_matches,
)
from frognano.harness.leaf_unity.environment import host_asset_path

REPO = Path(__file__).resolve().parents[1]
NOT_FOUND = "ValueError: old_string was not found"


def _file(n: int = 40) -> str:
    return "".join(f"line {i}\n" for i in range(1, n + 1))


def _edited(before: str, old: str, new: str, **extra) -> tuple[str, str]:
    arguments = {"old_string": old, "new_string": new, **extra}
    if extra.get("replace_all"):
        after = before.replace(old, new)
    else:
        after = before.replace(old, new, 1)
    return after, success_note(before, after, arguments)


# --- C1: a successful edit shows its lines --------------------------------


def test_a_successful_edit_shows_the_edited_lines_numbered_as_read_does():
    after, note = _edited(_file(), "line 20\n", "changed 20\nadded 20b\n")
    first, last = 20 - CONTEXT_LINES, 21 + CONTEXT_LINES
    lines = note.splitlines()
    assert lines[0] == f"Lines {first}-{last} after the edit:"
    assert lines[1] == f"{first}. line {first}"
    assert "20. changed 20" in lines and "21. added 20b" in lines
    assert lines[-1] == f"{last}. {after.splitlines()[last - 1]}"


def test_the_lines_shown_match_what_read_would_show(tmp_path):
    path = tmp_path / "A.cs"
    before = "﻿using UnityEngine;\n\tpublic class A\n\t{\n\t\tint x = 1;\n\t}\n"
    after, note = _edited(before, "\t\tint x = 1;", "\t\tint x = 2;")
    path.write_text(after, encoding="utf-8")
    read = tool_runner._read({"file_path": str(path)}).splitlines()[1:]
    assert note.splitlines()[1:] == read  # BOM, tabs and numbering included


def test_edits_at_the_ends_of_a_file_are_clipped():
    _, note = _edited(_file(), "line 1\n", "first\n")
    assert note.splitlines()[0] == f"Lines 1-{1 + CONTEXT_LINES} after the edit:"
    _, note = _edited(_file(), "line 40\n", "last\n")
    assert note.splitlines()[0] == f"Lines {40 - CONTEXT_LINES}-40 after the edit:"


def test_a_deletion_shows_the_lines_around_it():
    after, note = _edited(_file(), "line 20\n", "")
    assert "20. line 21" in note.splitlines()
    assert "line 20" not in after


def test_replace_all_merges_near_places_and_caps_far_ones():
    text = "".join(
        "x = 1;\n" if i % 100 == 0 else f"other {i}\n" for i in range(1, 600)
    )
    _, note = _edited(text, "x = 1;", "x = 2;", replace_all=True)
    headers = [line for line in note.splitlines() if line.startswith("Lines ")]
    assert len(headers) == MAX_PLACES
    assert note.splitlines()[-1] == "[2 more edited places not shown]"
    near = "a\nx\nb\nx\nc\n"
    _, note = _edited(near, "x", "y", replace_all=True)
    assert [line for line in note.splitlines() if line.startswith("Lines ")] == [
        "Lines 1-5 after the edit:"
    ]


def test_a_long_edit_is_cut_at_the_line_limit():
    new = "".join(f"new {i}\n" for i in range(200))
    _, note = _edited(_file(), "line 20\n", new)
    numbered = [line for line in note.splitlines() if line[:1].isdigit()]
    assert len(numbered) == MAX_LINES
    assert note.splitlines()[-1].startswith("[lines ") and "not shown]" in note


def test_no_note_when_the_file_is_not_what_the_edit_alone_makes():
    before = _file()
    arguments = {"old_string": "line 20\n", "new_string": "changed\n"}
    assert success_note(before, before + "extra\n", arguments) is None
    assert (
        success_note(before, before, {"old_string": "absent", "new_string": "x"})
        is None
    )


# --- C2: a failed edit shows where the file is closest ---------------------


def test_text_that_differs_only_in_whitespace_is_shown_with_its_lines():
    text = "class A\n{\n\tvoid Jump ()\n\t{\n\t\tvelocity.y = m_JumpStrength;\n\t}\n}\n"
    old = "    void Jump ()\n    {\n        velocity.y = m_JumpStrength;"
    note = failure_note(text, {"old_string": old}, NOT_FOUND)
    assert note.splitlines() == [
        "The file has this text with different whitespace at lines 3-5:",
        "3. \tvoid Jump ()",
        "4. \t{",
        "5. \t\tvelocity.y = m_JumpStrength;",
    ]


def test_several_whitespace_matches_give_only_their_lines():
    text = "\ta = 1;\n\tb;\n  a = 1;\n"
    note = failure_note(text, {"old_string": "a = 1;"}, NOT_FOUND)
    assert note == "The file has this text with different whitespace at lines 1, 3."
    assert whitespace_matches(text, "a = 1;") == [(1, 1), (3, 3)]


def test_similar_lines_are_shown_only_when_close_enough():
    text = "".join(f"  propertyPath: m_Field{i}\n  value: {i}\n" for i in range(50))
    close = "  propertyPath: m_Field17\n  value: 170"
    note = failure_note(text, {"old_string": close}, NOT_FOUND)
    assert note.splitlines()[0] == "The most similar lines in the file are 35-36:"
    assert note.splitlines()[1:] == ["35.   propertyPath: m_Field17", "36.   value: 17"]
    far = "  propertyPath: m_RunSpeed\n  value: 10"
    assert failure_note(text, {"old_string": far}, NOT_FOUND) is None


def test_a_single_line_is_compared_with_every_line_of_a_large_scene():
    common = "      objectReference: {fileID: 0}\n"
    text = common * 60000 + "      propertyPath: m_MaxRunSpeed\n" + common * 100
    assert most_similar(text, "propertyPath: m_MaxRunSpeeds") == [(60001, 60001)]


def test_equally_similar_places_are_listed_not_shown():
    block = (
        "    - target: {fileID: 1}\n      propertyPath: m_RunSpeed\n      value: 10\n"
    )
    text = block + "other\n" * 20 + block
    old = "    - target: {fileID: 1}\n      propertyPath: m_RunSpeed\n      value: 12"
    note = failure_note(text, {"old_string": old}, NOT_FOUND)
    assert note == "The most similar lines in the file are at lines 1-3, 24-26."


def test_a_long_old_string_of_common_scene_lines_gives_up_instead_of_stalling():
    common = [
        "      objectReference: {fileID: 0}",
        "      value: 0",
        "    - target: {fileID: 0}",
    ]
    text = "\n".join(common[i % 3] for i in range(60000)) + "\n"
    old = "\n".join(common[i % 3] for i in range(100)) + "x"
    assert most_similar(text, old) == []


def test_matched_several_times_gives_the_line_of_each_match():
    text = "x = 1;\ny\nx = 1;\n"
    error = "ValueError: old_string matched 2 times; set replace_all=true or use a"
    note = failure_note(text, {"old_string": "x = 1;"}, error)
    assert note == "old_string starts at lines 1, 3."


def test_edit_note_reads_the_runner_first_line_only():
    before = _file()
    args = {"old_string": "line 20\n", "new_string": "changed\n"}
    after = before.replace("line 20\n", "changed\n", 1)
    assert edit_note(before, after, args, "Edited Assets/A.cs (1 replacement).\n")
    assert edit_note(before, None, {"old_string": "line  20"}, NOT_FOUND + "\n")
    assert edit_note(before, after, args, "Tool runner exited with code 1.\n") is None
    assert (
        edit_note(before, None, args, "ValueError: old_string must be non-empty")
        is None
    )


# --- the environment: on, off, and the paths it will touch ----------------


def _workspace(tmp_path: Path) -> Path:
    scripts = tmp_path / "Assets" / "Scripts"
    scripts.mkdir(parents=True)
    (scripts / "A.cs").write_text(_file(), encoding="utf-8")
    (tmp_path / "Assets" / "Tests").mkdir()
    (tmp_path / "Assets" / "Tests" / "T.cs").write_text("test\n", encoding="utf-8")
    (tmp_path / "ProjectSettings").mkdir()
    (tmp_path / "ProjectSettings" / "P.asset").write_text(_file(), encoding="utf-8")
    return tmp_path


def _environment(monkeypatch, workspace, *, edit_feedback=True, budget=None):
    """The container's runner, run on the host workspace (/app is it)."""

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
        runtime, toolbox=toolbox, budget=budget, edit_feedback=edit_feedback
    )


def test_the_environment_appends_the_note_before_the_turns_left(monkeypatch, tmp_path):
    workspace = _workspace(tmp_path)
    budget = StepBudget(10)
    budget.used = 3
    env = _environment(monkeypatch, workspace, budget=budget)
    arguments = {
        "file_path": "/app/Assets/Scripts/A.cs",
        "old_string": "line 20\n",
        "new_string": "changed 20\n",
    }
    observation = env.execute("Edit", arguments)
    lines = observation.splitlines()
    assert lines[0].startswith("Edited ") and lines[0].endswith("(1 replacement).")
    assert lines[1] == "Lines 10-30 after the edit:" and "20. changed 20" in lines
    assert lines[-1] == "[7 turns left]"
    failed = env.execute("Edit", {**arguments, "old_string": "line  21\n"})
    assert failed.splitlines()[0] == NOT_FOUND
    assert "different whitespace at lines 21-21" in failed
    assert env.edit_notes == {"edited_lines": 1, "closest_text": 1}


def test_off_keeps_the_p5_output(monkeypatch, tmp_path):
    workspace = _workspace(tmp_path)
    env = _environment(monkeypatch, workspace, edit_feedback=False)
    arguments = {
        "file_path": "/app/Assets/Scripts/A.cs",
        "old_string": "line 20\n",
        "new_string": "changed 20\n",
    }
    observation = env.execute("Edit", arguments)
    assert observation.strip().splitlines() == [observation.strip()]
    assert env.edit_notes == {"edited_lines": 0, "closest_text": 0}


def test_only_files_under_assets_get_a_note(monkeypatch, tmp_path):
    workspace = _workspace(tmp_path)
    env = _environment(monkeypatch, workspace)
    outside = {
        "file_path": "/app/ProjectSettings/P.asset",
        "old_string": "line 20\n",
        "new_string": "changed\n",
    }
    assert len(env.execute("Edit", outside).strip().splitlines()) == 1
    tests = {
        "file_path": "/app/Assets/Tests/T.cs",
        "old_string": "test",
        "new_string": "x",
    }
    assert env.execute("Edit", tests).startswith("ERROR: Assets/Tests is read-only")
    assert (workspace / "Assets" / "Tests" / "T.cs").read_text(
        encoding="utf-8"
    ) == "test\n"


def test_host_paths_stay_inside_assets(tmp_path):
    workspace = _workspace(tmp_path)
    assert (
        host_asset_path("Assets/Scripts/A.cs", "/app", workspace)
        == (workspace / "Assets" / "Scripts" / "A.cs").resolve()
    )
    assert (
        host_asset_path("/app/Assets/../ProjectSettings/P.asset", "/app", workspace)
        is None
    )
    assert host_asset_path("/app/Assets/Scripts/Missing.cs", "/app", workspace) is None
    assert host_asset_path("/etc/passwd", "/app", workspace) is None
    assert host_asset_path("", "/app", workspace) is None


def test_no_toolbox_means_no_feedback(monkeypatch):
    monkeypatch.setattr(leaf_environment.LeafEnvironment, "_provision", lambda self: 0)
    runtime = SimpleNamespace(task={"repo_path": "/app"}, logger=None)
    env = ExtendedLeafEnvironment(runtime, edit_feedback=True)
    assert env.edit_feedback is False


# --- configuration ----------------------------------------------------------


def test_edit_feedback_is_off_by_default_and_on_in_the_redrunner_presets():
    assert UnityConfig().edit_feedback is False
    assert UnityConfig.from_dict({}).edit_feedback is False
    for name in ("redrunner-unity-128k.yaml", "redrunner-test-128k.yaml"):
        assert load_config(REPO / "configs" / name).unity.edit_feedback is True


@pytest.mark.parametrize("value", [True, False])
def test_edit_feedback_is_read_from_the_unity_section(value):
    assert UnityConfig.from_dict({"edit_feedback": value}).edit_feedback is value
