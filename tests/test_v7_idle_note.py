"""unity.idle_note (idle_note.py): a word after many calls that change nothing and test nothing."""

from types import SimpleNamespace

from frognano.config import UnityConfig
from frognano.harness.leaf_unity.idle_note import EVERY, MAX_NOTES, IdleWatch

READ = ("Read", {"file_path": "Assets/A.cs"}, "1. x")
EDIT = ("Edit", {"file_path": "Assets/A.cs", "old_string": "a", "new_string": "b"}, "Edited Assets/A.cs (1 replacement).")
FAIL = ("run_tests", {"mode": "PlayMode"}, "PlayMode tests: 4/14 passed, 10 failed.\n- X:\n  Violated: y")
PASS = ("run_tests", {"mode": "PlayMode"}, "PlayMode tests: 14/14 passed, 0 failed.")


def said(watch, *calls):
    return [n for n in (watch.record(*c) for c in calls) if n]


def test_says_the_open_place_after_ten_quiet_calls_and_not_for_ever():
    watch = IdleWatch(lambda: "`if ( a == null )` (A.Awake, Assets/A.cs:4)")
    assert not said(watch, *[READ] * (EVERY - 1))
    [note] = said(watch, READ)
    assert "10 calls in a row" in note and "stopped at `if ( a == null )` (A.Awake, Assets/A.cs:4)" in note
    assert len(said(watch, *[READ] * 100)) == MAX_NOTES - 1


def test_a_change_or_a_test_run_starts_the_count_again():
    watch = IdleWatch(lambda: None)
    assert not said(watch, *[READ] * 9, EDIT, *[READ] * 9, FAIL, *[READ] * 9)
    [note] = said(watch, READ)
    assert "a wrong guess costs one run" in note


def test_nothing_is_said_after_a_green_run():
    watch = IdleWatch(lambda: None)
    assert not said(watch, PASS, *[READ] * 25)
    assert len(said(watch, EDIT, *[READ] * 10)) == 1


def test_the_environment_asks_the_line_notes():
    from frognano.harness.leaf_unity.environment import ExtendedLeafEnvironment

    env = ExtendedLeafEnvironment.__new__(ExtendedLeafEnvironment)
    env.toolbox = SimpleNamespace(line_notes=SimpleNamespace(open_place=lambda: "here"))
    assert env._open_place() == "here"
    env.toolbox = None
    assert env._open_place() is None
    assert not UnityConfig.from_dict({}).idle_note and UnityConfig.from_dict({"idle_note": True}).idle_note
