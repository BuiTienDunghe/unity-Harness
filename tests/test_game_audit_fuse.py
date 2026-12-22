from scripts.game_audit.evidence import Anchor, Finding
from scripts.game_audit.fuse import card, fuse, finding_key

PREFAB = "Assets/Prefabs/Blocks/Middle_14.prefab"


def f(detector, layer, severity, **anchor):
    return Finding(detector=detector, layer=layer, severity=severity, anchor=Anchor(**anchor),
                   message=f"{detector} fired")


def test_single_info_is_not_a_bug():
    bugs = fuse([f("static.peer_outlier", "static", "info", file=PREFAB, object="Water (28)")])
    assert len(bugs) == 1 and not bugs[0]["is_bug"]


def test_info_confirmed_by_other_layer_becomes_bug():
    bugs = fuse([
        f("static.peer_outlier", "static", "info", file=PREFAB, object="Water (28)", field="m_IsTrigger"),
        f("runtime.peer_outcome", "runtime", "warning", file=PREFAB, object="Water (28)"),
    ])
    assert len(bugs) == 1 and bugs[0]["is_bug"]
    assert bugs[0]["layers"] == ["static", "runtime"]
    assert bugs[0]["root"]["field"] == "m_IsTrigger"  # upstream anchor with a field wins


def test_code_finding_joins_object_using_the_class():
    bugs = fuse([
        f("runtime.exception", "runtime", "error", file="Assets/Scripts/RedRunner/Collectables/Chest.cs",
          script="Chest", line=40),
        f("static.null_serialized_field", "static", "info", file=PREFAB, object="Chest Big (2)",
          component="Chest", field="m_CoinRigidbody2D"),
    ])
    assert len(bugs) == 1 and bugs[0]["is_bug"]
    assert "Where:" in card(bugs[0])


def test_baseline_subtraction():
    x = f("static.peer_outlier", "static", "warning", file=PREFAB, object="Saw")
    assert fuse([x], baseline_keys={finding_key(x)}) == []
