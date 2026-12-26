"""unity.undo_refuted (refuted_edits.py): edits that a failing run refutes go back."""

from pathlib import Path

import pytest

from frognano.config import UnityConfig
from frognano.harness.leaf_unity.refuted_edits import RefutedEdits, signature

FAIL = [("A.Jump", "Violated: no jump\n  Expected: 3\n  Actual:   0\n  Tick:     44")]
OTHER = [("A.Jump", "Violated: no jump\n  Expected: 3\n  Actual:   1\n  Tick:     44")]
WORSE = [*FAIL, ("A.Run", "Violated: too slow")]


@pytest.fixture
def project(tmp_path: Path) -> Path:
    (tmp_path / "Assets/Tests").mkdir(parents=True)
    (tmp_path / "Assets/Mover.cs").write_bytes(b"line one\r\nline two\r\nline three\r\n")
    (tmp_path / "Assets/Hero.prefab").write_bytes(b"speed: 60\n")
    return tmp_path


def make(project: Path, greens=()):
    answers = list(greens)
    calls = {"probe": 0, "resync": 0}

    def probe(mode, stop_at):
        calls["probe"] += 1
        return answers.pop(0)

    def resync(stop_at, compiled_since_ms=None):
        calls["resync"] += 1

    refuted = RefutedEdits(project, probe, resync)
    assert refuted.after_run("PlayMode", FAIL) == ""  # the run before the first turn
    return refuted, calls


def test_same_result_puts_the_text_back_byte_for_byte(project):
    refuted, calls = make(project)
    path = project / "Assets/Mover.cs"
    original = path.read_bytes()
    path.write_bytes(original.replace(b"two", b"2"))
    note = refuted.after_run("PlayMode", FAIL, turns_left=20)
    assert path.read_bytes() == original
    assert "Assets/Mover.cs (lines 2)" in note and "did not change any test result" in note
    assert refuted.touched and calls == {"probe": 0, "resync": 0}


def test_the_same_edit_made_again_stays(project):
    refuted, _ = make(project)
    path = project / "Assets/Mover.cs"
    edited = path.read_bytes().replace(b"two", b"2")
    path.write_bytes(edited)
    assert refuted.after_run("PlayMode", FAIL)
    path.write_bytes(edited)
    assert refuted.after_run("PlayMode", FAIL) == ""
    assert path.read_bytes() == edited


def test_an_edit_on_top_of_another_edit_stays(project):
    """A correct value can look useless while an earlier wrong edit hides it (seen in a recorded episode)."""
    refuted, _ = make(project)
    mover, hero = project / "Assets/Mover.cs", project / "Assets/Hero.prefab"
    mover.write_bytes(b"a hack\n")
    assert refuted.after_run("PlayMode", OTHER) == ""  # the result moved: kept
    hero.write_bytes(b"speed: 5\n")
    assert refuted.after_run("PlayMode", OTHER) == ""
    assert hero.read_bytes() == b"speed: 5\n" and mover.read_bytes() == b"a hack\n"
    assert refuted.stats["kept_masked"] == 1


def test_a_second_wrong_guess_after_an_undo_goes_back_too(project):
    refuted, _ = make(project)
    mover, hero = project / "Assets/Mover.cs", project / "Assets/Hero.prefab"
    mover.write_bytes(b"guess one\n")
    assert refuted.after_run("PlayMode", FAIL)
    hero.write_bytes(b"speed: 7\n")
    assert "Hero.prefab" in refuted.after_run("PlayMode", FAIL)
    assert hero.read_bytes() == b"speed: 60\n"


@pytest.mark.parametrize("result", [OTHER, [], [("A.Run", "Violated: too slow")]])
def test_another_result_is_left_alone(project, result):
    refuted, _ = make(project)
    path = project / "Assets/Mover.cs"
    path.write_bytes(b"changed\n")
    assert refuted.after_run("PlayMode", result) == ""
    assert path.read_bytes() == b"changed\n"


def test_no_edit_new_files_few_turns_or_another_mode_do_nothing(project):
    refuted, _ = make(project)
    assert refuted.after_run("PlayMode", FAIL) == ""
    path = project / "Assets/Mover.cs"
    path.write_bytes(b"changed\n")
    assert refuted.after_run("EditMode", FAIL) == ""
    assert refuted.after_run("PlayMode", FAIL, turns_left=3) == ""
    path.write_bytes(b"changed again\n")
    (project / "Assets/New.cs").write_bytes(b"class New {}\n")
    assert refuted.after_run("PlayMode", FAIL) == ""
    assert path.read_bytes() == b"changed again\n"


def test_a_worse_run_keeps_the_good_edit_and_drops_the_bad_one(project):
    refuted, calls = make(project, greens=[True])
    mover, hero = project / "Assets/Mover.cs", project / "Assets/Hero.prefab"
    original = mover.read_bytes()
    mover.write_bytes(b"a hack\n")
    hero.write_bytes(b"speed: 5\n")
    note = refuted.after_run("PlayMode", WORSE, turns_left=20)
    assert "every visible test passes" in note and "Mover.cs" in note
    assert mover.read_bytes() == original and hero.read_bytes() == b"speed: 5\n"
    assert calls["probe"] == 1


def test_a_worse_run_that_no_probe_explains_keeps_all_edits(project):
    refuted, calls = make(project, greens=[False, False])
    mover, hero = project / "Assets/Mover.cs", project / "Assets/Hero.prefab"
    mover.write_bytes(b"a hack\n")
    hero.write_bytes(b"speed: 5\n")
    assert refuted.after_run("PlayMode", WORSE, turns_left=20) == ""
    assert mover.read_bytes() == b"a hack\n" and hero.read_bytes() == b"speed: 5\n"
    assert calls["probe"] == 2


def test_a_lost_probe_returns_the_agents_text(project):
    refuted, _ = make(project)  # probe() raises: no answers left
    mover, hero = project / "Assets/Mover.cs", project / "Assets/Hero.prefab"
    mover.write_bytes(b"a hack\n")
    hero.write_bytes(b"speed: 5\n")
    assert refuted.after_run("PlayMode", WORSE) == ""
    assert mover.read_bytes() == b"a hack\n" and hero.read_bytes() == b"speed: 5\n"
    assert refuted.stats["errors"] == 1


def test_signature_leaves_out_frames_and_state():
    one = 'KEYPOINT_FAILED {"keypoint":"k","violated":"v","expected":"3","actual":"0","tick":44,"state":{"x":"1"}}'
    two = one.replace("44", "45").replace('"x":"1"', '"x":"2"')
    assert signature([("T", one)]) == signature([("T", two)])
    assert signature([("T", one)]) != signature([("T", one.replace('"0"', '"1"'))])
    assert signature([("T", "NullReferenceException: a")]) != signature([("T", "b")])


def test_the_flag_is_off_by_default():
    assert UnityConfig.from_dict({"enabled": True}).undo_refuted is False
    assert UnityConfig.from_dict({"enabled": True, "undo_refuted": True}).undo_refuted is True
