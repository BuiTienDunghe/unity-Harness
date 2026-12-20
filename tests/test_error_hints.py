"""v4 P2 repair hints for failed manage_* calls (frognano/harness/leaf_unity/error_hints.py).

Uses the RedRunner project under games/redrunner as it is shipped (no Unity)."""

import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from frognano.harness.leaf_unity import error_hints as eh
from frognano.harness.leaf_unity.prefab_fields import REPAIR_MARK, GuidIndex
from frognano.harness.leaf_unity.toolbox import UnityToolbox

PROJECT = Path(__file__).resolve().parents[1] / "games" / "redrunner"
MIDDLE_5 = "Assets/Prefabs/Blocks/Middle_5.prefab"
SAW = "Saw Semicircular Right (1)"

pytestmark = pytest.mark.skipif(
    not (PROJECT / MIDDLE_5).is_file(), reason="RedRunner project not present"
)


@pytest.fixture(scope="module")
def index():
    return eh.ObjectIndex(PROJECT)


@pytest.fixture(scope="module")
def guids():
    return GuidIndex(PROJECT)


def hint(tool, arguments, observation, index, guids, project=PROJECT):
    return eh.hint_for(
        tool, arguments, observation, project, index, guids, "Assets/Scenes/Play.unity"
    )


def test_an_object_of_a_block_prefab_is_found_where_it_is_saved(index, guids):
    places = index.find(SAW)
    assert any(p.file == MIDDLE_5 and p.path == f"Middle_5/Enemy/{SAW}" for p in places)
    assert index.find(f"Middle_5/Enemy/{SAW}") and index.find(f"Enemy/{SAW}")
    kind, text = hint(
        "manage_components",
        {"action": "set_property", "target": SAW},
        f"ERROR: Target GameObject ('{SAW}') not found using method 'by_name'.",
        index,
        guids,
    )
    assert kind == "not_in_scene" and text.startswith("\n" + REPAIR_MARK)
    assert (
        MIDDLE_5 in text
        and f"target='Enemy/{SAW}'" in text
        and "modify_contents" in text
    )


def test_a_reference_field_shows_its_line_target_and_candidates(index, guids):
    kind, text = hint(
        "manage_prefabs",
        {"action": "modify_contents", "prefab_path": MIDDLE_5, "target": SAW},
        "ERROR: Failed to set component properties (no changes saved): Saw.m_Collider2D: "
        "Failed to convert value for serialized field 'm_Collider2D' to type 'Collider2D'.",
        index,
        guids,
    )
    assert kind == "reference_value"
    assert "line 822: `m_Collider2D: {fileID: 60264421497177158}`" in text
    assert f"-> PolygonCollider2D on Middle_5/Enemy/{SAW}" in text
    assert "fileID 60264421497177158: PolygonCollider2D" in text
    assert "manage_prefabs cannot set such a reference inside a prefab" in text


def test_a_reference_to_a_deleted_component_is_called_missing(tmp_path, guids):
    project = tmp_path / "p"
    (project / "Assets" / "Prefabs" / "Blocks").mkdir(parents=True)
    text = (PROJECT / MIDDLE_5).read_text(encoding="utf-8")
    start = text.index("--- !u!60 &60264421497177158")
    end = text.index("--- !u!", start + 10)
    text = text[:start] + text[end:]
    text = text.replace("  - component: {fileID: 60264421497177158}\n", "")
    (project / MIDDLE_5).write_text(text, encoding="utf-8")
    kind, out = eh.hint_for(
        "manage_prefabs",
        {"prefab_path": MIDDLE_5, "target": SAW},
        "Saw.m_Collider2D: Failed to convert value for serialized field 'm_Collider2D' to type 'Collider2D'.",
        project,
        eh.ObjectIndex(project),
        guids,
    )
    assert kind == "reference_value"
    assert "not in this file (a missing component)" in out
    assert f"Middle_5/Enemy/{SAW} has no Collider2D component" in out
    assert "components_to_add" in out


def test_an_asset_reference_gets_the_path_shape_and_its_assets(index, guids):
    kind, text = hint(
        "manage_components",
        {
            "action": "set_property",
            "component_type": "DefaultTerrainGenerator",
            "property": "m_Settings",
        },
        "ERROR: Some properties failed to set on 'DefaultTerrainGenerator'.\n"
        "- Failed to convert value for serialized field 'm_Settings' to type 'TerrainGenerationSettings'.",
        index,
        guids,
    )
    assert kind == "asset_reference"
    assert (
        '{"path": "Assets/<file>"}' in text
        and "Assets/Generation Settings.asset" in text
    )
    assert "an empty value or a fileID number is not converted" in text


def test_a_display_label_or_object_path_as_type_gets_the_real_names(index, guids):
    kind, text = hint(
        "manage_prefabs",
        {
            "prefab_path": "Assets/Prefabs/Blocks/Middle.prefab",
            "target": "Middle/Enemy/Spike Up",
            "component_properties": {"MonoBehaviour (Spike)": {"m_Collider2D": "1"}},
        },
        "ERROR: Failed to set component properties (no changes saved): MonoBehaviour (Spike): type not found "
        "— Type 'MonoBehaviour (Spike)' not found in loaded runtime assemblies.",
        index,
        guids,
    )
    assert kind == "type_name" and "use 'Spike'" in text
    assert "Components of Middle/Enemy/Spike Up:" in text and "Spike" in text
    assert "m_IsActive" not in text  # only when the call asked for the active flag
    _, text = hint(
        "manage_prefabs",
        {
            "prefab_path": MIDDLE_5,
            "target": SAW,
            "component_properties": {SAW: {"activeSelf": 1}},
        },
        f"ERROR: ... Type '{SAW}' not found in loaded runtime assemblies.",
        index,
        guids,
    )
    assert "m_IsActive on its GameObject entry" in text


def test_a_component_given_as_target_names_its_objects(index, guids):
    kind, text = hint(
        "manage_prefabs",
        {
            "prefab_path": "Assets/Prefabs/Enemies/Spike Up.prefab",
            "target": "Rigidbody2D",
        },
        "ERROR: Target 'Rigidbody2D' not found in prefab 'Assets/Prefabs/Enemies/Spike Up.prefab'.",
        index,
        guids,
    )
    assert (
        kind == "target_missing"
        and "is a component, not an object" in text
        and "Spike Up" in text
    )


def test_a_missing_prefab_points_to_the_scene_object_and_script(index, guids):
    kind, text = hint(
        "manage_prefabs",
        {
            "action": "get_info",
            "prefab_path": "Assets/Prefabs/Managers/TerrainGenerator.prefab",
        },
        "ERROR: No prefab asset found at path 'Assets/Prefabs/Managers/TerrainGenerator.prefab'.",
        index,
        guids,
    )
    assert kind == "missing_file"
    assert "Assets/Scenes/Play.unity (Managers/Terrain Generator" in text


def test_argument_shape_value_format_and_csharp_property(index, guids):
    kind, text = hint(
        "manage_prefabs",
        {"prefab_path": MIDDLE_5},
        "1 validation error for call[manage_prefabs]\ncomponent_properties.m_Collider2D\n  Input should be a valid dictionary",
        index,
        guids,
    )
    assert kind == "arguments" and '{"<ComponentType>": {"<field>": <value>}}' in text
    kind, _ = hint(
        "manage_components",
        {},
        "ERROR: Some properties failed to set on 'GroundCheck'.\n- Failed to set serialized field 'm_RayDistance': "
        "Could not convert string to double: 5f.",
        index,
        guids,
    )
    assert kind == "value_format"
    kind, text = hint(
        "manage_components",
        {"component_type": "RedRunner.Characters.RedCharacter", "property": "IsDead"},
        "ERROR: Some properties failed to set on 'RedRunner.Characters.RedCharacter'.\n"
        "- Failed to set property 'IsDead': Error converting value \"false\" to type 'Property`1[System.Boolean]'.",
        index,
        guids,
    )
    assert (
        kind == "property_value"
        and "C# property of RedCharacter" in text
        and "m_RunSpeed" in text
    )


def test_the_toolbox_adds_a_hint_only_when_asked_and_not_twice(tmp_path):
    session = SimpleNamespace(workspace=str(PROJECT))
    observation = (
        f"ERROR: Target GameObject ('{SAW}') not found using method 'by_name'."
    )
    off = UnityToolbox(session, open_scene="Assets/Scenes/Play.unity")
    assert off._error_hint("manage_components", {}, observation) == ""
    on = UnityToolbox(session, open_scene="Assets/Scenes/Play.unity", error_hints=True)
    assert MIDDLE_5 in on._error_hint("manage_components", {}, observation)
    assert on.hints == {"not_in_scene": 1}
    assert (
        on._error_hint(
            "manage_components", {}, observation + f"\n{REPAIR_MARK} v3 hint"
        )
        == ""
    )
    assert on._error_hint("manage_components", {}, "OK") == ""
