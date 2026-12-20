"""v5 edit guidance (frognano/harness/leaf_unity/edit_guidance.py) and the v5 options of the
checks (consistency.check fixes/strict) and of the toolbox (new-failure and all-pass notes).

Uses the RedRunner project under games/redrunner (no Unity), with the faulty files of a few
exam tasks laid over a copy of it."""

import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from frognano.harness.leaf_unity import consistency as cs
from frognano.harness.leaf_unity import edit_guidance as eg
from frognano.harness.leaf_unity import toolbox as toolbox_module
from frognano.harness.leaf_unity.toolbox import UnityToolbox

REPO = Path(__file__).resolve().parents[1]
BASE = REPO / "games" / "redrunner"
TASKS = REPO / "tasks" / "redrunner"
KEEP = (".prefab", ".unity", ".asset", ".cs", ".meta", ".anim", ".controller")

pytestmark = pytest.mark.skipif(
    not (BASE / "ProjectSettings/TagManager.asset").is_file() or not TASKS.is_dir(),
    reason="RedRunner project or tasks not present",
)


@pytest.fixture(scope="module")
def project(tmp_path_factory):
    root = tmp_path_factory.mktemp("redrunner")
    for path in (BASE / "Assets").rglob("*"):
        if path.is_file() and path.suffix in KEEP:
            out = root / path.relative_to(BASE)
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, out)
    (root / "ProjectSettings").mkdir()
    shutil.copy2(
        BASE / "ProjectSettings/TagManager.asset",
        root / "ProjectSettings/TagManager.asset",
    )
    return root


@pytest.fixture
def faulty(project):
    laid: list[Path] = []

    def apply(task: str) -> cs.ProjectModel:
        overlay = TASKS / task / "workspace"
        for path in overlay.rglob("*"):
            if path.is_file():
                rel = path.relative_to(overlay)
                shutil.copy2(path, project / rel)
                laid.append(rel)
        return cs.ProjectModel(project)

    yield apply
    for rel in laid:
        shutil.copy2(BASE / rel, project / rel)


def _text(project: Path, rel: str) -> str:
    return (project / rel).read_text(encoding="utf-8").replace("\r\n", "\n")


WATER = "Assets/Prefabs/Blocks/Middle_9.prefab"


def test_a_common_line_is_answered_with_the_place_that_differs(faulty, project):
    model = faulty("rr-test-a4-water-trigger")
    text = _text(project, WATER)
    guard = eg.YamlEditGuard()
    args = {
        "file_path": f"/app/{WATER}",
        "old_string": "  m_IsTrigger: 0",
        "new_string": "  m_IsTrigger: 1",
    }
    answer = guard.check(model, WATER, text, args)
    assert answer.startswith("ERROR: old_string matched")
    assert "'Middle_9/Enemy/Water (18)'" in answer and "31 of 31" in answer
    call = json.loads(
        answer.split("To change only this place: Edit ", 1)[1].split("\n", 1)[0]
    )
    assert text.count(call["old_string"]) == 1
    fixed = text.replace(call["old_string"], call["new_string"], 1)
    assert fixed.count("m_IsTrigger: 0") == text.count("m_IsTrigger: 0") - 1
    assert "set replace_all=true" not in answer


def test_replace_all_over_agreeing_places_is_refused_once(faulty, project):
    model = faulty("rr-test-a4-water-trigger")
    text = _text(project, WATER)
    guard = eg.YamlEditGuard()
    args = {
        "file_path": WATER,
        "old_string": "  m_IsTrigger: 0",
        "new_string": "  m_IsTrigger: 1",
        "replace_all": True,
    }
    first = guard.check(model, WATER, text, args)
    assert first.startswith("ERROR: not applied: replace_all would change")
    assert "To change only this place: Edit " in first and "again" not in first
    assert guard.check(model, WATER, text, args) is None  # sent again: it runs
    assert (
        guard.stats["replace_all_refused"] == 1
        and guard.stats["replace_all_repeated"] == 1
    )


def test_replace_all_over_places_that_mostly_differ_runs_with_a_note(faulty, project):
    model = faulty("rr-test-a5-ground-tag")
    rel = "Assets/Prefabs/Blocks/Start.prefab"
    text = _text(project, rel)
    guard = eg.YamlEditGuard()
    args = {
        "file_path": rel,
        "old_string": "m_TagString: Untagged",
        "new_string": "m_TagString: Ground",
        "replace_all": True,
    }
    assert guard.check(model, rel, text, args) is None
    note = guard.before_allowed(model, rel, text, args)
    assert note.startswith(cs.MARK) and "agreed with their peers" in note


def test_a_unique_line_is_left_to_the_edit_tool(faulty, project):
    model = faulty("rr-test-a4-water-trigger")
    text = _text(project, WATER)
    args = {
        "file_path": WATER,
        "old_string": "m_Name: Water (18)",
        "new_string": "m_Name: Water (18)",
    }
    assert eg.YamlEditGuard().check(model, WATER, text, args) is None


def test_fixes_give_the_peers_value_and_the_only_candidate(faulty):
    model = faulty("rr-test-m-chest-water")
    stack = "RedRunner.Collectables.Chest.OnChestOpened () (at Assets/Scripts/RedRunner/Collectables/Chest.cs:168)\n"
    found = cs.check(
        model,
        [
            cs.Failure(
                "T",
                "[Exception] ArgumentException: The Object you want to instantiate is null.",
                stack,
            )
        ],
        fixes=True,
    )
    frame = found[0].text
    assert "Fix (the value 5 of 5 Chest components have)" in frame
    assert (
        "{fileID: 114112487321861638, guid: 9d671a82b72516f4b8a0f1383c9fc34b, type: 3}"
        in frame
    )
    model = faulty("rr-test-a1-groundcheck-ref")
    stack = "RedRunner.Characters.RedCharacter.Awake () (at Assets/Scripts/RedRunner/Characters/RedCharacter.cs:268)\n"
    found = cs.check(
        model,
        [cs.Failure("T", "[Exception] NullReferenceException", stack)],
        fixes=True,
    )
    assert "the only one in Assets/Prefabs/RedRunner.prefab" in found[0].text
    assert (
        '"new_string": "  m_GroundCheck: {fileID: 114717820864580112}"' in found[0].text
    )


def test_a_local_file_id_of_another_prefab_gets_its_guid(faulty, project):
    # Both models wrote "{fileID: 114112487321861638}" (the coin prefab's component) without
    # the guid in a1-chest-coin-ref / m-chest-water.
    model = faulty("rr-test-a1-chest-coin-ref")
    rel = "Assets/Prefabs/Blocks/Middle_14.prefab"
    before = _text(project, rel)
    after = before.replace(
        "  m_CoinRigidbody2D: {fileID: 0}",
        "  m_CoinRigidbody2D: {fileID: 114112487321861638}",
        1,
    )
    plain = cs.edit_check(model, rel, before, after)
    assert (
        "fileID 114112487321861638 is not in this file" in plain and "guid" not in plain
    )
    note = cs.edit_check(model, rel, before, after, fixes=True)
    assert "Assets/Prefabs/Collectables/Coin Rigidbody2D.prefab" in note
    assert (
        "`{fileID: 114112487321861638, guid: 9d671a82b72516f4b8a0f1383c9fc34b, type: 3}`"
        in note
    )


def test_without_the_options_the_findings_are_unchanged(faulty):
    model = faulty("rr-test-a4-water-trigger")
    message = "dead after touching Water 'Water (18)' at (280.32, 0.64) in the block of Middle_9"
    plain = cs.check(model, [cs.Failure("T", message, "")])
    assert "Fix (" not in plain[0].text
    fixed = cs.check(model, [cs.Failure("T", message, "")], fixes=True)
    assert fixed[0].text.startswith(plain[0].text)
    assert (
        "Fix (the value 31 of 31 objects named 'Water...' have): Edit" in fixed[0].text
    )


def test_strict_drops_weak_further_differences():
    obj = cs.Obj("a.prefab", "1", "Saw", "Saw", 1, {})
    strong = cs.Diff("m_IsActive", "0", "1", 4, 4, 2, "x")
    weak = cs.Diff("PathFollower.m_PathDefinition", "none", "local", 22, 27, 3, "y")

    class FakePeers:
        by_stem = {"Saw": [obj]}
        by_class = {}

        def diffs(self, o, guids):
            return [strong, weak]

    model = SimpleNamespace(guids=None)
    failures = [cs.Failure("T", "Saw 'Saw' did not move", "")]
    loose = cs._named_objects(model, failures, lambda: FakePeers())
    strict = cs._named_objects(model, failures, lambda: FakePeers(), strict=True)
    assert "PathFollower" in loose[0].text
    assert "PathFollower" not in strict[0].text


def test_a_failure_first_seen_after_changes_lists_them():
    log = eg.ChangeLog()
    assert (
        log.after_run([("ChestCoins_CanBeCollected", "AnimationEvent has no receiver")])
        == ""
    )
    log.record(
        eg.describe_edit(
            "Assets/Scripts/Chest.cs",
            'a\n\tm_Animator.SetBool ("Open", true);\n}\n',
            '\tm_Animator.SetBool ("Open", true);',
            '\tm_Animator.SetBool ("Open", true);\n\tOnChestOpened ();',
        )
    )
    note = log.after_run(
        [
            (
                "Chests_DropCoins",
                "a chest drops the wrong number of coins\nExpected: 4..5 Actual: 8",
            )
        ]
    )
    assert note.startswith(cs.MARK) and "Chests_DropCoins" in note
    assert "Chest.cs line 2: added `OnChestOpened ();`" in note
    # The same failure again, or new failures without changes: no note.
    assert (
        log.after_run(
            [
                (
                    "Chests_DropCoins",
                    "a chest drops the wrong number of coins\nExpected: 4..5 Actual: 9",
                )
            ]
        )
        == ""
    )
    assert log.after_run([("Other", "boom")]) == ""


def test_a_keypoint_failing_on_another_object_is_not_new():
    def keypoint(name: str) -> str:
        return (
            'KEYPOINT_FAILED {"keypoint":"chest_coin_count","violated":"a chest drops the wrong number of coins",'
            f'"expected":"4..5 coins from the chest Chest \'{name}\' at (92.16, 26.88) in the block of Middle_6"}}'
        )

    log = eg.ChangeLog()
    log.after_run([("Chests_DropCoins", keypoint("Chest Big"))])
    log.record("Chest.cs line 160: added `OnChestOpened ();`")
    assert log.after_run([("Chests_DropCoins", keypoint("Chest Big (2)"))]) == ""
    log.record("Open.anim line 98: edited")
    note = log.after_run(
        [
            ("Chests_DropCoins", keypoint("Chest")),
            ("Coins_CollectedOnce", keypoint("Coin")),
        ]
    )
    assert "Coins_CollectedOnce (a chest drops the wrong number of coins)" in note
    assert "Chests_DropCoins" not in note


def _data(failed: list[dict], total: int) -> dict:
    return {
        "status": "failed" if failed else "succeeded",
        "result": {
            "summary": {
                "total": total,
                "passed": total - len(failed),
                "failed": len(failed),
            },
            "results": failed,
        },
    }


def test_the_toolbox_notes_new_failures_and_all_passing(monkeypatch, project):
    def render(**kw):
        head = f"PlayMode tests: {kw['passed']}/{kw['total']} passed, {kw['failed']} failed."
        if kw["failed"]:
            head += "\n- T: boom\nLikely locations across code and assets (most likely first):\n  1. x"
        return head, []

    monkeypatch.setattr(toolbox_module, "render_test_feedback", render)
    session = SimpleNamespace(workspace=str(project), repo_path="/app")
    box = UnityToolbox(session, feedback="F4", new_failure_note=True, pass_note=True)
    box._get_graph = lambda: None
    box._full_run = True
    first = box._format_feedback_condition(
        "PlayMode",
        _data([{"fullName": "A.T", "state": "Failed", "message": "boom"}], 2),
    )
    assert cs.MARK not in first
    box.note_change("Chest.cs line 160: added `OnChestOpened ();`")
    second = box._format_feedback_condition(
        "PlayMode",
        _data(
            [
                {
                    "fullName": "A.U",
                    "state": "Failed",
                    "message": "wrong number of coins",
                }
            ],
            2,
        ),
    )
    assert second.index("New failure(s)") < second.index("Likely locations")
    assert "OnChestOpened" in second and box.changes.notes == 1
    box.note_change("Chest.cs line 160: removed `OnChestOpened ();`")
    passing = box._format_feedback_condition("PlayMode", _data([], 2))
    assert "All 2 visible tests pass" in passing and box.pass_notes == 1
    box._full_run = False  # a run of named tests: no notes
    assert cs.MARK not in box._format_feedback_condition("PlayMode", _data([], 1))
    off = UnityToolbox(session, feedback="F4")
    off._get_graph = lambda: None
    off._full_run = True
    assert cs.MARK not in off._format_feedback_condition("PlayMode", _data([], 2))


def test_the_pass_note_needs_a_change_after_a_failing_run(monkeypatch, project):
    monkeypatch.setattr(
        toolbox_module,
        "render_test_feedback",
        lambda **kw: (
            f"PlayMode tests: {kw['passed']}/{kw['total']} passed, {kw['failed']} failed.",
            [],
        ),
    )
    session = SimpleNamespace(workspace=str(project), repo_path="/app")
    box = UnityToolbox(session, feedback="F4", pass_note=True)
    box._get_graph = lambda: None
    box._full_run = True
    # A pretest that passes (no failing run before it, no change): no "finish now".
    assert cs.MARK not in box._format_feedback_condition("PlayMode", _data([], 2))
    box._format_feedback_condition(
        "PlayMode",
        _data([{"fullName": "A.T", "state": "Failed", "message": "boom"}], 2),
    )
    # Passing again without a change by the agent: still no note.
    assert cs.MARK not in box._format_feedback_condition("PlayMode", _data([], 2))
    box._format_feedback_condition(
        "PlayMode",
        _data([{"fullName": "A.T", "state": "Failed", "message": "boom"}], 2),
    )
    box.note_change("x.prefab line 3: edited")
    assert "All 2 visible tests pass" in box._format_feedback_condition(
        "PlayMode", _data([], 2)
    )
