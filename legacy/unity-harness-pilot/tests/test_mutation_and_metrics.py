from harness.counterexample import extract
from harness.backends.base import RunResult, TestResult
from harness.evaluator import hit_at_k, localization_metrics
from harness.mutation import enumerate_code_sites
from harness.tasks import load_tasks, materialize
from conftest import REPO


def test_every_pilot_task_materializes_with_ground_truth(tmp_path):
    tasks = load_tasks(REPO / "tasks/pilot")
    assert len(tasks) == 10
    for t in tasks:
        m = materialize(t, tmp_path / t.id)
        assert m.fault_locations and m.gold_fix


def test_gold_fix_restores_original_code(tmp_path):
    from harness.tools import Toolbox
    for t in load_tasks(REPO / "tasks/pilot"):
        if t.kind == "asset":
            continue
        m = materialize(t, tmp_path / t.id)
        tb = Toolbox(m.workspace, backend=None, condition="F2")
        for call in m.gold_fix:
            assert tb.call(call["tool"], call["args"]).ok
        for f in ("Assets/Scripts/Core/GameSimulation.cs", "Assets/Scripts/Core/CombatRules.cs"):
            assert (m.workspace / f).read_text() == (REPO / "games/coin-arena" / f).read_text()


def test_site_enumeration_finds_candidates():
    sites = enumerate_code_sites(REPO / "games/coin-arena")
    ops = {s["operator"] for s in sites}
    assert {"relational_flip", "remove_conjunct", "return_constant", "remove_clamp"} <= ops


def test_counterexample_parsing():
    msg = ('KEYPOINT_FAILED {"keypoint":"k","violated":"v","expected":"1","actual":"0","tick":3,'
           '"state":{"Coin.value":"0"},"rules":["ScoreModel.AddCoin"]}')
    run = RunResult("x", tests=[TestResult("T", "failed", msg, ""),
                                TestResult("U", "failed", "UnityEngine.UnassignedReferenceException : The variable "
                                           "coinPrefab of GameManager has not been assigned.",
                                           "  at CoinArena.AssetConfigLoader.Build (CoinArena.GameManager gm) (at Assets/Scripts/AssetConfigLoader.cs:21)")])
    ces, comp = extract(run)
    assert not comp
    assert (ces[0].expected, ces[0].actual, ces[0].tick, ces[0].state) == ("1", "0", 3, {"Coin.value": "0"})
    assert ces[1].exception == "UnassignedReferenceException"
    assert ces[1].frames[0].file == "Assets/Scripts/AssetConfigLoader.cs"


def test_hit_at_k_levels():
    gt = [{"kind": "asset", "file": "Assets/Prefabs/Coin.prefab", "object": "Coin", "component": "Coin", "field": "value"},
          {"kind": "code", "file": "Assets/Scripts/Coin.cs", "symbol": "Coin"}]
    pred = [{"kind": "code", "file": "Assets/Scripts/Core/ScoreModel.cs", "symbol": "ScoreModel.AddCoin"},
            {"kind": "asset", "file": "Assets/Prefabs/Coin.prefab", "object": "Coin", "component": "Coin", "field": "radius"}]
    assert hit_at_k(pred, gt, 1, "file") is False
    assert hit_at_k(pred, gt, 2, "file") is True
    assert hit_at_k(pred, gt, 2, "fine") is False
    m = localization_metrics(pred, gt)
    assert m["hit@5_file_asset"] is True and m["hit@5_fine_asset"] is False
