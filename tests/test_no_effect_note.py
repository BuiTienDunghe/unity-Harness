"""unity.no_effect_note: assets the game does not use, input names it does not declare."""

from pathlib import Path
from types import SimpleNamespace

from frognano.config import UnityConfig
from frognano.harness.leaf_unity.environment import ExtendedLeafEnvironment
from frognano.harness.leaf_unity.no_effect import NoEffectNote

GAME = Path(__file__).resolve().parents[1] / "games" / "redrunner"
SAW, SPIKE, BLOCK, OLD, SCENE, LOADED, PICTURE, PLAIN = (c * 32 for c in "12345678")


def _asset(root: Path, rel: str, guid: str, *uses: str, extra: str = "") -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("%YAML 1.1\n" + "".join(f"  ref: {{fileID: 1, guid: {u}}}\n" for u in uses) + extra)
    path.with_name(path.name + ".meta").write_text(f"fileFormatVersion: 2\nguid: {guid}\n")
    return path


def _script(guid: str) -> str:
    return f"  m_Script: {{fileID: 11500000, guid: {guid}, type: 3}}\n"


def _project(root: Path) -> Path:
    (root / "ProjectSettings").mkdir(parents=True)
    (root / "ProjectSettings/EditorBuildSettings.asset").write_text(
        "%YAML 1.1\n  m_Scenes:\n  - enabled: 1\n    path: Assets/Main.unity\n"
    )
    (root / "ProjectSettings/InputManager.asset").write_text(
        "%YAML 1.1\n  m_Axes:\n  - serializedVersion: 3\n    m_Name: Jump\n"
    )
    _asset(root, "Assets/Saw.cs", SAW)
    _asset(root, "Assets/Main.unity", SCENE, BLOCK)
    _asset(root, "Assets/Block.prefab", BLOCK, extra=_script(SAW) * 2)
    _asset(root, "Assets/Old/Saw.prefab", OLD, extra=_script(SAW))
    _asset(root, "Assets/Resources/Late.prefab", LOADED, SPIKE)
    _asset(root, "Assets/Spike.prefab", SPIKE)
    _asset(root, "Assets/Old/Plain.prefab", PLAIN)
    return root


def test_flag_is_off_by_default():
    assert not UnityConfig.from_dict({}).no_effect_note
    assert UnityConfig.from_dict({"no_effect_note": True}).no_effect_note


def test_unused_asset_says_where_the_game_has_it(tmp_path):
    root = _project(tmp_path)
    notes = NoEffectNote(root)
    look = notes.asset_note(root / "Assets/Old/Saw.prefab", edited=False)
    assert "No scene of the game uses Assets/Old/Saw.prefab" in look
    assert "script Saw 2 times: Assets/Block.prefab (2)" in look
    assert notes.asset_note(root / "Assets/Old/Saw.prefab", edited=False) == ""  # once
    assert "Assets/Block.prefab (2)" in notes.asset_note(root / "Assets/Old/Saw.prefab", edited=True)
    plain = notes.asset_note(root / "Assets/Old/Plain.prefab", edited=True)
    assert "No scene" in plain and "times" not in plain


def test_used_or_loadable_assets_and_code_get_no_note(tmp_path):
    root = _project(tmp_path)
    notes = NoEffectNote(root)
    for rel in ("Main.unity", "Block.prefab", "Resources/Late.prefab", "Spike.prefab", "Saw.cs"):
        assert notes.asset_note(root / "Assets" / rel, edited=True) == "", rel


def test_an_asset_put_to_use_gets_no_note_any_more(tmp_path):
    root = _project(tmp_path)
    notes = NoEffectNote(root)
    old = root / "Assets/Old/Saw.prefab"
    assert notes.asset_note(old, edited=True)
    _asset(root, "Assets/Block.prefab", BLOCK, OLD, extra=_script(SAW) + "# now longer\n")
    import os
    os.utime(root / "Assets/Block.prefab", (1, 1))
    assert notes.asset_note(old, edited=True) == ""


def test_no_scene_or_a_binary_scene_gives_no_note(tmp_path):
    root = _project(tmp_path)
    (root / "Assets/Main.unity").write_bytes(b"\x00\x01binary")
    assert NoEffectNote(root).asset_note(root / "Assets/Old/Saw.prefab", edited=True) == ""
    (root / "ProjectSettings/EditorBuildSettings.asset").unlink()
    assert NoEffectNote(root).asset_note(root / "Assets/Old/Saw.prefab", edited=True) == ""


def test_input_names(tmp_path):
    root = _project(tmp_path)
    notes = NoEffectNote(root)
    call = 'if (CrossPlatformInputManager.GetButtonDown ( "R" )) Reset();'
    assert '"R" is not a button' in notes.input_note("", call)
    assert notes.input_note(call, call + "\nint x;") == ""  # was there before the edit
    assert notes.input_note("", 'Input.GetButton("Jump")') == ""
    assert notes.input_note("", "Input.GetKeyDown(KeyCode.R)") == ""
    assert notes.input_note("", "// " + call) == ""
    (root / "Assets/Touch.cs").write_text('new CrossPlatformInputManager.VirtualButton("R");')
    assert notes.input_note("", call) == ""


def test_red_runner_finds_the_saws_in_the_blocks():
    notes = NoEffectNote(GAME)
    note = notes.asset_note(GAME / "Assets/Prefabs/Enemies/Saw.prefab", edited=True)
    assert "script Saw 37 times" in note and "Middle_10.prefab (6)" in note
    for rel in ("Assets/Prefabs/RedRunner.prefab", "Assets/Scenes/Play.unity"):
        assert (GAME / rel).is_file()
        assert notes.asset_note(GAME / rel, edited=True) == ""


def _env(root: Path, flag: bool, answer: str) -> ExtendedLeafEnvironment:
    class Env(ExtendedLeafEnvironment):
        def _execute_unity(self, name, arguments):
            if name == "Edit" and arguments["file_path"].endswith(".cs"):
                (root / "Assets/Saw.cs").write_text('Input.GetButton("R");')
            return answer

    env = object.__new__(Env)
    toolbox = SimpleNamespace(session=SimpleNamespace(workspace=str(root)), names=())
    runtime = SimpleNamespace(task={"repo_path": "/app"})
    try:
        env.__init__(runtime, toolbox=toolbox, no_effect_note=flag)
    except Exception:  # the upstream constructor needs a real runtime
        pass
    env.runtime = runtime
    return env


def test_environment_adds_the_note_before_the_turns_left_line(tmp_path):
    root = _project(tmp_path)
    edit = {"file_path": "/app/Assets/Old/Saw.prefab"}
    done = "Edited Assets/Old/Saw.prefab (1 replacement).\n[5 turns left]"
    assert _env(root, False, done).execute("Edit", edit) == done
    env = _env(root, True, done)
    out = env.execute("Edit", edit)
    assert "No scene of the game uses" in out and out.splitlines()[-1] == "[5 turns left]"
    assert '"R" is not a button' in env.execute("Edit", {"file_path": "/app/Assets/Saw.cs"})
    failed = "ValueError: old_string was not found"
    assert _env(root, True, failed).execute("Edit", edit) == failed
    look = {"action": "get_info", "prefab_path": "Assets/Old/Saw.prefab"}
    env = _env(root, True, "Successfully retrieved prefab info.")
    assert "No scene of the game uses" in env.execute("manage_prefabs", look)
    assert env.no_effect.stats["unused_asset"] == 1
