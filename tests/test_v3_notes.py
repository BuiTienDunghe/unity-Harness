"""v3 notes (2026-12-13): serialized-value notes and the fixation note. The
value notes run on the real RedRunner project with one dev task's overlay
(a scene override); nothing reaches a model or a Unity Editor."""

from __future__ import annotations

import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from frognano.config import UnityConfig
from frognano.harness.leaf import environment as leaf_environment
from frognano.harness.leaf import tool_runner
from frognano.harness.leaf_unity.code_asset_graph import CodeAssetGraph
from frognano.harness.leaf_unity.environment import ExtendedLeafEnvironment
from frognano.harness.leaf_unity.fixation import FixationWatch
from frognano.harness.leaf_unity.toolbox import UnityToolbox
from frognano.harness.leaf_unity.value_notes import (
    ValueNotes,
    note_for_code_change,
    note_for_prefab,
)

REPO = Path(__file__).resolve().parents[1]
BASE = REPO / "games" / "redrunner" / "Assets"
OVERLAY = REPO / "tasks" / "redrunner" / "rr-dev-a3-max-override" / "workspace" / "Assets"
SCRIPT = "Assets/Scripts/RedRunner/Characters/RedCharacter.cs"
OLD = "\t\t\tm_CurrentRunSpeed = Mathf.SmoothDamp ( m_Speed.x, m_MaxRunSpeed, ref m_CurrentSmoothVelocity, m_RunSmoothTime );"
NEW = "\t\t\tm_CurrentRunSpeed = Mathf.SmoothDamp ( m_Speed.x, m_MaxRunSpeed * 2f, ref m_CurrentSmoothVelocity, m_RunSmoothTime );"

needs_project = pytest.mark.skipif(
    not (BASE.is_dir() and OVERLAY.is_dir()), reason="RedRunner project not checked out"
)


@pytest.fixture(scope="module")
def project(tmp_path_factory):
    root = tmp_path_factory.mktemp("redrunner")
    shutil.copytree(BASE, root / "Assets")
    shutil.copytree(OVERLAY, root / "Assets", dirs_exist_ok=True)
    return root


@pytest.fixture(scope="module")
def graph(project):
    built = CodeAssetGraph(project, open_scene="Assets/Scenes/Play.unity")
    yield built
    built.close()


# --- value notes on the project ------------------------------------------------------


@needs_project
def test_a_code_change_naming_a_serialized_field_lists_its_layers(graph, project):
    note = note_for_code_change(graph, SCRIPT, OLD, NEW)
    assert note and note.startswith("[harness] ")
    assert "RedCharacter.m_MaxRunSpeed (C# initializer: 8f) is set in:" in note
    override = next(line for line in note.splitlines() if line.startswith("  - ") and "scene override" in line)
    assert "Assets/Scenes/Play.unity:" in override and "(prefab value 9)" in override
    # The line given is the override's own propertyPath line, not its document's.
    line = int(override.split("Assets/Scenes/Play.unity:")[1].split()[0])
    text = (project / "Assets/Scenes/Play.unity").read_text(encoding="utf-8").splitlines()
    assert text[line - 1].strip() == "propertyPath: m_MaxRunSpeed"


@needs_project
def test_a_change_naming_no_serialized_field_has_no_note(graph):
    assert note_for_code_change(graph, SCRIPT, "\t\t// a comment", "\t\t// another comment") is None
    assert note_for_code_change(graph, "Assets/Readme.txt", OLD, NEW) is None


@needs_project
def test_a_prefab_with_scene_overrides_lists_them(graph):
    note = note_for_prefab(graph, "Assets/Prefabs/RedRunner.prefab")
    assert note and "Assets/Scenes/Play.unity:" in note and "m_MaxRunSpeed" not in note.splitlines()[0]
    assert "(RedCharacter) = 4.5 (prefab value 9)" in note
    assert note_for_prefab(graph, "Assets/Prefabs/NoSuch.prefab") is None


def test_a_note_is_shown_once():
    notes = ValueNotes()
    assert notes.once("code", "[harness] x") == "[harness] x"
    assert notes.once("code", "[harness] x") is None
    assert notes.once("prefab", None) is None
    assert notes.counts == {"code": 1, "prefab": 0}


# --- value notes inside the environment ------------------------------------------------


def _environment(monkeypatch, workspace, **options):
    def run(self, name, arguments):
        local = dict(arguments)
        local["file_path"] = str(workspace / str(arguments["file_path"]).removeprefix("/app/"))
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
    return ExtendedLeafEnvironment(runtime, toolbox=toolbox, **options)


@needs_project
def test_the_environment_adds_the_note_after_an_edit(monkeypatch, project, tmp_path):
    workspace = tmp_path / "ws"
    shutil.copytree(project / "Assets", workspace / "Assets")
    env = _environment(monkeypatch, workspace, value_notes=True)
    args = {"file_path": f"/app/{SCRIPT}", "old_string": OLD, "new_string": NEW}
    first = env.execute("Edit", args)
    assert first.startswith("Edited ") and "scene override on RedRunner" in first
    back = env.execute("Edit", {**args, "old_string": NEW, "new_string": OLD})
    assert "[harness]" not in back  # the same note is not repeated
    assert env.value_notes.counts["code"] == 1


@needs_project
def test_the_environment_adds_the_note_after_manage_prefabs(monkeypatch, project, tmp_path):
    workspace = tmp_path / "ws"
    shutil.copytree(project / "Assets", workspace / "Assets")
    env = _environment(monkeypatch, workspace, value_notes=True)
    monkeypatch.setattr(env.toolbox, "execute", lambda name, arguments: "Successfully retrieved prefab info.")
    out = env.execute("manage_prefabs", {"action": "get_info", "prefab_path": "Assets/Prefabs/RedRunner.prefab"})
    assert out.startswith("Successfully") and "Scenes override script fields" in out


def test_notes_are_off_by_default(monkeypatch, tmp_path):
    (tmp_path / "Assets").mkdir()
    env = _environment(monkeypatch, tmp_path)
    assert env.value_notes is None and env.fixation is None
    assert UnityConfig().value_notes is False and UnityConfig().fixation_note is False
    config = UnityConfig.from_dict({"enabled": True, "value_notes": True, "fixation_note": True})
    assert config.value_notes and config.fixation_note


# --- fixation note -------------------------------------------------------------------

FAIL = "PlayMode tests: 13/14 passed, 1 failed."
PASS = "PlayMode tests: 14/14 passed, 0 failed."


def _edit(path):
    return ("Edit", {"file_path": path, "old_string": "a", "new_string": "b"}, "Edited x (1 replacement).")


def _test(result):
    return ("run_tests", {"mode": "PlayMode"}, result)


def _play(calls):
    watch = FixationWatch()
    return watch, [watch.record(name, args, obs) for name, args, obs in calls]


def test_three_failing_runs_after_changes_to_one_file_give_one_note():
    x = "/app/Assets/Scripts/RedCharacter.cs"
    watch, notes = _play([_edit(x), _test(FAIL), _edit(x), _test(FAIL), _edit(x), _test(FAIL), _edit(x), _test(FAIL)])
    fired = [n for n in notes if n]
    assert len(fired) == 1 and notes[5] is fired[0]
    assert "The last 3 test runs failed" in fired[0] and x in fired[0]
    assert watch.fired_for == {x}


def test_no_note_when_changes_are_spread_or_a_run_passes():
    a, b = "/app/Assets/A.cs", "/app/Assets/B.cs"
    _, notes = _play([_edit(a), _test(FAIL), _edit(b), _test(FAIL), _edit(a), _edit(b), _test(FAIL)])
    assert not any(notes)
    _, notes = _play([_edit(a), _test(FAIL), _edit(a), _test(PASS), _edit(a), _test(FAIL)])
    assert not any(notes)


def test_reads_and_failed_edits_are_not_changes():
    x = "/app/Assets/X.cs"
    read = ("Read", {"file_path": x}, "1. line")
    failed = ("Edit", {"file_path": x}, "ERROR: old_string was not found")
    _, notes = _play([read, _test(FAIL), failed, _test(FAIL), read, _test(FAIL)])
    assert not any(notes)


# --- M2: manage_prefabs argument repair --------------------------------------------

from frognano.harness.leaf_unity.prefab_fields import (  # noqa: E402
    REPAIR_MARK,
    describe_object,
    serialized_field_hint,
)

PREFAB = "Assets/Prefabs/RedRunner.prefab"


@needs_project
def test_a_component_given_as_target_shows_the_object_holding_it(project):
    out = describe_object(project, PREFAB, "RedCharacter", repair=True)
    assert out.startswith(f"{REPAIR_MARK} 'RedCharacter' is a component, not an object")
    assert "GameObject RedRunner " in out and "m_MaxRunSpeed: 9" in out
    plain = describe_object(project, PREFAB, "RedCharacter")
    assert plain.startswith("No object 'RedCharacter'") and REPAIR_MARK not in plain


@needs_project
def test_a_scene_prefab_instance_shows_its_overrides(project):
    out = describe_object(project, "Assets/Scenes/Play.unity", "RedRunner", repair=True)
    assert out.startswith(REPAIR_MARK) and f"instance of {PREFAB}" in out
    row = next(line for line in out.splitlines() if "m_MaxRunSpeed" in line)
    assert "= 4.5" in row
    line = int(row.split("(line ")[1].split(",")[0])
    text = (project / "Assets/Scenes/Play.unity").read_text(encoding="utf-8").splitlines()
    assert text[line - 1].strip() == "propertyPath: m_MaxRunSpeed"


@needs_project
def test_an_unknown_target_lists_the_objects_and_a_missing_prefab_its_neighbours(project):
    out = describe_object(project, PREFAB, "NoSuchThing", repair=True)
    assert f"{REPAIR_MARK} Objects in this file:" in out and "- RedRunner" in out
    missing = describe_object(project, "Assets/Prefabs/Runner.prefab", "RedRunner", repair=True)
    assert missing.startswith("ERROR: no file") and "- Assets/Prefabs/RedRunner.prefab" in missing


@needs_project
def test_an_unknown_property_gets_the_closest_serialized_field(project):
    hint = serialized_field_hint(project, PREFAB, "RedCharacter", "JumpStrength")
    assert "Closest to 'JumpStrength': m_JumpStrength" in hint
    assert serialized_field_hint(project, PREFAB, "NoSuchComponent", "x") == ""


@needs_project
def test_the_toolbox_counts_repairs(project):
    session = SimpleNamespace(workspace=str(project), repo_path="/app")
    toolbox = UnityToolbox(session, open_scene="Assets/Scenes/Play.unity", tool_repair=True)
    out = toolbox._manage_prefabs({"action": "get_info", "prefab_path": PREFAB, "target": "RedCharacter"})
    assert out.startswith(REPAIR_MARK)
    assert toolbox.repairs == {"component_as_target": 1}
    assert UnityConfig().tool_repair is False
    assert UnityConfig.from_dict({"enabled": True, "tool_repair": True}).tool_repair is True


# --- M4: outline of a large Unity YAML file --------------------------------------------

from frognano.harness.leaf_unity.read_outline import should_outline, yaml_outline  # noqa: E402

CUT = "1. %YAML 1.1\n2. ...\n[truncated 1834567 chars]"


def test_only_a_truncated_whole_file_read_of_yaml_is_outlined():
    scene = {"file_path": "/app/Assets/Scenes/Play.unity"}
    assert should_outline(scene, CUT)
    assert not should_outline({**scene, "offset": 57230, "limit": 20}, CUT)
    assert not should_outline(scene, "1. %YAML 1.1\n2. short file")
    assert not should_outline({"file_path": "/app/Assets/Scripts/A.cs"}, CUT)


@needs_project
def test_the_outline_lists_objects_instances_and_scripts(project):
    out = yaml_outline(project, "Assets/Scenes/Play.unity")
    assert out.startswith("Assets/Scenes/Play.unity: Unity YAML,") and "[harness]" in out
    assert "Managers/Terrain Generator" in out
    assert "RedRunner (instance of Assets/Prefabs/RedRunner.prefab)" in out
    assert "MonoBehaviour (GameManager) on Managers/Game Manager" in out
    assert "missing script" not in out and len(out) < 8000


@needs_project
def test_the_environment_outlines_a_truncated_scene_read(monkeypatch, project, tmp_path):
    workspace = tmp_path / "ws"
    shutil.copytree(project / "Assets", workspace / "Assets")
    env = _environment(monkeypatch, workspace, read_outline=True)
    out = env.execute("Read", {"file_path": "/app/Assets/Scenes/Play.unity"})
    assert out.startswith("Assets/Scenes/Play.unity: Unity YAML,") and env.read_outlines == 1
    ranged = env.execute("Read", {"file_path": "/app/Assets/Scenes/Play.unity", "offset": 1, "limit": 5})
    assert ranged.startswith("Assets/Scenes/Play.unity\n") or "1." in ranged
    assert env.read_outlines == 1


# --- M3b: reminder after untested changes -------------------------------------------

from frognano.harness.leaf_unity.fixation import UntestedChangeReminder  # noqa: E402


def test_three_untested_changes_get_one_reminder_per_streak():
    reminder = UntestedChangeReminder()
    x = "/app/Assets/X.cs"
    out = [reminder.record(*_edit(x)) for _ in range(4)]
    assert out[:2] == [None, None] and "3 changes since the last test run" in out[2] and out[3] is None
    assert reminder.record(*_test(FAIL)) is None
    out = [reminder.record(*_edit(x)) for _ in range(3)]
    assert out[2] and reminder.reminded == 2
    assert reminder.record("Read", {"file_path": x}, "1. a") is None
