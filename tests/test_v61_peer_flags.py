"""v61-peer flags: unity.referenced_duplicate_filter, unity.peer_component_template."""

from pathlib import Path

import pytest

from frognano.config import UnityConfig
from frognano.harness.leaf_unity import consistency as cs
from frognano.harness.leaf_unity import peer_flags, peer_template
from frognano.harness.leaf_unity.code_asset_graph import CodeAssetGraph


@pytest.fixture(autouse=True)
def _reset_flags():
    peer_flags.reset()
    yield
    peer_flags.reset()


class _On:
    referenced_duplicate_filter = True
    peer_component_template = True
    compensation_note = False


def test_flags_default_off_and_parse():
    off = UnityConfig.from_dict({})
    assert not (
        off.referenced_duplicate_filter or off.peer_component_template or off.compensation_note
    )
    on = UnityConfig.from_dict(
        {"referenced_duplicate_filter": True, "peer_component_template": True}
    )
    assert on.referenced_duplicate_filter and on.peer_component_template
    peer_flags.configure(off)
    assert not any(peer_flags.enabled(n) for n in peer_flags.NAMES)
    peer_flags.configure(on)
    assert peer_flags.enabled("referenced_duplicate_filter")
    assert peer_flags.enabled("peer_component_template")
    assert not peer_flags.enabled("compensation_note")


# --- referenced_duplicate_filter ------------------------------------------------------

_GUID = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"


def _coin(go: int, name: str, refs: tuple[bool, bool]) -> str:
    """A coin with two BoxCollider2D; `refs` says which of them a Coin field points to."""
    c1, c2, mb = go + 1, go + 2, go + 3
    fields = ""
    if refs[0]:
        fields += f"  m_Collider2D: {{fileID: {c1}}}\n"
    if refs[1]:
        fields += f"  m_SecondCollider2D: {{fileID: {c2}}}\n"
    return (
        f"--- !u!1 &{go}\nGameObject:\n  m_Component:\n"
        f"  - component: {{fileID: {c1}}}\n  - component: {{fileID: {c2}}}\n"
        f"  - component: {{fileID: {mb}}}\n"
        f"  m_Layer: 0\n  m_Name: {name}\n  m_TagString: Untagged\n  m_IsActive: 1\n"
        f"--- !u!61 &{c1}\nBoxCollider2D:\n  m_GameObject: {{fileID: {go}}}\n"
        "  m_IsTrigger: 1\n  m_Size: {x: 1, y: 1}\n"
        f"--- !u!61 &{c2}\nBoxCollider2D:\n  m_GameObject: {{fileID: {go}}}\n"
        "  m_IsTrigger: 0\n  m_Size: {x: 2, y: 1}\n"
        f"--- !u!114 &{mb}\nMonoBehaviour:\n  m_GameObject: {{fileID: {go}}}\n"
        f"  m_Script: {{fileID: 11500000, guid: {_GUID}, type: 3}}\n" + fields
    )


def _project(tmp_path: Path, text: str) -> Path:
    assets = tmp_path / "Assets"
    (assets / "Prefabs").mkdir(parents=True)
    (assets / "Scripts").mkdir()
    (assets / "Scripts" / "Coin.cs").write_text(
        "using UnityEngine;\npublic class Coin : MonoBehaviour { public Collider2D m_Collider2D; }\n"
    )
    (assets / "Scripts" / "Coin.cs.meta").write_text(f"fileFormatVersion: 2\nguid: {_GUID}\n")
    (assets / "Prefabs" / "Coins.prefab").write_text("%YAML 1.1\n" + text)
    return tmp_path


def _dup(graph) -> list[str]:
    return sorted(
        n.object_name
        for n in graph.nodes.values()
        if n.subkind == "game_object" and "duplicate" in (n.anomaly_why or "")
    )


def test_referenced_second_collider_is_not_a_duplicate(tmp_path):
    text = _coin(1000, "Coin Rigidbody2D", (True, True))  # both referenced: by design
    text += _coin(2000, "Coin (39)", (True, False))  # an extra unreferenced collider
    project = _project(tmp_path, text)
    off = CodeAssetGraph(project, shared_anomalies=True, anomaly_peer_filter=True)
    on = CodeAssetGraph(
        project, shared_anomalies=True, anomaly_peer_filter=True, referenced_duplicate_filter=True
    )
    assert _dup(off) == ["Coin (39)", "Coin Rigidbody2D"]
    assert _dup(on) == ["Coin (39)"]


def test_referenced_filter_reads_the_episode_flag(tmp_path):
    project = _project(tmp_path, _coin(1000, "Coin Rigidbody2D", (True, True)))
    assert _dup(CodeAssetGraph(project)) == ["Coin Rigidbody2D"]
    peer_flags.configure(_On)
    assert _dup(CodeAssetGraph(project)) == []


def test_referenced_filter_off_gives_the_same_ranking(tmp_path):
    from frognano.harness.leaf_unity.code_asset_graph import CounterexampleInput

    text = _coin(1000, "Coin Rigidbody2D", (True, True)) + _coin(2000, "Coin (3)", (True, False))
    project = _project(tmp_path, text)
    ce = [CounterexampleInput(test_name="Coins", violated="coin not collected", raw_message="coin")]
    base = CodeAssetGraph(project, shared_anomalies=True)
    off = CodeAssetGraph(project, shared_anomalies=True, referenced_duplicate_filter=False)
    a = [loc.to_dict() for loc in base.localize(ce, scope="all", k=10)]
    b = [loc.to_dict() for loc in off.localize(ce, scope="all", k=10)]
    assert a == b


# --- peer_component_template ------------------------------------------------------------

_MACE = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"


def _poly(points: list[tuple[float, float]]) -> str:
    rows = "".join(
        ("    - - " if i == 0 else "      - ") + f"{{x: {x}, y: {y}}}\n"
        for i, (x, y) in enumerate(points)
    )
    return (
        "  m_ObjectHideFlags: 0\n  m_IncludeLayers:\n    serializedVersion: 2\n    m_Bits: 0\n"
        "  m_IsTrigger: 0\n  m_Offset: {x: 0, y: 0}\n  m_Points:\n    m_Paths:\n" + rows
    )


def _mace(go: int, name: str, shape: list[tuple[float, float]] | None, ref: int | None = None) -> str:
    col, mb = go + 1, go + 2
    comps = [mb] + ([col] if shape is not None else [])
    text = (
        f"--- !u!1 &{go}\nGameObject:\n  m_Component:\n"
        + "".join(f"  - component: {{fileID: {c}}}\n" for c in comps)
        + f"  m_Layer: 0\n  m_Name: {name}\n  m_TagString: Untagged\n  m_IsActive: 1\n"
        f"--- !u!114 &{mb}\nMonoBehaviour:\n  m_GameObject: {{fileID: {go}}}\n"
        f"  m_Script: {{fileID: 11500000, guid: {_MACE}, type: 3}}\n"
        f"  m_Collider2D: {{fileID: {ref if ref is not None else col}}}\n"
    )
    if shape is not None:
        text += (
            f"--- !u!60 &{col}\nPolygonCollider2D:\n  m_GameObject: {{fileID: {go}}}\n"
            + _poly(shape)
        )
    return text


_SMALL = [(1.2, -0.5), (1.2, 0.6), (-1.2, 0.6), (-1.2, -0.5)]
_BIG = [(2.4, -1.1), (2.4, 1.2), (-2.4, 1.2), (-2.4, -1.1), (0.0, -2.4)]


def _mace_project(tmp_path: Path) -> Path:
    assets = tmp_path / "Assets"
    (assets / "Prefabs").mkdir(parents=True)
    (assets / "Scripts").mkdir()
    (assets / "Scripts" / "Mace.cs").write_text(
        "using UnityEngine;\npublic class Mace : MonoBehaviour { public Collider2D m_Collider2D; }\n"
    )
    (assets / "Scripts" / "Mace.cs.meta").write_text(f"fileFormatVersion: 2\nguid: {_MACE}\n")
    for i in range(3):
        (assets / "Prefabs" / f"Big{i}.prefab").write_text(
            "%YAML 1.1\n" + _mace(1000, "Mace", _BIG)
        )
    (assets / "Prefabs" / "Small.prefab").write_text(
        "%YAML 1.1\n" + _mace(1000, "Mace 256", _SMALL)
    )
    # the broken one: its collider is gone and the reference dangles
    (assets / "Prefabs" / "Level.prefab").write_text(
        "%YAML 1.1\n" + _mace(5000, "Mace 256", None, ref=777)
    )
    return tmp_path


def test_template_copies_the_same_named_peer(tmp_path):
    project = _mace_project(tmp_path)
    off = cs.render(cs.check(cs.ProjectModel(project), []))
    assert "points to fileID 777" in off and "Re-adding" not in off
    peer_flags.configure(_On)
    on = cs.render(cs.check(cs.ProjectModel(project), []))
    assert "copy these values from Assets/Prefabs/Small.prefab:" in on
    assert "{x: 1.2, y: -0.5}" in on and "{x: 2.4" not in on
    assert "m_ObjectHideFlags" not in on and "m_Bits" not in on
    # the old lines are all still there, and the template adds no "- " finding line
    assert all(line in on.split("\n") for line in off.split("\n"))
    assert on.count("\n- ") == off.count("\n- ")


def test_template_majority_when_no_peer_has_the_name(tmp_path):
    project = _mace_project(tmp_path)
    (project / "Assets" / "Prefabs" / "Small.prefab").unlink()
    peer_flags.configure(_On)
    on = cs.render(cs.check(cs.ProjectModel(project), []))
    assert "3 of 3 peers have these values" in on and "{x: 2.4, y: -1.1}" in on


def test_template_long_shape_names_the_file_only(tmp_path, monkeypatch):
    project = _mace_project(tmp_path)
    monkeypatch.setattr(peer_template, "MAX_LINES", 3)
    peer_flags.configure(_On)
    on = cs.render(cs.check(cs.ProjectModel(project), []))
    assert "too long to show" in on and "Assets/Prefabs/Small.prefab" in on
    assert "{x: 1.2" not in on


def test_template_not_for_a_transform_reference(tmp_path):
    model_text = (
        "--- !u!1 &10\nGameObject:\n  m_Component:\n  - component: {fileID: 11}\n"
        "  - component: {fileID: 12}\n  m_Name: Ground\n  m_IsActive: 1\n"
        "--- !u!4 &11\nTransform:\n  m_GameObject: {fileID: 10}\n  m_LocalPosition: {x: 1, y: 2, z: 0}\n"
        "--- !u!114 &12\nMonoBehaviour:\n  m_GameObject: {fileID: 10}\n"
        f"  m_Script: {{fileID: 11500000, guid: {_MACE}, type: 3}}\n  m_Collider2D: {{fileID: 11}}\n"
    )
    project = _mace_project(tmp_path)
    for i in range(3):
        (project / "Assets" / "Prefabs" / f"Big{i}.prefab").write_text("%YAML 1.1\n" + model_text)
    (project / "Assets" / "Prefabs" / "Small.prefab").unlink()
    peer_flags.configure(_On)
    on = cs.render(cs.check(cs.ProjectModel(project), []))
    assert "points to fileID 777" in on and "Re-adding" not in on
