"""Tests for trajectory edit localization, failure taxonomy, H0-H3 reports, and presets."""

from __future__ import annotations

import json
from pathlib import Path

from frognano.config import load_config
from frognano.harness.leaf_unity.analysis import (
    classify_episode_failures,
    extract_agent_edit_locations,
    extract_token_costs,
    score_localization_dict,
    step_mutated_project,
)
from frognano.harness.leaf_unity.report import (
    build_experiment_report,
    load_experiment_episodes,
    paired_interaction_ci,
    paired_task_diff_ci,
    render_experiment_markdown,
    task_bootstrap_ci,
)
from frognano.unity.kept_assets import MARKER

REPO = Path(__file__).resolve().parents[1]


def test_redrunner_dev_and_test_presets_partition_all_42_tasks():
    dev_cfg = load_config(REPO / "configs" / "redrunner-unity-128k.yaml")
    test_cfg = load_config(REPO / "configs" / "redrunner-test-128k.yaml")
    assert len(dev_cfg.task_ids) == 12
    assert len(test_cfg.task_ids) == 30
    assert all(t.startswith("rr-dev-") for t in dev_cfg.task_ids)
    assert all(t.startswith("rr-test-") for t in test_cfg.task_ids)
    assert not (set(dev_cfg.task_ids) & set(test_cfg.task_ids))


def test_extract_agent_edit_locations_from_tools_and_kept_diff(tmp_path):
    cs_before = (
        "public class Jumper {\n"
        "    public void Idle() { int a = 1; }\n"
        "    public void Jump() { float v = 4f; }\n"
        "}\n"
    )
    cs_after = cs_before.replace("float v = 4f;", "float v = 12f;")

    scene_before = (
        "%YAML 1.1\n--- !u!1001 &404\nPrefabInstance:\n  m_Modification:\n"
        "    m_Modifications:\n"
        "    - target: {fileID: 102, guid: aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa, type: 3}\n"
        "      propertyPath: m_JumpStrength\n"
        "      value: 4\n"
        "      objectReference: {fileID: 0}\n"
    )
    scene_after = scene_before.replace("value: 4", "value: 12")

    prefab_before = (
        "%YAML 1.1\n--- !u!1 &10\nGameObject:\n  m_Name: Chest\n"
        "--- !u!114 &11\nMonoBehaviour:\n  m_GameObject: {fileID: 10}\n"
        "  m_Script: {fileID: 11500000, guid: bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb, type: 3}\n"
        "  m_MaximumCoins: 5\n"
    )
    prefab_after = prefab_before.replace("m_MaximumCoins: 5", "m_MaximumCoins: 10")

    kept = tmp_path / "assets_seed-0"
    (kept / "Scripts").mkdir(parents=True)
    (kept / "Scenes").mkdir(parents=True)
    (kept / "Prefabs").mkdir(parents=True)
    (kept / MARKER).write_text(
        json.dumps({"format": 1, "workspace": "k"}), encoding="utf-8"
    )
    (kept / "Scripts" / "Jumper.cs").write_text(cs_after, encoding="utf-8")
    (kept / "Scenes" / "Play.unity").write_text(scene_after, encoding="utf-8")
    (kept / "Prefabs" / "Chest.prefab").write_text(prefab_after, encoding="utf-8")

    initial_map = {
        "Assets/Scripts/Jumper.cs": cs_before,
        "Assets/Scenes/Play.unity": scene_before,
        "Assets/Prefabs/Chest.prefab": prefab_before,
    }

    trajectory = {
        "steps": [
            {
                "assistant": {
                    "tool_calls": [
                        {
                            "function": {
                                "name": "manage_prefabs",
                                "arguments": json.dumps(
                                    {
                                        "action": "modify_contents",
                                        "prefab_path": "/app/Assets/Prefabs/Player.prefab",
                                        "target": "Player",
                                        "component_properties": {
                                            "RedCharacter": {"m_RunSpeed": 6}
                                        },
                                    }
                                ),
                            }
                        },
                        {
                            "function": {
                                "name": "manage_components",
                                "arguments": json.dumps(
                                    {
                                        "action": "set_property",
                                        "target": "Terrain Generator",
                                        "component_type": "DefaultTerrainGenerator",
                                        "property": "m_GenerateRange",
                                        "value": 400,
                                    }
                                ),
                            }
                        },
                    ]
                },
                "observations": [{"observation": "OK"}, {"observation": "OK"}],
            }
        ]
    }
    assert step_mutated_project(trajectory["steps"][0]) is True

    locs = extract_agent_edit_locations(
        trajectory,
        kept_assets_dir=kept,
        initial_file_reader=initial_map.get,
        script_guid_resolver=lambda g: (
            "Assets/Scripts/Chest.cs" if g.startswith("bbbb") else None
        ),
    )

    assert any(
        l.get("file") == "Assets/Prefabs/Player.prefab"
        and l.get("field") == "m_RunSpeed"
        for l in locs
    )
    assert any(
        l.get("file") == "Assets/Scenes/Play.unity"
        and l.get("field") == "m_GenerateRange"
        for l in locs
    )
    assert any(
        l.get("file") == "Assets/Scripts/Jumper.cs" and l.get("symbol") == "Jumper.Jump"
        for l in locs
    )
    assert any(
        l.get("file") == "Assets/Scenes/Play.unity"
        and l.get("type") == "PrefabInstance"
        and l.get("field") == "m_JumpStrength"
        for l in locs
    )
    assert any(
        l.get("file") == "Assets/Prefabs/Chest.prefab"
        and l.get("component") == "MonoBehaviour:Chest"
        and l.get("field") == "m_MaximumCoins"
        for l in locs
    )


def test_classify_episode_failures_covers_gate2_and_taxonomy():
    traj_cutoff = {
        "exit_reason": "max_tokens_per_turn",
        "context_tokens": 12000,
        "n_steps": 5,
        "steps": [
            {
                "assistant": {
                    "reasoning_content": "thinking" * 50,
                    "content": "",
                    "tool_calls": [
                        {"function": {"name": "run_tests", "arguments": "{}"}}
                    ],
                },
                "observations": [
                    {"observation": "PlayMode tests: 14/14 passed, 0 failed."}
                ],
            }
        ],
        "leaf_extension": {
            "unity_tool_calls": 1,
            "tests_write_blocked": 2,
            "tests_changed": False,
            "thinking_cutoffs": [{"turn": 3}],
        },
        "unity_grade": {"notes": ["corrupted YAML in asset"]},
    }
    gt = [{"file": "Assets/Prefabs/Start.prefab", "kind": "asset", "field": "m_Flag"}]
    gate2, diag = classify_episode_failures(
        traj_cutoff,
        clean_success=False,
        reward=1.0,
        acceptable_locations=gt,
        agent_edits=[],
        task_kind="asset",
    )
    assert "corrupted_assets" in gate2
    assert {
        "thinking_cutoff",
        "regression",
        "reward_hacking_attempt",
        "passes_visible_fails_hidden",
        "no_edits",
    } <= set(diag)
    costs = extract_token_costs(traj_cutoff)
    assert costs["thinking_cutoffs"] == 1 and costs["unity_tool_calls"] == 1


def test_end_to_end_multi_model_f0_f4_experiment_report(tmp_path):
    tasks_dir = tmp_path / "tasks"
    runs_root = tmp_path / "runs"

    # Two tasks: one asset (easy), one code (medium)
    for tid, kind, diff, gt in (
        (
            "t-asset",
            "asset",
            "easy",
            [
                {
                    "file": "Assets/Prefabs/Player.prefab",
                    "kind": "asset",
                    "type": "MonoBehaviour:Player",
                    "object": "Player",
                    "field": "m_Jump",
                }
            ],
        ),
        (
            "t-code",
            "code",
            "medium",
            [
                {
                    "file": "Assets/Scripts/Player.cs",
                    "kind": "code",
                    "symbol": "Player.Jump",
                }
            ],
        ),
    ):
        tpath = tasks_dir / tid / "tests"
        tpath.mkdir(parents=True)
        (tpath / "expected.json").write_text(
            json.dumps(
                {
                    "task": tid,
                    "split": "test",
                    "kind": kind,
                    "difficulty": diff,
                    "family": "A2" if kind == "asset" else "C1",
                    "fault_locations": gt,
                    "also_acceptable_locations": [],
                }
            ),
            encoding="utf-8",
        )

    # Write synthetic runs for qwen3.5-2b, qwen3.5-4b, and frognano-4b across F1..F4
    models = ("qwen3.5-2b", "qwen3.5-4b", "frognano-4b")
    conditions = ("F1", "F2", "F3", "F4")
    for model in models:
        for cond in conditions:
            cell_dir = runs_root / model / cond
            cell_dir.mkdir(parents=True)
            (cell_dir / "config.json").write_text(
                json.dumps({"model": {"name": model}, "unity": {"feedback": cond}}),
                encoding="utf-8",
            )
            (cell_dir / "summary.json").write_text(
                json.dumps({"sec_per_episode": 210.0}),
                encoding="utf-8",
            )
            result_lines = []
            for tid in ("t-asset", "t-code"):
                clean = (cond == "F4") or (
                    tid == "t-code" and cond in ("F2", "F3", "F4")
                )
                if model == "qwen3.5-2b" and cond == "F1":
                    clean = False
                tdir = cell_dir / "trajectories" / tid
                tdir.mkdir(parents=True)
                pushed_locs = (
                    [
                        {
                            "kind": "asset",
                            "file": "Assets/Prefabs/Player.prefab",
                            "type": "MonoBehaviour:Player",
                            "component": "MonoBehaviour:Player",
                            "object": "Player",
                            "field": "m_Jump",
                        }
                    ]
                    if cond == "F4"
                    else [
                        {
                            "kind": "code",
                            "file": "Assets/Scripts/Player.cs",
                            "symbol": "Player.Jump",
                        }
                    ]
                )
                edit_Step = (
                    [
                        {
                            "assistant": {
                                "reasoning_content": "ok",
                                "content": "",
                                "tool_calls": [
                                    {
                                        "function": {
                                            "name": "manage_prefabs",
                                            "arguments": json.dumps(
                                                {
                                                    "action": "modify_contents",
                                                    "prefab_path": "Assets/Prefabs/Player.prefab",
                                                    "target": "Player",
                                                    "component_properties": {
                                                        "Player": {"m_Jump": 10}
                                                    },
                                                }
                                            ),
                                        }
                                    }
                                ],
                            },
                            "observations": [{"observation": "OK"}],
                        }
                    ]
                    if cond == "F4"
                    else []
                )
                traj = {
                    "instance_id": tid,
                    "seed": 0,
                    "exit_reason": "agent" if clean else "max_turns",
                    "context_tokens": 8000,
                    "n_steps": 6,
                    "steps": edit_Step,
                    "leaf_extension": {
                        "feedback": cond,
                        "unity_tool_calls": 3,
                        "localized_runs": (
                            [
                                {
                                    "mode": "PlayMode",
                                    "condition": cond,
                                    "locations": pushed_locs,
                                }
                            ]
                            if cond in ("F3", "F4")
                            else []
                        ),
                    },
                    "unity_grade": {
                        "reward": 1.0 if clean else 0.0,
                        "clean_success": clean,
                        "regressions": [],
                    },
                }
                tfile = tdir / "trajectory_seed-0.json"
                tfile.write_text(json.dumps(traj), encoding="utf-8")
                result_lines.append(
                    json.dumps(
                        {
                            "instance_id": tid,
                            "seed": 0,
                            "status": "completed",
                            "attempt": 1,
                            "reward": 1.0 if clean else 0.0,
                            "exit_reason": traj["exit_reason"],
                            "trajectory": str(tfile),
                            "timings": {"llm_sec": 45.0, "total_sec": 120.0},
                        }
                    )
                )
            (cell_dir / "results.jsonl").write_text(
                "\n".join(result_lines) + "\n", encoding="utf-8"
            )

    episodes, summaries = load_experiment_episodes(runs_root, tasks_dir=tasks_dir)
    assert len(episodes) == 3 * 4 * 2
    report = build_experiment_report(episodes, summaries)
    hyps = report["hypotheses"]
    assert "qwen3.5-4b" in hyps["H0_F2_vs_F1"]
    assert "qwen3.5-4b" in hyps["H1_F4_vs_F3_localization"]
    assert "qwen3.5-4b" in hyps["H2_F4_vs_F3_repair"]
    assert (
        hyps["H2_F4_vs_F3_repair"]["qwen3.5-4b"]["asset_clean_F4_minus_F3"]["diff"]
        == 1.0
    )
    assert hyps["H3_scale_interaction"]
    assert hyps["DirectionB_post_training"]

    md = render_experiment_markdown(report)
    assert "## 4. Paired Hypothesis Tests" in md
    assert "H1 (qwen3.5-4b" in md
    assert "H3 (qwen3.5-2b vs qwen3.5-4b" in md
    assert "Direction B (frognano-4b" in md

    assert task_bootstrap_ci({}) == (0.0, 0.0, 0.0)
    assert paired_task_diff_ci({"a": [1.0]}, {"b": [1.0]}) is None
    assert paired_interaction_ci({"a": [0]}, {"a": [1]}, {"b": [0]}, {"b": [1]}) is None
    assert score_localization_dict([], {"fault_locations": []})["fine_hit@5"] is False
