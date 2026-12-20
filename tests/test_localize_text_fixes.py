"""unity.localize_text_fixes: F4's text processing fixes, each off by default."""

from __future__ import annotations

from pathlib import Path

from frognano.config import UnityConfig
from frognano.harness.leaf_unity import code_asset_graph as cag
from frognano.harness.leaf_unity.code_asset_graph import CodeAssetGraph, tokenize_identifier

GUID_CHEST = "77777777777777777777777777777777"


def _project(root: Path) -> Path:
    scripts = root / "Assets" / "Scripts"
    prefabs = root / "Assets" / "Prefabs"
    scenes = root / "Assets" / "Scenes"
    for folder in (scripts, prefabs, scenes):
        folder.mkdir(parents=True, exist_ok=True)
    cs = scripts / "Chest.cs"
    cs.write_text(
        """
using UnityEngine;
public class Chest : MonoBehaviour
{
    [SerializeField] protected int m_MinimumCoins = 4;
    [SerializeField] protected int m_MaximumCoins = 6;
    [SerializeField] protected float m_RandomForceYMinimum = 10f;
    [SerializeField] protected float m_RandomForceYMaximum = 10f;
    [SerializeField] protected float m_Speed = 1f;

    void Update ()
    {
        transform.position += Vector3.right * m_Speed;
    }

    IEnumerator Spray ()
    {
        yield return null;
    }

    public void Open ()
    {
        if (m_Speed > 0f) { Update (); }
    }
}
""".lstrip(),
        encoding="utf-8",
    )
    cs.with_name("Chest.cs.meta").write_text(f"fileFormatVersion: 2\nguid: {GUID_CHEST}\n", encoding="utf-8")
    prefab = prefabs / "Block.prefab"
    prefab.write_text(
        f"""%YAML 1.1
%TAG !u! tag:unity3d.com,2011:
--- !u!1 &100
GameObject:
  m_Component:
  - component: {{fileID: 101}}
  m_Layer: 0
  m_Name: Chest
  m_TagString: Untagged
  m_IsActive: 1
--- !u!114 &101
MonoBehaviour:
  m_GameObject: {{fileID: 100}}
  m_Enabled: 1
  m_Script: {{fileID: 11500000, guid: {GUID_CHEST}, type: 3}}
  m_MinimumCoins: 4
  m_MaximumCoins: 4
  m_RandomForceYMinimum: 10
  m_RandomForceYMaximum: 10
  m_Speed: 1
""",
        encoding="utf-8",
    )
    prefab.with_name("Block.prefab.meta").write_text(
        "fileFormatVersion: 2\nguid: 88888888888888888888888888888888\n", encoding="utf-8"
    )
    (scenes / "Play.unity").write_text("%YAML 1.1\n", encoding="utf-8")
    return root


def _methods(graph: CodeAssetGraph) -> set[str]:
    return {n.symbol for n in graph.nodes.values() if n.subkind == "method"}


def _anomalies(graph: CodeAssetGraph) -> dict[str, str]:
    return {
        n.field: n.anomaly_why
        for n in graph.nodes.values()
        if n.kind == "asset" and n.subkind == "asset_field" and n.anomaly > 0
    }


def test_flag_parses_and_defaults_off():
    assert UnityConfig.from_dict({}).localize_text_fixes is False
    assert UnityConfig.from_dict({"localize_text_fixes": True}).localize_text_fixes is True


def test_default_graph_is_unchanged(tmp_path):
    graph = CodeAssetGraph(_project(tmp_path))
    try:
        assert _methods(graph) == {"Chest.Open"}
        anomalies = _anomalies(graph)
        assert "m_RandomForceYMaximum" in anomalies  # the old rule: float Min == Max flagged
        assert "m_MaximumCoins" in anomalies
    finally:
        graph.close()
    assert tokenize_identifier("speed") == ["spe"]


def test_text_fixes_index_modifierless_methods(tmp_path):
    graph = CodeAssetGraph(_project(tmp_path), text_fixes=True)
    try:
        assert _methods(graph) == {"Chest.Open", "Chest.Update", "Chest.Spray"}
    finally:
        graph.close()


def test_text_fixes_keep_float_fixed_value_but_flag_int_empty_range(tmp_path):
    graph = CodeAssetGraph(_project(tmp_path), text_fixes=True)
    try:
        anomalies = _anomalies(graph)
        assert "m_RandomForceYMaximum" not in anomalies
        assert "inverted/empty range" in anomalies["m_MaximumCoins"]
    finally:
        graph.close()


def test_text_fixes_stem_speed_only_inside_the_graph(tmp_path):
    graph = CodeAssetGraph(_project(tmp_path), text_fixes=True)
    try:
        speed = next(n for n in graph.nodes.values() if n.field == "m_Speed")
        assert "speed" in speed.tokens and "spe" not in speed.tokens
        with graph._text_mode():
            assert tokenize_identifier("speeds and bleed") == ["speed", "bleed"]
    finally:
        graph.close()
    assert tokenize_identifier("speed") == ["spe"]  # the switch does not leak
    assert cag._TEXT_FIXES.get() is False


def test_text_fixes_order_ties_by_node_id(tmp_path):
    graph = CodeAssetGraph(_project(tmp_path), text_fixes=True)
    try:
        ce = cag.CounterexampleInput(test_name="Chest_SpraysCoins", violated="chest coins speed")
        first = [loc.node_id for loc in graph.localize([ce], k=50)]
        again = [loc.node_id for loc in graph.localize([ce], k=50)]
        assert first and first == again
        scores = {loc.node_id: loc.score for loc in graph.localize([ce], k=50)}
        for a, b in zip(first, first[1:]):
            if scores[a] == scores[b]:
                assert a < b or graph.nodes[a].file != graph.nodes[b].file
    finally:
        graph.close()


def test_text_fixes_skip_intentional_dual_colliders():
    """Coin Rigidbody2D intentionally references two BoxCollider2D components."""
    repo_root = Path(__file__).resolve().parents[1]
    redrunner = repo_root / "games" / "redrunner"
    if not (redrunner / "Assets").is_dir():
        return
    g_off = CodeAssetGraph(redrunner, open_scene="Assets/Scenes/Play.unity", text_fixes=False)
    g_on = CodeAssetGraph(redrunner, open_scene="Assets/Scenes/Play.unity", text_fixes=True)
    try:
        dup_off = [
            n.id
            for n in g_off.nodes.values()
            if "duplicate" in (n.anomaly_why or "") and "Coin" in n.file
        ]
        dup_on = [
            n.id
            for n in g_on.nodes.values()
            if "duplicate" in (n.anomaly_why or "") and "Coin" in n.file
        ]
        assert dup_off, "baseline should still flag Coin duplicate collider"
        assert dup_on == [], "text_fixes should skip intentional script-referenced dual colliders"
    finally:
        g_off.close()
        g_on.close()


def test_text_fixes_anchor_token_expansion(tmp_path):
    """Referrer object tokens propagate across asset references to bridge lexical gaps."""
    graph = CodeAssetGraph(_project(tmp_path), text_fixes=True)
    try:
        src = cag._Node(
            id="asset:go:Mace.prefab:1",
            kind="asset",
            subkind="game_object",
            file="Assets/Prefabs/Mace.prefab",
            name="MaceHazard",
            object_name="MaceHazard",
            tokens=["mace", "hazard"],
        )
        dst = cag._Node(
            id="asset:comp:Path.prefab:2",
            kind="asset",
            subkind="component",
            file="Assets/Prefabs/Path.prefab",
            name="PathPoint",
            object_name="Waypoint",
            tokens=["waypoint"],
        )
        fld = cag._Node(
            id="asset:field:Path.prefab:2:speed",
            kind="asset",
            subkind="asset_field",
            file="Assets/Prefabs/Path.prefab",
            name="speed",
            object_name="Waypoint",
            field="speed",
            tokens=["speed"],
        )
        graph._add_node(src)
        graph._add_node(dst)
        graph._add_node(fld)
        graph._add_edge(src.id, dst.id, "references", 1.0)
        graph._add_edge(dst.id, fld.id, "contains", 1.0)
        graph._expand_anchor_tokens()
        assert "mace" in dst.tokens
        assert "mace" in fld.tokens
    finally:
        graph.close()
