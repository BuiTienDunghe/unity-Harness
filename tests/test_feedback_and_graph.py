"""Tests for F0-F4 feedback rendering, CodeAssetGraph PPR localization, and hit@k metrics."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from frognano.config import EvalConfig, UnityConfig
from frognano.harness.leaf_unity.code_asset_graph import (
    CodeAssetGraph,
    CounterexampleInput,
    tokenize_identifier,
)
from frognano.harness.leaf_unity.extension import LeafExtension
from frognano.harness.leaf_unity.feedback import (
    parse_counterexample,
    render_test_feedback,
)
from frognano.harness.leaf_unity.localization_metrics import (
    acceptable_locations_from_expected,
    all_hit_at_k,
    hit_at_k,
    location_matches,
)
from frognano.harness.leaf_unity.toolbox import UnityToolbox

GUID_BASE = "11111111111111111111111111111111"
GUID_PLAYER = "22222222222222222222222222222222"
GUID_COIN = "33333333333333333333333333333333"
GUID_PREFAB_PLAYER = "44444444444444444444444444444444"
GUID_PREFAB_COIN = "55555555555555555555555555555555"
GUID_PREFAB_UNUSED = "66666666666666666666666666666666"


def _write_meta(path: Path, guid: str) -> None:
    path.with_name(path.name + ".meta").write_text(
        f"fileFormatVersion: 2\nguid: {guid}\n",
        encoding="utf-8",
    )


def _mini_unity_project(root: Path) -> Path:
    """Create a self-contained mini Unity workspace with C#, prefabs, overrides, and anim."""
    scripts = root / "Assets" / "Scripts"
    prefabs = root / "Assets" / "Prefabs"
    scenes = root / "Assets" / "Scenes"
    anims = root / "Assets" / "Animations"
    for folder in (scripts, prefabs, scenes, anims):
        folder.mkdir(parents=True, exist_ok=True)

    base_cs = scripts / "ActorBase.cs"
    base_cs.write_text(
        """
using UnityEngine;
public abstract class ActorBase : MonoBehaviour
{
    [SerializeField] protected float m_JumpStrength = 10f;
    [SerializeField] protected Transform m_GroundCheck;
    public virtual float JumpStrength { get { return m_JumpStrength; } }
}
""".lstrip(),
        encoding="utf-8",
    )
    _write_meta(base_cs, GUID_BASE)

    player_cs = scripts / "PlayerActor.cs"
    player_cs.write_text(
        """
using UnityEngine;
public class PlayerActor : ActorBase
{
    public void Jump()
    {
        if (m_GroundCheck != null && JumpStrength > 0f)
        {
            Debug.Log("JumpTag");
        }
    }
}
""".lstrip(),
        encoding="utf-8",
    )
    _write_meta(player_cs, GUID_PLAYER)

    coin_cs = scripts / "CoinItem.cs"
    coin_cs.write_text(
        """
using UnityEngine;
public class CoinItem : MonoBehaviour
{
    [SerializeField] protected bool m_UseOnTriggerEnter2D = true;
    [SerializeField] protected int m_MinimumCoins = 4;
    [SerializeField] protected int m_MaximumCoins = 6;
    public void OnTriggerEnter2D(Collider2D other)
    {
        if (m_UseOnTriggerEnter2D) { Collect(); }
    }
    public void Collect() {}
}
""".lstrip(),
        encoding="utf-8",
    )
    _write_meta(coin_cs, GUID_COIN)

    player_prefab = prefabs / "Player.prefab"
    player_prefab.write_text(
        f"""%YAML 1.1
%TAG !u! tag:unity3d.com,2011:
--- !u!1 &100
GameObject:
  m_Component:
  - component: {{fileID: 101}}
  - component: {{fileID: 102}}
  m_Layer: 0
  m_Name: Player
  m_TagString: Player
  m_IsActive: 1
--- !u!4 &101
Transform:
  m_GameObject: {{fileID: 100}}
  m_LocalPosition: {{x: 0, y: 0, z: 0}}
  m_Father: {{fileID: 0}}
--- !u!114 &102
MonoBehaviour:
  m_GameObject: {{fileID: 100}}
  m_Enabled: 1
  m_Script: {{fileID: 11500000, guid: {GUID_PLAYER}, type: 3}}
  m_JumpStrength: 12
  m_GroundCheck: {{fileID: 0}}
""",
        encoding="utf-8",
    )
    _write_meta(player_prefab, GUID_PREFAB_PLAYER)

    coin_prefab = prefabs / "StartBlock.prefab"
    coin_prefab.write_text(
        f"""%YAML 1.1
%TAG !u! tag:unity3d.com,2011:
--- !u!1 &200
GameObject:
  m_Component:
  - component: {{fileID: 201}}
  - component: {{fileID: 202}}
  - component: {{fileID: 203}}
  m_Layer: 0
  m_Name: Coin (1)
  m_TagString: Untagged
  m_IsActive: 1
--- !u!4 &201
Transform:
  m_GameObject: {{fileID: 200}}
  m_Father: {{fileID: 0}}
--- !u!58 &202
CircleCollider2D:
  m_GameObject: {{fileID: 200}}
  m_Enabled: 1
  m_IsTrigger: 1
--- !u!114 &203
MonoBehaviour:
  m_GameObject: {{fileID: 200}}
  m_Enabled: 1
  m_Script: {{fileID: 11500000, guid: {GUID_COIN}, type: 3}}
  m_UseOnTriggerEnter2D: 0
  m_MinimumCoins: 4
  m_MaximumCoins: 5
""",
        encoding="utf-8",
    )
    _write_meta(coin_prefab, GUID_PREFAB_COIN)

    # Unreferenced distractor prefab
    unused_prefab = prefabs / "Distractor.prefab"
    unused_prefab.write_text(
        f"""%YAML 1.1
%TAG !u! tag:unity3d.com,2011:
--- !u!1 &900
GameObject:
  m_Component:
  - component: {{fileID: 901}}
  m_Name: Coin (1)
  m_TagString: Untagged
  m_IsActive: 1
--- !u!114 &901
MonoBehaviour:
  m_GameObject: {{fileID: 900}}
  m_Enabled: 1
  m_Script: {{fileID: 11500000, guid: {GUID_COIN}, type: 3}}
  m_UseOnTriggerEnter2D: 0
""",
        encoding="utf-8",
    )
    _write_meta(unused_prefab, GUID_PREFAB_UNUSED)

    play_scene = scenes / "Play.unity"
    play_scene.write_text(
        f"""%YAML 1.1
%TAG !u! tag:unity3d.com,2011:
--- !u!1001 &500
PrefabInstance:
  m_Modification:
    m_Modifications:
    - target: {{fileID: 101, guid: {GUID_PREFAB_PLAYER}, type: 3}}
      propertyPath: m_LocalPosition.x
      value: 3
      objectReference: {{fileID: 0}}
    - target: {{fileID: 102, guid: {GUID_PREFAB_PLAYER}, type: 3}}
      propertyPath: m_JumpStrength
      value: 4
      objectReference: {{fileID: 0}}
--- !u!1001 &501
PrefabInstance:
  m_Modification:
    m_Modifications:
    - target: {{fileID: 201, guid: {GUID_PREFAB_COIN}, type: 3}}
      propertyPath: m_RootOrder
      value: 1
      objectReference: {{fileID: 0}}
""",
        encoding="utf-8",
    )

    anim_clip = anims / "ChestOpen.anim"
    anim_clip.write_text(
        """%YAML 1.1
--- !u!74 &7400000
AnimationClip:
  m_Events:
  - time: 0.25
    functionName: MissingCallback
""",
        encoding="utf-8",
    )
    return root


class _FakeUnitySession:
    def __init__(self, workspace: Path, **responses):
        self.workspace = str(workspace)
        self.repo_path = "/app"
        self.responses = responses
        self.calls: list[tuple[str, dict]] = []

    def call(self, name: str, arguments: dict, *, timeout: float) -> str:
        self.calls.append((name, arguments))
        ans = self.responses.get(name, {"success": True, "message": "ok"})
        if callable(ans):
            ans = ans(arguments)
        return json.dumps(ans)

    def read(self, uri: str, *, timeout: float) -> str:
        return json.dumps(self.responses.get(uri, {"success": True, "data": {}}))


def test_code_asset_graph_indexes_sqlite_and_separates_f3_from_f4(tmp_path):
    project = _mini_unity_project(tmp_path)
    graph = CodeAssetGraph(project, open_scene="Assets/Scenes/Play.unity")
    try:
        node_count = graph.conn.execute("SELECT COUNT(*) FROM nodes").fetchone()[0]
        edge_count = graph.conn.execute("SELECT COUNT(*) FROM edges").fetchone()[0]
        assert node_count >= 10 and edge_count >= 10
        assert "Assets/Prefabs/StartBlock.prefab" in graph.reachable_files
        assert "Assets/Prefabs/Distractor.prefab" not in graph.reachable_files

        jump_ce = [
            CounterexampleInput(
                test_name="Jump_ReachesDesignHeight",
                keypoint="jump_height",
                violated="a jump does not reach the design height",
                expected="4.2 <= rise <= 5.4",
                actual="1.5",
                tick=80,
            )
        ]
        f3 = graph.localize(jump_ce, scope="code", k=5)
        assert f3 and all(loc.kind == "code" for loc in f3)
        assert f3[0].symbol == "PlayerActor.Jump"

        f4 = graph.localize(jump_ce, scope="all", k=5)
        override_hits = [
            loc
            for loc in f4
            if loc.file == "Assets/Scenes/Play.unity" and loc.field == "m_JumpStrength"
        ]
        assert override_hits, f"Expected scene override in F4, got {f4}"
        assert override_hits[0].value == "4"
        assert override_hits[0].prefab_default == "12"
        assert "[prefab default: 12]" in override_hits[0].render()

        coin_ce = [
            CounterexampleInput(
                test_name="Coins_CollectedOnce",
                keypoint="coin_collect",
                violated="touching a coin does not add to the coin counter",
                expected="coins = 1 after touching Coin 'Coin (1)' in the block of StartBlock",
                actual="0",
                tick=12,
            )
        ]
        f4_coin = graph.localize(coin_ce, scope="all", k=5)
        assert f4_coin[0].file == "Assets/Prefabs/StartBlock.prefab"
        top_fields = {
            loc.field
            for loc in f4_coin[:2]
            if loc.file == "Assets/Prefabs/StartBlock.prefab"
        }
        assert "m_UseOnTriggerEnter2D" in top_fields
        # Reachable StartBlock beats unreachable Distractor even with same object name
        files = [loc.file for loc in f4_coin]
        if "Assets/Prefabs/Distractor.prefab" in files:
            assert files.index("Assets/Prefabs/StartBlock.prefab") < files.index(
                "Assets/Prefabs/Distractor.prefab"
            )
    finally:
        graph.close()


def test_feedback_conditions_f0_through_f4_are_cleanly_separated(tmp_path):
    project = _mini_unity_project(tmp_path)
    kp_msg = (
        'KEYPOINT_FAILED {"keypoint":"jump_height",'
        '"violated":"a jump does not reach the design height",'
        '"expected":"4.2 <= rise <= 5.4","actual":"1.5","tick":80,'
        '"state":{"secret_state_key":"999"},"rules":["PlayerActor.Jump"]}'
    )
    job_payload = {
        "success": True,
        "data": {
            "status": "succeeded",
            "result": {
                "summary": {"total": 14, "passed": 13, "failed": 1},
                "results": [
                    {
                        "fullName": "RedRunner.Tests.Jump_ReachesDesignHeight",
                        "state": "Failed",
                        "message": kp_msg,
                        "stackTrace": (
                            f"at PlayerActor.Jump () [0x0001] in {project}\\Assets\\Scripts\\PlayerActor.cs:7\n"
                            f"at Tests.JumpTest () [0x0002] in {project}\\Assets\\Tests\\JumpTest.cs:20"
                        ),
                    }
                ],
            },
        },
    }

    def run_in(cond: str, *, pass_all: bool = False, compile_err: bool = False):
        console_msgs = (
            ["Assets\\Scripts\\PlayerActor.cs(7,9): error CS1002: ; expected"]
            if compile_err
            else ["[Physics2D] warning in Play scene"]
        )
        payload = (
            {
                "success": True,
                "data": {
                    "status": "succeeded",
                    "result": {
                        "summary": {"total": 14, "passed": 14, "failed": 0},
                        "results": [],
                    },
                },
            }
            if pass_all
            else job_payload
        )
        session = _FakeUnitySession(
            project,
            read_console={"success": True, "data": console_msgs},
            run_tests={"success": True, "data": {"job_id": "j1"}},
            get_test_job=payload,
        )
        tb = UnityToolbox(
            session,
            open_scene="Assets/Scenes/Play.unity",
            feedback=cond,
            localize_top_k=4,
        )
        out = tb.execute(
            "run_tests",
            {
                "mode": "PlayMode",
                "test_names": ["RedRunner.Tests.Jump_ReachesDesignHeight"],
            },
        )
        return out, session, tb

    # F0: PASS / FAIL only, strips test_names, but still shows compile errors
    out_f0, sess_f0, tb_f0 = run_in("F0")
    assert out_f0 == "FAIL"
    run_calls = [args for name, args in sess_f0.calls if name == "run_tests"]
    assert "test_names" not in run_calls[0]
    tb_f0.close()

    out_f0_pass, _, tb_p = run_in("F0", pass_all=True)
    assert out_f0_pass == "PASS"
    tb_p.close()

    out_f0_comp, _, tb_c = run_in("F0", compile_err=True)
    assert out_f0_comp.startswith("Compile errors (tests not run):")
    tb_c.close()

    # F1: raw unstructured text + stack + console, NO KEYPOINT_FAILED JSON or secret_state_key
    out_f1, _, tb_f1 = run_in("F1")
    assert "KEYPOINT_FAILED" not in out_f1
    assert "secret_state_key" not in out_f1
    assert "Violated:" not in out_f1
    assert "Expected 4.2 <= rise <= 5.4; actual 1.5." in out_f1
    assert "Console messages:" in out_f1
    tb_f1.close()

    # F2: structured 3-field counterexample, no secret_state_key, no console noise
    out_f2, _, tb_f2 = run_in("F2")
    assert "Violated: a jump does not reach the design height" in out_f2
    assert "Expected: 4.2 <= rise <= 5.4" in out_f2
    assert "Actual:   1.5" in out_f2
    assert "Tick:     80" in out_f2
    assert "secret_state_key" not in out_f2
    assert "Likely" not in out_f2
    tb_f2.close()

    # F3: F2 + code-only locations
    out_f3, _, tb_f3 = run_in("F3")
    assert "Likely code locations (most likely first):" in out_f3
    assert "Assets/Scripts/PlayerActor.cs" in out_f3
    assert ".prefab" not in out_f3 and ".unity" not in out_f3
    assert len(tb_f3.localized_runs) == 1
    tb_f3.close()

    # F4: F2 + code & asset locations (including Play.unity override)
    out_f4, _, tb_f4 = run_in("F4")
    assert "Likely locations across code and assets (most likely first):" in out_f4
    assert "Assets/Scenes/Play.unity" in out_f4
    assert "m_JumpStrength = 4 [prefab default: 12]" in out_f4
    assert len(tb_f4.localized_runs) == 1

    # Extension annotation records feedback and localized_runs
    cfg = EvalConfig.from_dict(
        {
            "dataset": "x",
            "runtime": "docker",
            "model": {"name": "m", "base_url": "http://h/v1"},
            "unity": {"enabled": True, "feedback": "f4", "localize_top_k": 4},
        }
    )
    assert cfg.unity.feedback == "F4" and cfg.unity.localize_top_k == 4
    ext = object.__new__(LeafExtension)
    ext.config = cfg
    ext.task = {}
    ext.budget = None
    ext.session = None
    ext.toolbox = tb_f4
    ext.client = None
    ext.env = None
    ext._tests_before = None
    traj: dict = {"instance_id": "t1", "seed": 0}
    ext.annotate(traj)
    assert traj["leaf_extension"]["feedback"] == "F4"
    assert len(traj["leaf_extension"]["localized_runs"]) == 1
    ext.close()


def test_unity_config_rejects_invalid_feedback_mode():
    with pytest.raises(ValueError, match="unity.feedback"):
        UnityConfig.from_dict({"feedback": "F9"})
    with pytest.raises(ValueError, match="localize_top_k"):
        UnityConfig.from_dict({"localize_top_k": 0})


def test_localization_metrics_file_fine_and_multi_fault():
    gt_override = {
        "file": "Assets/Scenes/Play.unity",
        "kind": "asset",
        "file_id": "404170161",
        "type": "PrefabInstance",
        "field": "m_JumpStrength",
    }
    gt_prefab = {
        "file": "Assets/Prefabs/RedRunner.prefab",
        "kind": "asset",
        "file_id": "114034318",
        "type": "MonoBehaviour:RedCharacter",
        "object": "RedRunner",
        "field": "m_JumpStrength",
    }
    gt_code = {
        "file": "Assets/Scripts/RedCharacter.cs",
        "kind": "code",
        "symbol": "RedCharacter.Jump",
    }

    preds = [
        {
            "kind": "code",
            "file": "Assets/Scripts/RedCharacter.cs",
            "symbol": "RedCharacter.Update",
        },
        {
            "kind": "asset",
            "subkind": "scene_override",
            "file": "Assets/Scenes/Play.unity",
            "file_id": "404170161",
            "type": "PrefabInstance",
            "field": "m_JumpStrength",
        },
        {
            "kind": "code",
            "file": "Assets/Scripts/RedCharacter.cs",
            "symbol": "RedCharacter.Jump",
        },
    ]

    assert location_matches(preds[0], gt_code, level="file") is True
    assert location_matches(preds[0], gt_code, level="fine") is False
    assert location_matches(preds[1], gt_override, level="fine") is True
    assert hit_at_k(preds, [gt_override], k=1, level="fine") is False
    assert hit_at_k(preds, [gt_override], k=2, level="fine") is True

    # Multi-fault M task requires both locations in top-k for all_hit_at_k
    multi_gt = [gt_override, gt_code]
    assert all_hit_at_k(preds, multi_gt, k=2, level="fine") is False
    assert all_hit_at_k(preds, multi_gt, k=3, level="fine") is True
    assert hit_at_k(preds, multi_gt, k=0, level="fine") is False
    assert all_hit_at_k(preds, multi_gt, k=0, level="fine") is False
    with pytest.raises(ValueError, match="level"):
        location_matches(preds[0], gt_code, level="unknown")

    # Prefab object+field matching when file_ids differ or match
    pred_prefab = {
        "kind": "asset",
        "file": "Assets/Prefabs/RedRunner.prefab",
        "file_id": "114034318",
        "type": "MonoBehaviour:RedCharacter",
        "component": "MonoBehaviour:RedCharacter",
        "object": "RedRunner",
        "field": "m_JumpStrength",
    }
    assert location_matches(pred_prefab, gt_prefab, level="fine") is True
    assert (
        location_matches({**pred_prefab, "file_id": "999"}, gt_prefab, level="fine")
        is True
    )
    assert (
        location_matches(
            {**pred_prefab, "file_id": "999", "object": "Other"},
            gt_prefab,
            level="fine",
        )
        is False
    )
    assert (
        location_matches(
            {**pred_prefab, "field": "m_RunSpeed"}, gt_prefab, level="fine"
        )
        is False
    )
    # Class-level symbol matching when ground truth symbol omits `.Method`
    assert (
        location_matches(
            preds[0],
            {
                "file": "Assets/Scripts/RedCharacter.cs",
                "kind": "code",
                "symbol": "RedCharacter",
            },
            level="fine",
        )
        is True
    )

    expected = {
        "fault_locations": [gt_override],
        "also_acceptable_locations": [gt_prefab],
    }
    acc = acceptable_locations_from_expected(expected)
    assert len(acc) == 2

    ce = parse_counterexample(
        test_name="CrashTest",
        message="NullReferenceException: Object reference not set",
        stack_trace="",
        project_frame="PlayerActor.Jump in /app/Assets/Scripts/PlayerActor.cs:7",
    )
    assert ce.is_exception is True
    text, shown = render_test_feedback(
        condition="F2",
        mode="EditMode",
        total=1,
        passed=0,
        failed=1,
        counterexamples=[ce],
    )
    assert "at PlayerActor.Jump in /app/Assets/Scripts/PlayerActor.cs:7" in text
    assert shown == []
    assert "jump" in tokenize_identifier("m_JumpStrength")
