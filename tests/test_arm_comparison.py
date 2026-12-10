"""Two arms of one matrix compared episode by episode (report.compare_arms, the
loop pilot), and scripts/report_experiment.py --treatment."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

from frognano.harness.leaf_unity.report import (
    POOLED,
    compare_arms,
    load_experiment_episodes,
    mcnemar_exact_p,
    render_arm_comparison_markdown,
)

REPO = Path(__file__).resolve().parents[1]
ITERS = 300


def _episode(model, task, seed, clean, *, reasoning=1000, condition="F2", **extra):
    costs = {
        "reasoning_chars": reasoning,
        "completion_tokens": reasoning // 3,
        "model_request_sec": reasoning / 100,
        "n_steps": 10,
        "thinking_cutoffs": 0,
        "wasted_test_runs": 1,
        "duplicate_calls": 0,
        "peak_context_tokens": 40000,
    }
    return {
        "model": model,
        "condition": condition,
        "task": task,
        "seed": seed,
        "clean_success": clean,
        "costs": costs,
        "timings": {"llm_sec": reasoning / 100, "total_sec": 300.0},
        "exit_reason": "agent" if clean else "max_turns",
        "loop_commits": extra.get("loop_commits", 0),
        "commits_without_action": extra.get("commits_without_action", 0),
    }


def _group(comparison, model, condition="F2"):
    return next(
        g
        for g in comparison["groups"]
        if g["model"] == model and g["condition"] == condition
    )


def test_episodes_pair_by_task_and_seed_and_the_rest_are_counted():
    control = [_episode("q", "t1", 0, True), _episode("q", "t1", 1, False)]
    control.append(_episode("q", "t2", 0, False))
    treatment = [_episode("q", "t1", 0, True), _episode("q", "t2", 0, True)]
    treatment.append(_episode("q", "t3", 0, True))
    comparison = compare_arms(control, treatment, iters=ITERS)
    assert comparison["pairs"] == 2
    assert comparison["control_only"] == 1
    assert comparison["treatment_only"] == 1
    group = _group(comparison, "q")
    assert group["n_tasks"] == 2
    assert group["clean_success"]["only_treatment_solved"] == 1
    assert group["clean_success"]["only_control_solved"] == 0


def test_repair_success_is_compared_per_model_and_pooled():
    control, treatment = [], []
    for model in ("qwen", "spark"):
        for t in range(4):
            for seed in range(3):
                control.append(_episode(model, f"t{t}", seed, t < 2))
                # The treatment also solves seed 0 of task t2.
                solved = t < 2 or (t == 2 and seed == 0)
                treatment.append(_episode(model, f"t{t}", seed, solved))
    comparison = compare_arms(control, treatment, iters=ITERS)
    assert [g["model"] for g in comparison["groups"]] == ["qwen", "spark", POOLED]
    qwen = _group(comparison, "qwen")["clean_success"]
    assert qwen["control_rate"] == 0.5
    assert qwen["treatment_rate"] == pytest.approx(0.5833, abs=1e-4)
    # One task of four gains a third.
    assert qwen["diff"]["diff"] == pytest.approx(1 / 12, abs=1e-4)
    assert qwen["diff"]["n_tasks"] == 4
    assert (qwen["only_control_solved"], qwen["only_treatment_solved"]) == (0, 1)
    assert qwen["mcnemar_p"] == 1.0
    pooled = _group(comparison, POOLED)
    assert pooled["pairs"] == 24
    assert pooled["clean_success"]["only_treatment_solved"] == 2
    # Clustered by task: the two models' episodes of a task count as one unit.
    assert pooled["clean_success"]["diff"]["n_tasks"] == 4


def test_non_inferiority_needs_a_margin_set_beforehand():
    control = [_episode("q", f"t{t}", s, True) for t in range(6) for s in range(3)]
    treatment = [dict(e) for e in control]
    treatment[0] = _episode("q", "t0", 0, False)
    without = compare_arms(control, treatment, iters=ITERS)
    assert _group(without, "q")["clean_success"]["non_inferior"] is None
    wide = compare_arms(control, treatment, margin=0.2, iters=ITERS)
    assert _group(wide, "q")["clean_success"]["non_inferior"] is True
    tight = compare_arms(control, treatment, margin=0.01, iters=ITERS)
    assert _group(tight, "q")["clean_success"]["non_inferior"] is False


def test_costs_are_paired_differences():
    control = [_episode("q", f"t{t}", 0, True, reasoning=4000) for t in range(5)]
    treatment = [_episode("q", f"t{t}", 0, True, reasoning=1000) for t in range(5)]
    costs = _group(compare_arms(control, treatment, iters=ITERS), "q")["costs"]
    reasoning = costs["reasoning_chars"]
    assert (reasoning["control_median"], reasoning["treatment_median"]) == (4000, 1000)
    assert reasoning["paired"]["diff"] == -3000
    # Every task drops by the same amount, so the CI is that one value.
    assert reasoning["paired"]["ci95"] == [-3000, -3000]
    assert costs["llm_sec"]["paired"]["diff"] == -30


def test_run_settings_that_differ_between_or_inside_arms_are_flagged():
    def run(limit, hold=None):
        return {"max_total_time_sec": limit, "model.gpu_temp_pause_c": hold}

    control = [_episode("q", f"t{t}", 0, True) for t in range(3)]
    treatment = [_episode("q", f"t{t}", 0, True) for t in range(3)]
    for ep in control + treatment:
        ep["settings"] = run(3000)
    same = compare_arms(control, treatment, iters=ITERS)
    assert same["settings"]["differ"] == [] and same["settings"]["mixed"] == []
    assert "are the same in both arms" in render_arm_comparison_markdown(same)

    treatment[2]["settings"] = run(1800)  # one resume without the env var
    control[0]["settings"] = run(3000, 72)
    flagged = compare_arms(control, treatment, iters=ITERS)
    assert flagged["settings"]["differ"] == [
        "max_total_time_sec",
        "model.gpu_temp_pause_c",
    ]
    assert flagged["settings"]["mixed"] == [
        "max_total_time_sec",
        "model.gpu_temp_pause_c",
    ]
    text = render_arm_comparison_markdown(flagged)
    assert "run setting `max_total_time_sec` differs: control 3000, treatment" in text


def test_infrastructure_errors_are_counted_per_arm():
    control = [_episode("q", f"t{t}", 0, True) for t in range(3)]
    treatment = [_episode("q", f"t{t}", 0, t != 1) for t in range(3)]
    treatment[1]["status"] = "error"
    control[2]["attempt"] = 2
    group = _group(compare_arms(control, treatment, iters=ITERS), "q")
    assert group["infra_errors"] == {"control": 1, "treatment": 1}


def test_mcnemar_exact_p():
    assert mcnemar_exact_p(0, 0) is None
    assert mcnemar_exact_p(0, 5) == 0.0625
    assert mcnemar_exact_p(5, 0) == 0.0625
    assert mcnemar_exact_p(3, 3) == 1.0


# --- from run directories --------------------------------------------------------


def _write_arm(root: Path, tasks_dir: Path, solved: set[str], commits: list[dict]):
    cell = root / "qwen3.5-4b" / "F2"
    cell.mkdir(parents=True)
    config = {
        "max_total_time_sec": 3000,
        "model": {"name": "qwen3.5-4b-128k-fn", "gpu_temp_pause_c": None},
        "unity": {"feedback": "F2"},
    }
    (cell / "config.json").write_text(json.dumps(config), encoding="utf-8")
    rows = []
    for task in sorted(p.name for p in tasks_dir.iterdir()):
        clean = task in solved
        tdir = cell / "trajectories" / task
        tdir.mkdir(parents=True)
        extension = {"feedback": "F2", "unity_tool_calls": 2}
        if commits:
            extension["loop_control"] = {"turns": [], "commits": commits}
        traj = {
            "instance_id": task,
            "seed": 0,
            "exit_reason": "agent" if clean else "max_turns",
            "context_tokens": 9000,
            "n_steps": 5,
            "steps": [],
            "leaf_extension": extension,
            "unity_grade": {
                "reward": float(clean),
                "clean_success": clean,
                "regressions": [],
            },
        }
        tfile = tdir / "trajectory_seed-0.json"
        tfile.write_text(json.dumps(traj), encoding="utf-8")
        row = {
            "instance_id": task,
            "seed": 0,
            "status": "completed",
            "attempt": 1,
            "reward": float(clean),
            "exit_reason": traj["exit_reason"],
            "trajectory": str(tfile),
            "timings": {"llm_sec": 40.0, "total_sec": 100.0},
        }
        rows.append(json.dumps(row))
    (cell / "results.jsonl").write_text("\n".join(rows) + "\n", encoding="utf-8")


@pytest.fixture
def two_arms(tmp_path):
    tasks_dir = tmp_path / "tasks"
    for task, kind in (("t-asset", "asset"), ("t-code", "code")):
        (tasks_dir / task / "tests").mkdir(parents=True)
        (tasks_dir / task / "tests" / "expected.json").write_text(
            json.dumps(
                {
                    "task": task,
                    "kind": kind,
                    "difficulty": "medium",
                    "family": "A2",
                    "fault_locations": [],
                    "also_acceptable_locations": [],
                }
            ),
            encoding="utf-8",
        )
    out = tmp_path / "loop-pilot-dev"
    _write_arm(out / "baseline", tasks_dir, {"t-code"}, [])
    commits = [
        {"turn": 3, "phase": "after_nav", "commit_tool_calls": 1},
        {"turn": 7, "phase": "after_nav", "commit_tool_calls": 0},
    ]
    _write_arm(out / "cap_p95", tasks_dir, {"t-code", "t-asset"}, commits)
    return tasks_dir, out


def test_two_arm_roots_compare_with_their_loop_commits(two_arms):
    tasks_dir, out = two_arms
    control, _ = load_experiment_episodes(out / "baseline", tasks_dir=tasks_dir)
    treatment, _ = load_experiment_episodes(out / "cap_p95", tasks_dir=tasks_dir)
    assert {e["loop_commits"] for e in control} == {0}
    assert {(e["loop_commits"], e["commits_without_action"]) for e in treatment} == {
        (2, 1)
    }
    comparison = compare_arms(
        control, treatment, control_name="baseline", treatment_name="cap_p95"
    )
    # The cell directory names the model (report._infer_model_and_condition).
    group = _group(comparison, "qwen3.5-4b")
    assert group["loop_commits"] == {"control": 0, "treatment": 4}
    assert group["commits_without_action"] == {"control": 0, "treatment": 2}
    markdown = render_arm_comparison_markdown(comparison)
    assert "# Arm comparison: cap_p95 against baseline" in markdown
    assert "| qwen3.5-4b | F2 | 2 | 2 | 50.0% | 100.0% | +50.0 pp" in markdown
    assert "No non-inferiority margin was given." in markdown
    assert control[0]["settings"]["max_total_time_sec"] == 3000
    assert comparison["settings"]["differ"] == []
    assert "are the same in both arms" in markdown


def test_report_experiment_compares_arms(two_arms, tmp_path, monkeypatch, capsys):
    tasks_dir, out = two_arms
    spec = importlib.util.spec_from_file_location(
        "report_experiment", REPO / "scripts" / "report_experiment.py"
    )
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    md = tmp_path / "loop-pilot.md"
    argv = ["report_experiment.py", "--runs", str(out / "baseline")]
    argv += ["--treatment", str(out / "cap_p95"), "--margin", "0.1"]
    argv += ["--tasks-dir", str(tasks_dir), "--out-md", str(md)]
    monkeypatch.setattr(sys, "argv", argv)
    script.main()
    text = md.read_text(encoding="utf-8")
    assert "Non-inferiority margin, set before the run: 0.100." in text
    assert text in capsys.readouterr().out
    monkeypatch.setattr(sys, "argv", argv[:3] + ["--margin", "0.1"])
    with pytest.raises(SystemExit):
        script.main()
