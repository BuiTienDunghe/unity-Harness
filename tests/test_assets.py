from harness.backends import asset_ops
from harness.backends.headless import extract_asset_config
from harness.unity_index import UnityIndex
from harness.unity_yaml import UnityFile


def test_yaml_roundtrip_is_byte_identical(game):
    for p in list(game.rglob("*.prefab")) + list(game.rglob("*.unity")):
        assert UnityFile.load(p).dump() == p.read_text()


def test_index_links_scripts_and_assets(game):
    idx = UnityIndex.build(game)
    assert idx.script_for_class("Coin").path == "Assets/Scripts/Coin.cs"
    uses = idx.uses_of("Coin")
    assert [(u.asset, u.fields["value"]) for u in uses] == [("Assets/Prefabs/Coin.prefab", "1")]
    assert "Coin.value = 1" in idx.describe("Coin.value")


def test_remove_then_add_component_restores_config(game):
    before = extract_asset_config(game)
    asset_ops.apply(game, {"op": "remove_component", "asset": "Assets/Prefabs/Player.prefab", "object": "Player",
                           "component": "Health"})
    broken = extract_asset_config(game)
    assert broken["error"]["type"].endswith("MissingComponentException")
    asset_ops.apply(game, {"op": "add_component", "asset": "Assets/Prefabs/Player.prefab", "object": "Player",
                           "component": "Health"})
    assert extract_asset_config(game) == before


def test_set_reference_and_field(game):
    from harness.unity_yaml import UnityFile
    scene = game / "Assets/Scenes/Main.unity"
    text = scene.read_text()
    uf = UnityFile.load(scene)
    gm = [d for d in uf.docs if d.get("coinPrefab")][0]
    gm.set("coinPrefab", "{fileID: 0}")
    uf.save()
    assert extract_asset_config(game)["error"]["type"].endswith("UnassignedReferenceException")
    asset_ops.apply(game, {"op": "set_reference", "asset": "Assets/Scenes/Main.unity", "object": "GameManager",
                           "component": "GameManager", "field": "coinPrefab",
                           "target_asset": "Assets/Prefabs/Coin.prefab", "target_component": "Coin"})
    assert scene.read_text() == text
    out = asset_ops.apply(game, {"op": "set_field", "asset": "Assets/Prefabs/Coin.prefab", "object": "Coin",
                                 "component": "Coin", "field": "value", "value": "2"})
    assert "1 -> 2" in out
    assert extract_asset_config(game)["config"]["CoinValue"] == 2
