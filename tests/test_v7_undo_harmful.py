"""unity.undo_harmful (harmful_edits.py) and unity.clear_notes."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from frognano.config import UnityConfig
from frognano.harness.leaf_unity import value_notes
from frognano.harness.leaf_unity.harmful_edits import HarmfulEdits
from frognano.harness.leaf_unity.toolbox import UnityToolbox

ALL = [("K.Jump", "Violated: no jump"), ("K.Run", "Violated: slow"), ("K.Ahead", "Violated: short")]
ONE = [("K.Ahead", "Violated: short")]


@pytest.fixture
def project(tmp_path: Path) -> Path:
    (tmp_path / "Assets/Tests").mkdir(parents=True)
    (tmp_path / "Assets/Gen.cs").write_bytes(b"if (a == null)\r\n")
    (tmp_path / "Assets/Set.asset").write_bytes(b"m_Length: -1\n")
    (tmp_path / "Assets/Play.unity").write_bytes(b"m_Range: 7\n")
    return tmp_path


def make(project: Path, answers):
    seen = []

    def probe(mode, stop_at):
        seen.append({p.name: p.read_bytes() for p in (project / "Assets").iterdir() if p.is_file()})
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    harmful = HarmfulEdits(project, probe, lambda *a, **k: None)
    assert harmful.after_run("PlayMode", ALL) == ""  # the run before the first turn
    return harmful, seen


def edit(project: Path, *names: str) -> None:
    for name in names:
        (project / "Assets" / name).write_bytes(b"changed\n")


def test_the_change_that_breaks_the_fix_goes_back(project):
    harmful, seen = make(project, [ONE, []])
    edit(project, "Gen.cs", "Set.asset", "Play.unity")
    said = harmful.after_run("PlayMode", ONE, turns_left=10)
    assert "every visible test passes" in said and "Assets/Set.asset" in said and "Assets/Play.unity" not in said
    assert (project / "Assets/Set.asset").read_bytes() == b"m_Length: -1\n"
    assert (project / "Assets/Play.unity").read_bytes() == b"changed\n"  # tried first, no help: the agent's text returned
    assert (project / "Assets/Gen.cs").read_bytes() == b"changed\n"
    assert harmful.result[0] == [] and harmful.stats["green"] == 1 and len(seen) == 2


def test_fewer_failures_also_keep_the_original_and_other_failures_do_not(project):
    harmful, _ = make(project, [[("K.Ahead", "x")]])
    edit(project, "Gen.cs", "Set.asset")
    said = harmful.after_run("PlayMode", ALL[1:], turns_left=10)
    assert "Run passes, and only Ahead still fails" in said
    harmful, _ = make(project, [[("K.Other", "x")]])
    edit(project, "Gen.cs", "Set.asset")
    harmful.origin = {**harmful.origin, "Assets/Set.asset": b"m_Length: -1\n", "Assets/Gen.cs": b"if (a == null)\r\n"}
    assert harmful.after_run("PlayMode", ONE, turns_left=10) == ""
    assert (project / "Assets/Set.asset").read_bytes() == b"changed\n"


def test_nothing_is_tried_for_one_file_an_unchanged_result_or_a_state_seen_before(project):
    harmful, seen = make(project, [ONE, ONE])
    edit(project, "Gen.cs")
    assert harmful.after_run("PlayMode", ONE, turns_left=10) == ""
    edit(project, "Set.asset")
    assert harmful.after_run("PlayMode", ALL, turns_left=10) == ""
    assert not seen
    assert harmful.after_run("PlayMode", ONE, turns_left=10) == "" and len(seen) == 2  # each of the two files once
    assert harmful.after_run("PlayMode", ONE, turns_left=10) == "" and len(seen) == 2


def test_an_error_puts_the_text_back(project):
    harmful, _ = make(project, [RuntimeError("lost")])
    edit(project, "Gen.cs", "Set.asset")
    assert harmful.after_run("PlayMode", ONE, turns_left=10) == ""
    assert (project / "Assets/Set.asset").read_bytes() == b"changed\n" and harmful.stats["errors"] == 1


def test_a_changed_condition_on_an_asset_reference_gets_no_saved_value_note(monkeypatch):
    nodes = {"ref": [SimpleNamespace(value="{fileID: 11400000, guid: 59, type: 2}")], "num": [SimpleNamespace(value="7")],
             "none": [SimpleNamespace(value="{fileID: 0}")]}
    monkeypatch.setattr(value_notes, "_bound_assets", lambda graph, field: nodes[field])
    assert value_notes._only_references(None, "ref")
    assert not value_notes._only_references(None, "num") and not value_notes._only_references(None, "none")


def test_what_the_harness_put_back_is_not_listed_as_the_agents_change():
    recorded = []
    box = SimpleNamespace(_changes_total=0, changes=SimpleNamespace(record=recorded.append), clear_notes=True)
    UnityToolbox.note_change(box, "harness put refuted edits back", by_harness=True)
    UnityToolbox.note_change(box, "A.cs line 3")
    assert recorded == ["A.cs line 3"] and box._changes_total == 2
    box.clear_notes = False
    UnityToolbox.note_change(box, "harness put refuted edits back", by_harness=True)
    assert len(recorded) == 2


def test_the_flags_are_off_by_default():
    off, on = UnityConfig.from_dict({}), UnityConfig.from_dict({"undo_harmful": True, "clear_notes": True})
    assert not off.undo_harmful and not off.clear_notes and on.undo_harmful and on.clear_notes


@pytest.mark.parametrize("rule", ["refuted", "harmful"])
@pytest.mark.parametrize("clear", [True, False])
def test_after_a_restore_that_passes_only_the_new_state_is_told(project, monkeypatch, rule, clear):
    from frognano.harness.leaf_unity import toolbox as module

    monkeypatch.setattr(module, "render_test_feedback", lambda **kw: ("PlayMode tests: 0/2 passed, 2 failed.\n- Old: x\nLikely locations", []))
    box = UnityToolbox(SimpleNamespace(workspace=str(project), repo_path="/app"), feedback="F4", undo_refuted=rule == "refuted")
    box._get_graph, box._full_run, box.clear_notes = (lambda: None), True, clear
    data = lambda *names: {"status": "failed", "result": {"summary": {"total": 2, "passed": 2 - len(names), "failed": len(names)},  # noqa: E731
                           "results": [{"fullName": n, "state": "Failed", "message": "boom"} for n in names]}}
    if rule == "refuted":
        box.refuted.probe, box.refuted.resync = (lambda *_: True), (lambda *a, **k: None)
    else:
        box.harmful = HarmfulEdits(project, lambda *_: [], lambda *a, **k: None)
    box._format_feedback_condition("PlayMode", data("K.A"))
    if rule == "refuted":
        (project / "Assets/Play.unity").write_bytes(b"m_Range: 9\n")
    edit(project, "Gen.cs", "Set.asset")
    out = box._format_feedback_condition("PlayMode", data("K.A", "K.B"))
    assert out.startswith("PlayMode tests: 0/2 passed, 2 failed.\n")
    assert ("Old: x" in out) is not clear
    assert ("The result above is out of date" in out) is clear
    out = box._format_feedback_condition("PlayMode", data("K.A"))
    assert "out of date" not in out and "Old: x" in out  # a later run is told in full again
