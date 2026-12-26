"""unity.locate_answers: where a thing is, when a tool finds nothing or too much."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from frognano.config import UnityConfig
from frognano.harness.leaf_unity import locate
from frognano.harness.leaf_unity.no_effect import NoEffectNote
from frognano.harness.leaf_unity.toolbox import UnityToolbox

GAME = Path(__file__).resolve().parents[1] / "games" / "redrunner"
RUNNER = "Assets/Prefabs/RedRunner.prefab"


@pytest.fixture(scope="module")
def where():
    return locate.Locator(GAME)


def test_flag_is_off_by_default():
    assert not UnityConfig.from_dict({}).locate_answers
    assert UnityConfig.from_dict({"locate_answers": True}).locate_answers


def test_objects_of_the_levels_are_found_in_files_the_game_uses(where):
    saw = where.where("Saw", "by_component")
    assert "37 objects with component Saw (script Assets/Scripts/RedRunner/Enemies/Saw.cs" in saw
    assert "Middle_10.prefab (6)" in saw and "Prefabs/Enemies/" not in saw
    assert "37 objects with component Saw" in where.where("saw", "by_name")
    one = where.where("Coin (65)", "by_name")
    assert "1 object named 'Coin (65)'" in one and "Middle_11.prefab" in one
    assert "RedRunner" in where.where("Runner", "by_name")
    assert where.where("*", "by_name") == "" and where.where("Qqqzzz", "by_name") == ""


def test_paths(where):
    note = where.missing_path("/app/Assets/Scripts/RedRunner/UI/UIManager.cs")
    assert "Assets/Scripts/RedRunner/UIManager.cs" in note
    assert "Saw.cs" in where.missing_glob("**/*saw*")
    assert where.missing_glob("**/*.xyz") == "" and where.missing_path("nothing-like-it.q") == ""


def test_ambiguous_edit_names_the_objects(where):
    text = (GAME / RUNNER).read_text("utf-8")
    note = where.ambiguous(RUNNER, text, "m_GravityScale: 1")
    assert "Rigidbody2D of RedRunner/Body/Left Arm" in note
    note = where.ambiguous(RUNNER, text, "     m_GravityScale: 1\n")  # other whitespace
    assert "Rigidbody2D of RedRunner/Right Foot" in note
    wrong = text.replace("m_GravityScale: 1.5", "m_GravityScale: 4")
    assert "4, Rigidbody2D of RedRunner\n" in where.ambiguous(RUNNER, wrong, "m_GravityScale: 1")
    assert where.ambiguous(RUNNER, text, "no such text") == ""


def test_an_edit_says_what_it_changed(where):
    text = (GAME / RUNNER).read_text("utf-8")
    after = text.replace("m_GravityScale: 1\n", "m_GravityScale: 2\n", 1)
    assert "This edit changed: Rigidbody2D of RedRunner/" in where.edited(text, after)
    assert where.edited(text, text) == ""


@pytest.mark.parametrize(
    "value, want",
    [
        ("{r: 1, g: 0, b: 0, a: 1}", {"r": 1.0, "g": 0.0, "b": 0.0, "a": 1.0}),
        ('{"x": 1.5, "y": -2}', {"x": 1.5, "y": -2.0}),
        ("Red", "Red"),
        ("1.5", "1.5"),
        (3, 3),
        ("{fileID: 0}", "{fileID: 0}"),
    ],
)
def test_as_object(value, want):
    assert locate.as_object(value) == want


def test_colour_names():
    names = {(1, 0, 0): "red", (0, 0, 0): "black", (1, 0.5, 0.1): "orange", (1, 1, 1): "white",
             (0.3, 0.99, 0.96): "turquoise"}
    for rgb, name in names.items():
        assert locate.colour_name(dict(zip("rgb", rgb))) == name
    assert "0 to 1" in locate.colour_name({"r": 255, "g": 0, "b": 0})


class _Session:
    """An Editor that sets colours only as MCP for Unity does: public name, value as object."""

    repo_path = "/app"

    def __init__(self):
        self.workspace, self.calls = str(GAME), []

    def read(self, uri, *, timeout):
        return "{}"

    def call(self, name, arguments, *, timeout):
        self.calls.append((name, arguments))
        if name == "find_gameobjects":
            return json.dumps({"success": True, "data": {"instanceIDs": []}})
        fields = (arguments.get("component_properties") or {}).get("SpriteRenderer") or {}
        if "m_Color" in fields:
            return json.dumps({"success": False, "error": "Failed to set component properties (no "
                "changes saved): SpriteRenderer.m_Color: Unsupported SerializedPropertyType: Color "
                "at 'm_Color'."})
        return json.dumps({"success": True, "message": "Prefab modified and saved successfully."})


def _toolbox(flag):
    box = UnityToolbox(_Session(), open_scene="Assets/Scenes/Play.unity", locate_answers=flag)
    box._sync = lambda: None
    return box


def test_a_refused_colour_is_sent_in_the_accepted_form():
    call = {
        "action": "modify_contents", "prefab_path": "Assets/Prefabs/Blocks/Middle_10.prefab",
        "target": "Saw with circle",
        "component_properties": {"SpriteRenderer": {"m_Color": "{r: 1, g: 0, b: 0, a: 1}"}},
    }
    off = _toolbox(False)
    assert off.execute("manage_prefabs", call).startswith("ERROR")
    assert len([c for c in off.session.calls if c[0] == "manage_prefabs"]) == 1
    on = _toolbox(True)
    out = on.execute("manage_prefabs", call)
    assert not out.startswith("ERROR") and "color is now red" in out and "Sent with" in out
    sent = [a for n, a in on.session.calls if n == "manage_prefabs"][-1]
    assert sent["component_properties"]["SpriteRenderer"]["color"]["r"] == 1.0


def test_find_gameobjects_answers_only_with_the_flag():
    ask = {"search_term": "Saw", "search_method": "by_component"}
    plain = _toolbox(False).execute("find_gameobjects", ask)
    assert plain == "No GameObject found for 'Saw' (by_component) in the open scene."
    assert "37 objects" in _toolbox(True).execute("find_gameobjects", ask)


def test_component_below_the_target(where):
    error = "ERROR: Failed: SpriteRenderer: not found on 'Saw Semicircular Right (4)'"
    note = where.children_with("Assets/Prefabs/Blocks/Middle_4.prefab", error)
    assert "Saw Semicircular Right (4)/Saw Image" in note


def test_a_background_colour_that_is_never_drawn():
    notes = NoEffectNote(GAME)
    scene = (GAME / "Assets/Scenes/Play.unity").read_text("utf-8")
    main = "m_BackGroundColor: {r: 0.30588236, g: 0.99215686, b: 0.9647059, a: 0}"
    far = "m_BackGroundColor: {r: 0.36862743, g: 0.9450981, b: 0.92549026, a: 0}"
    assert main in scene and far in scene
    orange = "m_BackGroundColor: {r: 1, g: 0.5, b: 0.1, a: 0}"
    note = notes.camera_note(scene, scene.replace(main, orange))
    assert "of 'Main Camera'" in note and "'Parallax Camera Far'" in note
    assert notes.camera_note(scene, scene.replace(far, orange)) == ""


def test_environment_adds_the_answers(tmp_path):
    from frognano.harness.leaf_unity.environment import ExtendedLeafEnvironment

    class Env(ExtendedLeafEnvironment):
        def _execute_unity(self, name, arguments):
            return "FileNotFoundError: [Errno 2] No such file or directory\n[3 turns left]"

    env = object.__new__(Env)
    box = _toolbox(True)
    runtime = SimpleNamespace(task={"repo_path": "/app"})
    try:
        env.__init__(runtime, toolbox=box)
    except Exception:  # the upstream constructor needs a real runtime
        pass
    env.runtime = runtime
    out = env.execute("Read", {"file_path": "/app/Assets/Scripts/UIManager.cs"})
    assert "Assets/Scripts/RedRunner/UIManager.cs" in out and out.endswith("[3 turns left]")
