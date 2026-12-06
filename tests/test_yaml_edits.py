"""Typed Unity YAML edits used to inject faults (frognano/unity/yaml_edits.py)."""

from __future__ import annotations

import pytest

from frognano.unity import yaml_edits as ye

GUID = "0123456789abcdef0123456789abcdef"

PREFAB = f"""%YAML 1.1
%TAG !u! tag:unity3d.com,2011:
--- !u!1 &100
GameObject:
  m_ObjectHideFlags: 0
  serializedVersion: 6
  m_Component:
  - component: {{fileID: 200}}
  - component: {{fileID: 300}}
  m_Layer: 0
  m_Name: Coin
  m_IsActive: 1
--- !u!61 &200
BoxCollider2D:
  m_ObjectHideFlags: 0
  m_GameObject: {{fileID: 100}}
  m_Enabled: 1
  m_IsTrigger: 1
  m_Size: {{x: 0.4, y: 0.4}}
--- !u!114 &300
MonoBehaviour:
  m_ObjectHideFlags: 0
  m_GameObject: {{fileID: 100}}
  m_Enabled: 1
  m_Script: {{fileID: 11500000, guid: {GUID}, type: 3}}
  m_Collider2D: {{fileID: 200}}
  m_UseOnTriggerEnter2D: 1
"""


def test_documents_and_script_lookup():
    docs = ye.documents(PREFAB)
    assert [(d.file_id, d.type) for d in docs] == [
        ("100", "GameObject"),
        ("200", "BoxCollider2D"),
        ("300", "MonoBehaviour"),
    ]
    coin = ye.script_docs(PREFAB, GUID)
    assert [d.file_id for d in coin] == ["300"]
    assert ye.ref(coin[0], "m_Collider2D") == "200"
    assert ye.object_name(PREFAB, coin[0]) == "Coin"


def test_set_field_reports_the_location():
    coin = ye.script_docs(PREFAB, GUID)[0]
    text, loc = ye.set_field("A.prefab", PREFAB, coin, "m_UseOnTriggerEnter2D", "0")
    assert (
        "m_UseOnTriggerEnter2D: 0" in text and text.count("m_UseOnTriggerEnter2D") == 1
    )
    assert loc.to_dict() == {
        "file": "A.prefab",
        "kind": "asset",
        "file_id": "300",
        "type": "MonoBehaviour",
        "object": "Coin",
        "field": "m_UseOnTriggerEnter2D",
    }
    with pytest.raises(ye.EditError):
        ye.set_field(
            "A.prefab", text, ye.doc_by_id(text, "300"), "m_UseOnTriggerEnter2D", "0"
        )
    with pytest.raises(ye.EditError):
        ye.set_field("A.prefab", PREFAB, coin, "m_Missing", "1")


def test_remove_and_duplicate_component():
    collider = ye.doc_by_id(PREFAB, "200")
    text, loc = ye.remove_component("A.prefab", PREFAB, collider)
    assert "&200" not in text and "{fileID: 200}}\n  - component" not in text
    assert "  - component: {fileID: 300}" in text and loc.type == "BoxCollider2D"
    text, loc = ye.duplicate_component("A.prefab", PREFAB, collider)
    new = loc.extra["added_file_id"]
    assert text.count("BoxCollider2D:") == 2 and f"&{new}\n" in text
    assert f"  - component: {{fileID: 200}}\n  - component: {{fileID: {new}}}\n" in text
    assert [d.file_id for d in ye.documents(text)] == ["100", "200", new, "300"]


def test_set_active_list_item_and_override():
    coin = ye.script_docs(PREFAB, GUID)[0]
    text, loc = ye.set_active("A.prefab", PREFAB, coin, False)
    assert "m_IsActive: 0" in text and loc.type == "GameObject" and loc.file_id == "100"
    settings = """--- !u!114 &11400000
MonoBehaviour:
  m_Name: Generation Settings
  m_MiddleBlocks:
  - {fileID: 1, guid: aa, type: 3}
  - {fileID: 2, guid: bb, type: 3}
  m_EndBlocks: []
"""
    text, loc = ye.remove_list_item("S.asset", settings, "m_MiddleBlocks", 1)
    assert "guid: bb" not in text and "guid: aa" in text
    assert loc.extra["removed_item"] == "{fileID: 2, guid: bb, type: 3}"
    with pytest.raises(ye.EditError):
        ye.remove_list_item("S.asset", settings, "m_MiddleBlocks", 5)
    scene = """--- !u!1001 &500
PrefabInstance:
  m_Modification:
    m_TransformParent: {fileID: 0}
    m_Modifications:
    - target: {fileID: 4, guid: cc, type: 3}
      propertyPath: m_RootOrder
      value: 2
      objectReference: {fileID: 0}
  m_SourcePrefab: {fileID: 100100000, guid: cc, type: 3}
"""
    text, loc = ye.add_prefab_override(
        "P.unity", scene, "114", "cc", "m_JumpStrength", "7"
    )
    assert "propertyPath: m_JumpStrength\n      value: 7\n" in text
    assert loc.field == "m_JumpStrength" and loc.extra["target_file_id"] == "114"


def test_replace_text_must_match_once():
    text, loc = ye.replace_text("A.cs", "a++; b++;", "a++;", "a += 2;", symbol="A.F")
    assert text == "a += 2; b++;" and loc.to_dict() == {
        "file": "A.cs",
        "kind": "code",
        "symbol": "A.F",
    }
    with pytest.raises(ye.EditError):
        ye.replace_text("A.cs", "x x", "x", "y")


def test_set_field_replaces_a_wrapped_flow_value_whole():
    doc_text = """--- !u!1 &100
GameObject:
  m_Name: Chest
--- !u!114 &300
MonoBehaviour:
  m_GameObject: {fileID: 100}
  m_CoinRigidbody2D: {fileID: 114000, guid: 0123456789abcdef0123456789abcdef,
    type: 3}
  m_SpawnPoint: {fileID: 4000}
"""
    doc = ye.documents(doc_text)[1]
    text, _ = ye.set_field(
        "A.prefab", doc_text, doc, "m_CoinRigidbody2D", "{fileID: 0}"
    )
    assert "  m_CoinRigidbody2D: {fileID: 0}\n  m_SpawnPoint: {fileID: 4000}\n" in text
    assert "type: 3}" not in text
