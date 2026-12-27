"""Offline integrity, anti-overfitting, verifier config, scorer, and sealing tests for tasks/bench-v9-30/."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))

import bench_v9_specs as specs  # noqa: E402
import score_bench_v9 as scorer  # noqa: E402

BENCH_ROOT = REPO / "tasks" / "bench-v9-30"


def test_task_counts_match_user_spec():
    assert len(specs.SINGLE_1_TASKS) == 15
    assert len(specs.MULTI_2_3_TASKS) == 10
    assert len(specs.STRESS_10_TASKS) == 5
    assert len(specs.ALL_TASKS) == 30
    assert len({t.id for t in specs.ALL_TASKS}) == 30


def test_fault_counts_per_suite():
    for t in specs.SINGLE_1_TASKS:
        assert t.fault_count == 1, f"{t.id} expected 1 place"
    for t in specs.MULTI_2_3_TASKS:
        assert t.fault_count in (2, 3), f"{t.id} expected 2-3 places"
    for t in specs.STRESS_10_TASKS:
        assert t.fault_count == 10, f"{t.id} expected 10 places"
        assert len(t.fault_to_targets) == 10, f"{t.id} expected 10 fault_to_targets entries"


@pytest.mark.skipif(not BENCH_ROOT.is_dir(), reason="tasks/bench-v9-30 not built yet")
def test_all_30_tasks_have_valid_harbor_layout_and_patches():
    for task in specs.ALL_TASKS:
        tdir = BENCH_ROOT / task.suite / task.id
        assert tdir.is_dir(), f"missing {tdir}"
        for req in (
            "instruction.md",
            "instruction-unity.md",
            "task.toml",
            "solution/solve.sh",
            "tests/expected.json",
            "tests/fault.patch",
            "tests/gold.patch",
        ):
            assert (tdir / req).is_file(), f"{task.id}: missing {req}"

        exp = json.loads((tdir / "tests" / "expected.json").read_text(encoding="utf-8"))
        assert exp["task"] == task.id
        assert exp["suite"] == task.suite
        assert exp["fault_count"] == task.fault_count
        assert len(exp["target_tests"]) >= 1
        assert len(exp["fault_locations"]) >= 1

        # Gold patch must be non-empty; for repair tasks fault patch must also be non-empty.
        assert (tdir / "tests" / "gold.patch").read_text(encoding="utf-8").strip()
        if task.task_kind == "repair":
            assert (tdir / "tests" / "fault.patch").read_text(encoding="utf-8").strip()

        # Verify solution files actually differ from workspace files (non-noop fix).
        sol_root = tdir / "solution" / "files"
        sol_files = [p for p in sol_root.rglob("*") if p.is_file()]
        assert sol_files, f"{task.id}: empty solution/files"
        for sf in sol_files:
            rel = sf.relative_to(sol_root).as_posix()
            ws_file = tdir / "workspace" / rel
            if ws_file.is_file():
                assert ws_file.read_bytes() != sf.read_bytes(), f"{task.id}: {rel} unchanged"


@pytest.mark.skipif(not BENCH_ROOT.is_dir(), reason="tasks/bench-v9-30 not built yet")
def test_task_toml_uses_unity_verifier_and_timeouts():
    for task in specs.ALL_TASKS:
        toml_text = (BENCH_ROOT / task.suite / task.id / "task.toml").read_text(encoding="utf-8")
        assert 'kind = "unity"' in toml_text, f"{task.id}: task.toml missing kind = \"unity\""
        if task.suite == "stress-10":
            assert "timeout_sec = 3600" in toml_text, f"{task.id}: stress-10 expected 3600s timeout"
        else:
            assert "timeout_sec = 1800" in toml_text, f"{task.id}: expected 1800s timeout"


@pytest.mark.skipif(not (BENCH_ROOT / "EXCLUSION_AUDIT.json").is_file(), reason="audit not run yet")
def test_zero_overlap_and_zero_prompt_leaks():
    audit = json.loads((BENCH_ROOT / "EXCLUSION_AUDIT.json").read_text(encoding="utf-8"))
    assert audit["passed"] is True, f"audit failed: {audit}"
    assert audit["exact_collisions_vs_exam_v7"] == []
    assert audit["exact_collisions_vs_v8_multi"] == []
    assert audit["prompt_leaks"] == []
    assert audit["untouched_file_ratio_vs_exam_v7"]["single-1"]["pct"] >= 70.0


@pytest.mark.skipif(not (BENCH_ROOT / "GATE_REPORT.json").is_file(), reason="full Unity gate not run yet")
def test_gate_report_and_complete_baselines():
    gate = json.loads((BENCH_ROOT / "GATE_REPORT.json").read_text(encoding="utf-8"))
    assert gate["total"] == 30, f"expected 30 gated tasks, got {gate['total']}"
    assert gate["passed"] == 30, f"expected 30/30 gate pass, got {gate['passed']}/{gate['total']}"
    assert gate["failed"] == 0

    for task in specs.ALL_TASKS:
        exp = json.loads((BENCH_ROOT / task.suite / task.id / "tests" / "expected.json").read_text(encoding="utf-8"))
        base = exp.get("baseline_hidden_outcomes") or {}
        vis_fail = exp.get("visible_failing_on_buggy") or []
        assert len(vis_fail) >= 1, f"{task.id}: missing visible_failing_on_buggy"
        if task.game == "redrunner":
            min_base = 63 if task.task_kind == "feature" else 62
            assert len(base) >= min_base, f"{task.id}: RedRunner baseline has {len(base)}, expected >= {min_base}"
        else:
            min_base = 20 if task.task_kind == "feature" else 19
            assert len(base) >= min_base, f"{task.id}: Coin Arena baseline has {len(base)}, expected >= {min_base}"
            assert "SceneStartsAndSpawnsPlayerWithHealth" in base
            assert "WalkingOntoCoinScoresInScene" in base
        for tname in exp["target_tests"]:
            assert tname in base, f"{task.id}: target {tname} missing from baseline_hidden_outcomes"
            assert base[tname] == "passed"


def test_scorer_parses_real_frognano_run_layout(tmp_path: Path):
    run_dir = tmp_path / "run1"
    traj_dir = run_dir / "trajectories" / "b9-x10-01"
    assets_dir = traj_dir / "assets_seed-42"
    assets_dir.mkdir(parents=True)

    # Real frognano results.jsonl
    (run_dir / "results.jsonl").write_text(
        json.dumps({"instance_id": "b9-x10-01", "seed": 42, "status": "completed", "reward": 0.0}) + "\n",
        encoding="utf-8",
    )
    # Real frognano unity_grades.jsonl
    (run_dir / "unity_grades.jsonl").write_text(
        json.dumps({
            "task": "b9-x10-01",
            "seed": 42,
            "result_status": "completed",
            "unity": {
                "status": "graded",
                "reward": 0.0,
                "clean_success": False,
                "regressions": [],
                "targets": {"T1": "passed", "T2": "passed", "T3": "passed", "T4": "failed"},
            },
        }) + "\n",
        encoding="utf-8",
    )
    # Real frognano trajectory_seed-42.json + assets diff
    (traj_dir / "trajectory_seed-42.json").write_text(
        json.dumps({
            "leaf_extension": {"final_assets": "assets_seed-42", "loop_control": {"turns": [{"phase": "after_test_pass"}]}},
            "messages": [
                {"role": "assistant", "tool_calls": [{"id": "c1", "function": {"name": "run_tests", "arguments": "{}"}}]},
                {"role": "tool", "tool_call_id": "c1", "content": "All 15 visible tests passed (failed=0)."},
            ],
        }),
        encoding="utf-8",
    )
    (assets_dir / ".frognano-assets-diff.json").write_text(
        json.dumps({"changed": [{"file": "Scripts/A.cs"}, {"file": "Scripts/C.cs"}]}),
        encoding="utf-8",
    )

    exp_map = {
        "b9-x10-01": {
            "task": "b9-x10-01",
            "suite": "stress-10",
            "game": "coin-arena",
            "fault_count": 3,
            "target_tests": ["T1", "T2", "T3", "T4"],
            "fault_locations": [{"file": "Assets/Scripts/A.cs"}, {"file": "Assets/Scripts/B.cs"}],
            "fault_to_targets": {"f1": ["T1"], "f2": ["T2"], "f3": ["T3", "T4"]},
        }
    }
    pairs = scorer.load_run_episodes(run_dir, exp_map)
    assert len(pairs) == 1
    row = scorer.score_episode(*pairs[0])
    assert row["clean_success"] is False
    assert row["milestone_pass_rate"] == 0.75
    assert row["resolved_faults"] == 2
    assert row["total_faults"] == 3
    assert row["loc_recall"] == 0.5
    assert row["loc_f1"] == 0.5
    assert row["fake_fix"] is True


@pytest.mark.skipif(not (BENCH_ROOT / "HASHES.json").is_file(), reason="seal not run yet")
def test_seal_hashes_match_disk():
    data = json.loads((BENCH_ROOT / "HASHES.json").read_text(encoding="utf-8"))
    assert data["task_count"] == 30
    assert data.get("unity_gate_passed") == 30
    recomputed = {}
    for suite in ("single-1", "multi-2-3", "stress-10"):
        sdir = BENCH_ROOT / suite
        for tdir in sorted(sdir.iterdir()):
            if not tdir.is_dir():
                continue
            th = hashlib.sha256()
            for f in sorted(tdir.rglob("*")):
                if not f.is_file():
                    continue
                rel = f.relative_to(BENCH_ROOT).as_posix()
                digest = hashlib.sha256(f.read_bytes()).hexdigest()
                th.update(rel.encode("utf-8"))
                th.update(digest.encode("utf-8"))
            recomputed[f"{suite}/{tdir.name}"] = th.hexdigest()
    assert recomputed == data["tasks"]
