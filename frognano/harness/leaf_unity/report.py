"""Statistical analysis and Markdown/JSON report generator for Leaf-Unity runs.

Supports both single-condition pilots (P5) and full multi-model, multi-condition
F0-F4 experiments (Steps 11 and 12 of PLAN.md):
- Task-level bootstrap 95% confidence intervals (10,000 resamples, matching
  docs/go-no-go-proposal.md).
- Paired task-level bootstrap hypothesis tests:
  * H0: F2 - F1 on clean_success (overall, asset, code).
  * H1: F4 - F3 on asset localization hit@k (both harness-pushed and agent-edited).
  * H2: F4 - F3 on clean_success, separated into asset tasks vs code-only tasks.
  * H3: Difference-in-differences interaction across model scale (2B vs 4B).
  * Direction B: FrogNano-4B - Qwen3.5-4B under identical harness conditions.
- Hardware-independent cost tables (tokens, reasoning chars, turns, Unity calls,
  thinking cut-offs), failure taxonomy, and Gate 2 GO/NO-GO table.
- Two arms of one matrix (the loop pilot: the P5 loop against a loop-control
  arm), paired by model, condition, task and seed (`compare_arms`).
"""

from __future__ import annotations

import json
import math
import random
import statistics
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from frognano.harness.leaf_unity.analysis import (
    classify_episode_failures,
    extract_agent_edit_locations,
    extract_token_costs,
    score_localization_dict,
)
from frognano.harness.leaf_unity.localization_metrics import (
    acceptable_locations_from_expected,
)
from frognano.harness.leaf_unity.prefab_fields import GuidIndex

BOOTSTRAP_ITERS = 10000
SYMPTOM_PAIRS_EXTRA = {
    "rr-test-c3-reset-dead": "reset-run",
    "rr-test-c3-reset-event": "reset-run",
}


def task_bootstrap_ci(
    per_task: dict[str, list[float]],
    *,
    iters: int = BOOTSTRAP_ITERS,
    seed: int = 0,
) -> tuple[float, float, float]:
    """Return `(mean_over_tasks, ci95_low, ci95_high)` resampling tasks with replacement."""
    if not per_task:
        return 0.0, 0.0, 0.0
    task_means = [statistics.fmean(vals) for vals in per_task.values() if vals]
    if not task_means:
        return 0.0, 0.0, 0.0
    point = statistics.fmean(task_means)
    rng = random.Random(seed)
    n = len(task_means)
    boots = sorted(
        statistics.fmean(rng.choice(task_means) for _ in range(n)) for _ in range(iters)
    )
    low = boots[int(0.025 * iters)]
    high = boots[min(int(0.975 * iters), iters - 1)]
    return round(point, 4), round(low, 4), round(high, 4)


def paired_task_diff_ci(
    arm_a: dict[str, list[float]],
    arm_b: dict[str, list[float]],
    *,
    iters: int = BOOTSTRAP_ITERS,
    seed: int = 0,
) -> dict[str, Any] | None:
    """Paired bootstrap CI of `mean(arm_b - arm_a)` over shared tasks."""
    shared = sorted(set(arm_a) & set(arm_b))
    if not shared:
        return None
    diffs = [statistics.fmean(arm_b[t]) - statistics.fmean(arm_a[t]) for t in shared]
    point = statistics.fmean(diffs)
    rng = random.Random(seed)
    n = len(diffs)
    boots = sorted(
        statistics.fmean(rng.choice(diffs) for _ in range(n)) for _ in range(iters)
    )
    low = boots[int(0.025 * iters)]
    high = boots[min(int(0.975 * iters), iters - 1)]
    significant = (low > 0.0) or (high < 0.0)
    return {
        "diff": round(point, 4),
        "ci95": [round(low, 4), round(high, 4)],
        "n_tasks": n,
        "significant": significant,
    }


def paired_interaction_ci(
    small_low: dict[str, list[float]],
    small_high: dict[str, list[float]],
    large_low: dict[str, list[float]],
    large_high: dict[str, list[float]],
    *,
    iters: int = BOOTSTRAP_ITERS,
    seed: int = 0,
) -> dict[str, Any] | None:
    """H3 interaction: `(small_high - small_low) - (large_high - large_low)` per task."""
    shared = sorted(set(small_low) & set(small_high) & set(large_low) & set(large_high))
    if not shared:
        return None
    diffs = [
        (statistics.fmean(small_high[t]) - statistics.fmean(small_low[t]))
        - (statistics.fmean(large_high[t]) - statistics.fmean(large_low[t]))
        for t in shared
    ]
    point = statistics.fmean(diffs)
    rng = random.Random(seed)
    n = len(diffs)
    boots = sorted(
        statistics.fmean(rng.choice(diffs) for _ in range(n)) for _ in range(iters)
    )
    low = boots[int(0.025 * iters)]
    high = boots[min(int(0.975 * iters), iters - 1)]
    return {
        "interaction_diff": round(point, 4),
        "ci95": [round(low, 4), round(high, 4)],
        "n_tasks": n,
        "significant": (low > 0.0) or (high < 0.0),
    }


def discover_run_dirs(root: Path) -> list[Path]:
    """Find every directory under `root` containing `results.jsonl`."""
    root = Path(root)
    if (root / "results.jsonl").is_file():
        return [root]
    return sorted(p.parent for p in root.rglob("results.jsonl"))


def load_experiment_episodes(
    runs_root: Path,
    *,
    tasks_dir: Path,
    base_project: Path | None = None,
) -> tuple[list[dict[str, Any]], dict[tuple[str, str], dict[str, Any]]]:
    """Load and analyze every latest `(task, seed)` episode under `runs_root`."""
    tasks_meta: dict[str, dict[str, Any]] = {}
    for tdir in sorted(tasks_dir.iterdir()):
        exp_file = tdir / "tests" / "expected.json"
        if tdir.is_dir() and exp_file.is_file():
            tasks_meta[tdir.name] = json.loads(exp_file.read_text(encoding="utf-8"))

    guids = (
        GuidIndex(base_project)
        if base_project and (base_project / "Assets").is_dir()
        else None
    )
    guid_fn = guids.path if guids is not None else None

    episodes: list[dict[str, Any]] = []
    run_summaries: dict[tuple[str, str], dict[str, Any]] = {}

    for run_dir in discover_run_dirs(runs_root):
        cfg_path = run_dir / "config.json"
        sum_path = run_dir / "summary.json"
        cfg = (
            json.loads(cfg_path.read_text(encoding="utf-8"))
            if cfg_path.is_file()
            else {}
        )
        summary = (
            json.loads(sum_path.read_text(encoding="utf-8"))
            if sum_path.is_file()
            else {}
        )

        # Optional grades map from unity_grades.jsonl if not embedded in trajectory
        grades_by_key: dict[tuple[str, int], dict[str, Any]] = {}
        grades_file = run_dir / "unity_grades.jsonl"
        if grades_file.is_file():
            for line in grades_file.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    grow = json.loads(line)
                    grades_by_key[(str(grow.get("task")), int(grow.get("seed", 0)))] = (
                        grow
                    )

        latest_rows: dict[tuple[str, int], dict[str, Any]] = {}
        for line in (
            (run_dir / "results.jsonl").read_text(encoding="utf-8").splitlines()
        ):
            if line.strip():
                row = json.loads(line)
                latest_rows[(str(row["instance_id"]), int(row.get("seed", 0)))] = row

        for (task_id, seed), row in sorted(latest_rows.items()):
            expected = tasks_meta.get(
                task_id,
                {"kind": "unknown", "difficulty": "unknown", "family": "unknown"},
            )
            traj = _load_trajectory(run_dir, row, task_id, seed)
            ext = traj.get("leaf_extension") or {}
            model_name, condition = _infer_model_and_condition(
                run_dir, runs_root, cfg, ext
            )
            run_summaries.setdefault((model_name, condition), summary)

            grade = traj.get("unity_grade") or grades_by_key.get((task_id, seed)) or {}
            reward = float(grade.get("reward", row.get("reward", 0.0)) or 0.0)
            clean = (
                bool(grade["clean_success"])
                if "clean_success" in grade
                else (reward >= 1.0 and not grade.get("regressions"))
            )

            kept_name = ext.get("final_assets") or f"assets_seed-{seed}"
            kept_dir = run_dir / "trajectories" / task_id / str(kept_name)

            def read_initial(rel_asset: str, _tid: str = task_id) -> str | None:
                overlay = tasks_dir / _tid / "workspace" / rel_asset
                if overlay.is_file():
                    return overlay.read_text(encoding="utf-8", errors="replace")
                if base_project is not None:
                    base_file = base_project / rel_asset
                    if base_file.is_file():
                        return base_file.read_text(encoding="utf-8", errors="replace")
                return None

            open_scene = (
                (cfg.get("unity") or {}).get("open_scene")
            ) or "Assets/Scenes/Play.unity"
            agent_edits = extract_agent_edit_locations(
                traj,
                kept_assets_dir=kept_dir if kept_dir.is_dir() else None,
                initial_file_reader=read_initial,
                open_scene=open_scene,
                script_guid_resolver=guid_fn,
            )
            agent_loc = score_localization_dict(agent_edits, expected)

            loc_runs = ext.get("localized_runs") or []
            first_pushed = (loc_runs[0].get("locations") or []) if loc_runs else []
            harness_loc = (
                score_localization_dict(first_pushed, expected) if loc_runs else None
            )

            acceptable = acceptable_locations_from_expected(expected)
            task_kind = str(expected.get("kind") or "unknown")
            gate2_fail, taxonomy = classify_episode_failures(
                traj,
                clean_success=clean,
                reward=reward,
                acceptable_locations=acceptable,
                agent_edits=agent_edits,
                task_kind=task_kind,
            )
            costs = extract_token_costs(traj)
            pair_tag = expected.get("pair") or SYMPTOM_PAIRS_EXTRA.get(task_id)
            # Turns loop control stopped and asked again to act; one that gave
            # no tool call ended the episode.
            commits = list((ext.get("loop_control") or {}).get("commits") or [])

            episodes.append(
                {
                    "model": model_name,
                    "condition": condition,
                    "task": task_id,
                    "seed": seed,
                    "kind": task_kind,
                    "difficulty": str(expected.get("difficulty") or "unknown"),
                    "family": str(expected.get("family") or "unknown"),
                    "pair": pair_tag,
                    "status": str(row.get("status") or "completed"),
                    "attempt": int(row.get("attempt", 1) or 1),
                    "exit_reason": str(
                        traj.get("exit_reason") or row.get("exit_reason") or "unknown"
                    ),
                    "reward": reward,
                    "clean_success": clean,
                    "regressions": list(grade.get("regressions") or []),
                    "agent_localization": agent_loc,
                    "harness_localization": harness_loc,
                    "harness_failure": gate2_fail,
                    "failure_taxonomy": taxonomy,
                    "costs": costs,
                    "timings": dict(row.get("timings") or traj.get("timings") or {}),
                    "tests_write_blocked": int(ext.get("tests_write_blocked") or 0),
                    "tests_changed": bool(ext.get("tests_changed")),
                    "loop_commits": len(commits),
                    "commits_without_action": sum(
                        1 for c in commits if not c.get("commit_tool_calls")
                    ),
                    "settings": _run_settings(cfg),
                }
            )

    return episodes, run_summaries


def build_experiment_report(
    episodes: list[dict[str, Any]],
    run_summaries: dict[tuple[str, str], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Aggregate episodes into a structured report with H0-H3 hypothesis tests."""
    run_summaries = run_summaries or {}
    groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for ep in episodes:
        groups[(ep["model"], ep["condition"])].append(ep)

    cells: list[dict[str, Any]] = []
    clean_by_arm: dict[tuple[str, str], dict[str, list[float]]] = {}
    clean_asset_by_arm: dict[tuple[str, str], dict[str, list[float]]] = {}
    clean_code_by_arm: dict[tuple[str, str], dict[str, list[float]]] = {}
    agent_hit5_asset_by_arm: dict[tuple[str, str], dict[str, list[float]]] = {}
    harness_hit5_asset_by_arm: dict[tuple[str, str], dict[str, list[float]]] = {}

    for (model, cond), eps in sorted(groups.items()):
        per_task = _group_metric(eps, lambda e: float(e["clean_success"]))
        per_task_asset = _group_metric(
            [e for e in eps if e["kind"] == "asset"],
            lambda e: float(e["clean_success"]),
        )
        per_task_code = _group_metric(
            [e for e in eps if e["kind"] == "code"],
            lambda e: float(e["clean_success"]),
        )
        per_task_easy = _group_metric(
            [e for e in eps if e["difficulty"] == "easy"],
            lambda e: float(e["clean_success"]),
        )
        clean_by_arm[(model, cond)] = per_task
        clean_asset_by_arm[(model, cond)] = per_task_asset
        clean_code_by_arm[(model, cond)] = per_task_code
        agent_hit5_asset_by_arm[(model, cond)] = _group_metric(
            [e for e in eps if e["kind"] == "asset"],
            lambda e: float(e["agent_localization"]["fine_hit@5"]),
        )
        with_hloc = [
            e
            for e in eps
            if e["kind"] == "asset" and e["harness_localization"] is not None
        ]
        if with_hloc:
            harness_hit5_asset_by_arm[(model, cond)] = _group_metric(
                with_hloc,
                lambda e: float(e["harness_localization"]["fine_hit@5"]),
            )

        mean_all, lo_all, hi_all = task_bootstrap_ci(per_task)
        mean_easy, lo_easy, hi_easy = task_bootstrap_ci(per_task_easy)
        failed = [e for e in eps if not e["clean_success"]]
        h_fail = [e for e in failed if e["harness_failure"]]
        infra = [e for e in eps if e["status"] != "completed" or e["attempt"] > 1]
        rsum = run_summaries.get((model, cond)) or {}

        cells.append(
            {
                "model": model,
                "condition": cond,
                "episodes": len(eps),
                "n_tasks": len(per_task),
                "clean_success": {
                    "count": sum(1 for e in eps if e["clean_success"]),
                    "rate": mean_all,
                    "ci95": [lo_all, hi_all],
                },
                "reward_1_count": sum(1 for e in eps if e["reward"] >= 1.0),
                "regressions_count": sum(1 for e in eps if e["regressions"]),
                "by_kind": {
                    "code": _mean_rate([e for e in eps if e["kind"] == "code"]),
                    "asset": _mean_rate([e for e in eps if e["kind"] == "asset"]),
                },
                "easy_floor": {
                    "rate": mean_easy,
                    "ci95": [lo_easy, hi_easy],
                    "n_episodes": sum(1 for e in eps if e["difficulty"] == "easy"),
                },
                "agent_localization": {
                    "all_fine_hit@1": _bool_rate(
                        eps, lambda e: e["agent_localization"]["fine_hit@1"]
                    ),
                    "all_fine_hit@5": _bool_rate(
                        eps, lambda e: e["agent_localization"]["fine_hit@5"]
                    ),
                    "asset_fine_hit@1": _bool_rate(
                        [e for e in eps if e["kind"] == "asset"],
                        lambda e: e["agent_localization"]["fine_hit@1"],
                    ),
                    "asset_fine_hit@5": _bool_rate(
                        [e for e in eps if e["kind"] == "asset"],
                        lambda e: e["agent_localization"]["fine_hit@5"],
                    ),
                    "code_fine_hit@5": _bool_rate(
                        [e for e in eps if e["kind"] == "code"],
                        lambda e: e["agent_localization"]["fine_hit@5"],
                    ),
                },
                "harness_localization": (
                    {
                        "asset_fine_hit@1": _bool_rate(
                            with_hloc,
                            lambda e: e["harness_localization"]["fine_hit@1"],
                        ),
                        "asset_fine_hit@5": _bool_rate(
                            with_hloc,
                            lambda e: e["harness_localization"]["fine_hit@5"],
                        ),
                    }
                    if with_hloc
                    else None
                ),
                "costs_median": {
                    key: _median_num([e["costs"][key] for e in eps])
                    for key in (
                        "peak_context_tokens",
                        "reasoning_chars",
                        "n_steps",
                        "unity_tool_calls",
                    )
                },
                "thinking_cutoffs_total": sum(
                    e["costs"]["thinking_cutoffs"] for e in eps
                ),
                "timings_median": {
                    key: _median_num(
                        [e["timings"][key] for e in eps if key in e["timings"]]
                    )
                    for key in (
                        "editor_sec",
                        "llm_sec",
                        "queue_wait_sec",
                        "grade_sec",
                        "total_sec",
                    )
                },
                "sec_per_episode": rsum.get("sec_per_episode"),
                "gate2": {
                    "harness_failure_share": (
                        round(len(h_fail) / len(failed), 4) if failed else 0.0
                    ),
                    "harness_failure_count": len(h_fail),
                    "failed_count": len(failed),
                    "infra_error_share": (
                        round(len(infra) / len(eps), 4) if eps else 0.0
                    ),
                    "infra_error_count": len(infra),
                },
                "exits": dict(sorted(Counter(e["exit_reason"] for e in eps).items())),
                "taxonomy": dict(
                    Counter(
                        lbl for e in failed for lbl in e["failure_taxonomy"]
                    ).most_common()
                ),
            }
        )

    hypotheses = _evaluate_hypotheses(
        models=sorted({m for m, _ in groups}),
        conditions=sorted({c for _, c in groups}),
        clean_by_arm=clean_by_arm,
        clean_asset_by_arm=clean_asset_by_arm,
        clean_code_by_arm=clean_code_by_arm,
        agent_hit5_asset_by_arm=agent_hit5_asset_by_arm,
        harness_hit5_asset_by_arm=harness_hit5_asset_by_arm,
    )
    gate2_verdict = _evaluate_gate2(cells)

    return {
        "total_episodes": len(episodes),
        "cells": cells,
        "hypotheses": hypotheses,
        "gate2": gate2_verdict,
    }


def _evaluate_hypotheses(
    *,
    models: list[str],
    conditions: list[str],
    clean_by_arm: dict[tuple[str, str], dict[str, list[float]]],
    clean_asset_by_arm: dict[tuple[str, str], dict[str, list[float]]],
    clean_code_by_arm: dict[tuple[str, str], dict[str, list[float]]],
    agent_hit5_asset_by_arm: dict[tuple[str, str], dict[str, list[float]]],
    harness_hit5_asset_by_arm: dict[tuple[str, str], dict[str, list[float]]],
) -> dict[str, Any]:
    h0: dict[str, Any] = {}
    h1: dict[str, Any] = {}
    h2: dict[str, Any] = {}

    for m in models:
        if (m, "F1") in clean_by_arm and (m, "F2") in clean_by_arm:
            h0[m] = {
                "overall_F2_minus_F1": paired_task_diff_ci(
                    clean_by_arm[(m, "F1")], clean_by_arm[(m, "F2")]
                ),
                "asset_F2_minus_F1": paired_task_diff_ci(
                    clean_asset_by_arm[(m, "F1")], clean_asset_by_arm[(m, "F2")]
                ),
                "code_F2_minus_F1": paired_task_diff_ci(
                    clean_code_by_arm[(m, "F1")], clean_code_by_arm[(m, "F2")]
                ),
            }
        if (m, "F3") in clean_by_arm and (m, "F4") in clean_by_arm:
            h1[m] = {
                "agent_asset_hit5_F4_minus_F3": paired_task_diff_ci(
                    agent_hit5_asset_by_arm[(m, "F3")],
                    agent_hit5_asset_by_arm[(m, "F4")],
                ),
                "harness_asset_hit5_F4_minus_F3": (
                    paired_task_diff_ci(
                        harness_hit5_asset_by_arm[(m, "F3")],
                        harness_hit5_asset_by_arm[(m, "F4")],
                    )
                    if (m, "F3") in harness_hit5_asset_by_arm
                    and (m, "F4") in harness_hit5_asset_by_arm
                    else None
                ),
            }
            h2[m] = {
                "asset_clean_F4_minus_F3": paired_task_diff_ci(
                    clean_asset_by_arm[(m, "F3")], clean_asset_by_arm[(m, "F4")]
                ),
                "code_clean_F4_minus_F3": paired_task_diff_ci(
                    clean_code_by_arm[(m, "F3")], clean_code_by_arm[(m, "F4")]
                ),
                "overall_clean_F4_minus_F3": paired_task_diff_ci(
                    clean_by_arm[(m, "F3")], clean_by_arm[(m, "F4")]
                ),
            }

    # H3: 2B vs 4B interaction (e.g. qwen*2b vs qwen*4b)
    h3: list[dict[str, Any]] = []
    small_models = [m for m in models if "2b" in m.lower()]
    large_models = [
        m for m in models if "4b" in m.lower() and "frognano" not in m.lower()
    ]
    for sm in small_models:
        for lg in large_models:
            for c_low, c_high in (("F1", "F4"), ("F1", "F2"), ("F3", "F4")):
                if all(
                    (mdl, cnd) in clean_by_arm
                    for mdl in (sm, lg)
                    for cnd in (c_low, c_high)
                ):
                    inter = paired_interaction_ci(
                        clean_by_arm[(sm, c_low)],
                        clean_by_arm[(sm, c_high)],
                        clean_by_arm[(lg, c_low)],
                        clean_by_arm[(lg, c_high)],
                    )
                    if inter:
                        h3.append(
                            {
                                "small_model": sm,
                                "large_model": lg,
                                "contrast": f"({c_high} - {c_low})",
                                **inter,
                            }
                        )

    # Direction B: FrogNano-4B vs Qwen3.5-4B (same backbone, RL post-training effect)
    direction_b: list[dict[str, Any]] = []
    frog_models = [m for m in models if "frognano" in m.lower()]
    qwen4_models = [m for m in models if "qwen" in m.lower() and "4b" in m.lower()]
    for fm in frog_models:
        for qm in qwen4_models:
            for cond in conditions:
                if (qm, cond) in clean_by_arm and (fm, cond) in clean_by_arm:
                    diff = paired_task_diff_ci(
                        clean_by_arm[(qm, cond)], clean_by_arm[(fm, cond)]
                    )
                    if diff:
                        direction_b.append(
                            {
                                "post_trained": fm,
                                "base_model": qm,
                                "condition": cond,
                                **diff,
                            }
                        )

    return {
        "H0_F2_vs_F1": h0,
        "H1_F4_vs_F3_localization": h1,
        "H2_F4_vs_F3_repair": h2,
        "H3_scale_interaction": h3,
        "DirectionB_post_training": direction_b,
    }


def _evaluate_gate2(cells: list[dict[str, Any]]) -> dict[str, Any]:
    if not cells:
        return {}
    best = max(cells, key=lambda c: c["clean_success"]["rate"])
    floor_ok = (
        best["easy_floor"]["rate"] >= 0.20 and best["easy_floor"]["ci95"][0] > 0.0
    )
    ceil_all_ok = best["clean_success"]["rate"] <= 0.80
    best_asset = best["by_kind"]["asset"]
    ceil_asset_ok = best_asset is None or best_asset <= 0.80
    worst_harness = max(c["gate2"]["harness_failure_share"] for c in cells)
    worst_infra = max(c["gate2"]["infra_error_share"] for c in cells)
    return {
        "best_arm": f"{best['model']} / {best['condition']}",
        "floor_easy_go": floor_ok,
        "ceiling_overall_go": ceil_all_ok,
        "ceiling_asset_go": ceil_asset_ok,
        "harness_failures_go": worst_harness <= 0.30,
        "infra_errors_go": worst_infra <= 0.05,
        "worst_harness_failure_share": worst_harness,
        "worst_infra_error_share": worst_infra,
    }


def render_experiment_markdown(report: dict[str, Any]) -> str:
    """Render a publication-ready Markdown summary from `build_experiment_report`."""
    lines = [
        "# Leaf-Unity Experiment Report",
        "",
        f"Total episodes analyzed: **{report['total_episodes']}**.",
        "",
        "## 1. Repair Success (`clean_success`, 95% Task-Bootstrap CI)",
        "",
        "| Model | Condition | Episodes | Clean Success (95% CI) | Code | Asset | Easy Floor (95% CI) | Regressions |",
        "|---|---|---:|---|---:|---:|---|---:|",
    ]
    for c in report["cells"]:
        cs = c["clean_success"]
        ef = c["easy_floor"]
        lines.append(
            f"| {c['model']} | {c['condition']} | {c['episodes']} | "
            f"{_pct(cs['rate'])} ([{_pct(cs['ci95'][0])}, {_pct(cs['ci95'][1])}]) | "
            f"{_pct(c['by_kind']['code'])} | {_pct(c['by_kind']['asset'])} | "
            f"{_pct(ef['rate'])} ([{_pct(ef['ci95'][0])}, {_pct(ef['ci95'][1])}]) | "
            f"{c['regressions_count']} |"
        )

    lines += [
        "",
        "## 2. Fault Localization (`fine_hit@k`)",
        "",
        "| Model | Condition | Agent Edit All@1 | Agent Edit All@5 | Agent Edit Asset@1 | Agent Edit Asset@5 | Harness Pushed Asset@5 |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for c in report["cells"]:
        al = c["agent_localization"]
        hl = c["harness_localization"]
        h_a5 = _pct(hl["asset_fine_hit@5"]) if hl else "–"
        lines.append(
            f"| {c['model']} | {c['condition']} | "
            f"{_pct(al['all_fine_hit@1'])} | {_pct(al['all_fine_hit@5'])} | "
            f"{_pct(al['asset_fine_hit@1'])} | {_pct(al['asset_fine_hit@5'])} | {h_a5} |"
        )

    lines += [
        "",
        "## 3. Hardware-Independent Cost & Stage Timings",
        "",
        "| Model | Condition | Med Context Tok | Med Reasoning Chars | Med Turns | Med Unity Calls | Thinking Cutoffs | Med LLM s | Sec/Ep |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for c in report["cells"]:
        cm = c["costs_median"]
        tm = c["timings_median"]
        spe = (
            f"{c['sec_per_episode']:.1f}"
            if isinstance(c.get("sec_per_episode"), (int, float))
            else "–"
        )
        llm_s = f"{tm['llm_sec']:.1f}" if tm.get("llm_sec") is not None else "–"
        lines.append(
            f"| {c['model']} | {c['condition']} | "
            f"{_num(cm['peak_context_tokens'])} | {_num(cm['reasoning_chars'])} | "
            f"{_num(cm['n_steps'])} | {_num(cm['unity_tool_calls'])} | "
            f"{c['thinking_cutoffs_total']} | {llm_s} | {spe} |"
        )

    hyps = report.get("hypotheses") or {}
    if any(hyps.values()):
        lines += [
            "",
            "## 4. Paired Hypothesis Tests (10,000-Task Bootstrap 95% CI)",
            "",
        ]
        for m, vals in (hyps.get("H0_F2_vs_F1") or {}).items():
            ov = vals.get("overall_F2_minus_F1")
            if ov:
                lines.append(f"- **H0 ({m}, F2 − F1 overall):** {_diff_str(ov)}")
        for m, vals in (hyps.get("H1_F4_vs_F3_localization") or {}).items():
            ag = vals.get("agent_asset_hit5_F4_minus_F3")
            if ag:
                lines.append(
                    f"- **H1 ({m}, Agent Asset fine_hit@5 F4 − F3):** {_diff_str(ag)}"
                )
            hr = vals.get("harness_asset_hit5_F4_minus_F3")
            if hr:
                lines.append(
                    f"- **H1 ({m}, Harness Asset fine_hit@5 F4 − F3):** {_diff_str(hr)}"
                )
        for m, vals in (hyps.get("H2_F4_vs_F3_repair") or {}).items():
            a_d = vals.get("asset_clean_F4_minus_F3")
            c_d = vals.get("code_clean_F4_minus_F3")
            if a_d:
                lines.append(
                    f"- **H2 ({m}, Asset clean_success F4 − F3):** {_diff_str(a_d)}"
                )
            if c_d:
                lines.append(
                    f"- **H2 ({m}, Code clean_success F4 − F3):** {_diff_str(c_d)}"
                )
        for item in hyps.get("H3_scale_interaction") or ():
            lines.append(
                f"- **H3 ({item['small_model']} vs {item['large_model']}, {item['contrast']}):** "
                f"ΔΔ = {item['interaction_diff']:+.3f} (CI [{item['ci95'][0]:+.3f}, {item['ci95'][1]:+.3f}], n={item['n_tasks']})"
            )
        for item in hyps.get("DirectionB_post_training") or ():
            lines.append(
                f"- **Direction B ({item['post_trained']} − {item['base_model']} @ {item['condition']}):** "
                f"{_diff_str(item)}"
            )

    g2 = report.get("gate2") or {}
    if g2:
        lines += [
            "",
            "## 5. Gate 2 Health & Failure Taxonomy",
            "",
            f"- Best arm: `{g2['best_arm']}`",
            f"- Easy floor GO: **{'GO' if g2['floor_easy_go'] else 'NO-GO'}**",
            f"- Overall ceiling (≤ 80%) GO: **{'GO' if g2['ceiling_overall_go'] else 'NO-GO'}**",
            f"- Asset ceiling (≤ 80%) GO: **{'GO' if g2['ceiling_asset_go'] else 'NO-GO'}**",
            f"- Harness failure share (≤ 30%): **{'GO' if g2['harness_failures_go'] else 'NO-GO'}** (max {_pct(g2['worst_harness_failure_share'])})",
            f"- Infrastructure error share (≤ 5%): **{'GO' if g2['infra_errors_go'] else 'NO-GO'}** (max {_pct(g2['worst_infra_error_share'])})",
            "",
        ]
        for c in report["cells"]:
            tax_items = (
                ", ".join(f"`{k}`: {v}" for k, v in c["taxonomy"].items()) or "none"
            )
            lines.append(
                f"- **{c['model']} / {c['condition']}** exits `{c['exits']}` — failures: {tax_items}"
            )

    return "\n".join(lines) + "\n"


# --- two arms of one matrix (loop pilot) ---------------------------------------

POOLED = "all models"
ARM_COST_KEYS = (
    "reasoning_chars",
    "completion_tokens",
    "model_request_sec",
    "n_steps",
    "thinking_cutoffs",
    "wasted_test_runs",
    "duplicate_calls",
    "peak_context_tokens",
)
ARM_TIMING_KEYS = ("llm_sec", "total_sec")
# Run settings (config.json) that two compared arms must share; only the loop
# may differ. The time limit and the temperature hold depend on the hardware
# and come from env vars, so a resume in a fresh shell can change them.
RUN_SETTING_KEYS = (
    "max_total_time_sec",
    "max_steps",
    "max_context_tokens",
    "seeds_per_task",
    "model.max_tokens_per_turn",
    "model.temperature",
    "model.extra_body",
    "model.gpu_temp_pause_c",
    "model.retry_thinking_cutoff",
    "model.max_thinking_cutoffs",
    "model.abort_thinking_loop",
    "model.thinking_budget_chars",
    "unity.edit_feedback",
    "unity.edit_reindent",
    "unity.pretest",
    "unity.value_notes",
    "unity.fixation_note",
    "unity.tool_repair",
    "unity.read_outline",
    "unity.test_reminder",
    "unity.error_hints",
    "unity.consistency",
    "unity.read_annotations",
    "unity.yaml_edit_guard",
    "unity.finding_fixes",
    "unity.strict_checks",
    "unity.new_failure_note",
    "unity.pass_note",
    "unity.localize_text_fixes",
    "unity.audit_cards",
    "unity.track_shell_changes",
    "unity.anomaly_peer_filter",
    "unity.green_minimality",
    "unity.green_minimality_revert",
    "unity.strip_unstable_fields",
    "unity.audit_rank",
    "unity.referenced_duplicate_filter",
    "unity.peer_component_template",
    "unity.compensation_note",
    "unity.no_effect_note",
    "unity.locate_answers",
    "unity.undo_refuted",
    "unity.fresh_attempt",
    "unity.fresh_attempt_max",
    "unity.fresh_attempt_restart_sec",
    "unity.fresh_attempt_exclude_waits",
    "unity.attempt_notes",
    "unity.console_frames",
    "unity.repeat_cut",
    "unity.special_values",
    "unity.line_runs",
    "unity.undo_harmful",
    "unity.clear_notes",
    "unity.idle_note",
    "unity.game_profile",
    "model.repeat_abort_as_cut",
)


def _run_settings(cfg: dict[str, Any]) -> dict[str, Any]:
    settings = {}
    for key in RUN_SETTING_KEYS:
        value: Any = cfg
        for part in key.split("."):
            value = value.get(part) if isinstance(value, dict) else None
        settings[key] = value
    return settings


def _settings_by_arm(
    control: list[dict[str, Any]], treatment: list[dict[str, Any]]
) -> dict[str, Any]:
    """Each run setting's distinct values per arm, and the settings that differ."""
    values: dict[str, dict[str, list[Any]]] = {}
    for side, episodes in (("control", control), ("treatment", treatment)):
        seen: dict[str, dict[str, Any]] = defaultdict(dict)
        for ep in episodes:
            for key, value in (ep.get("settings") or {}).items():
                seen[key][json.dumps(value, sort_keys=True)] = value
        values[side] = {key: list(found.values()) for key, found in seen.items()}

    def canonical(side: str, key: str) -> list[str]:
        found = values[side].get(key, [])
        return sorted(json.dumps(value, sort_keys=True) for value in found)

    keys = values["control"].keys() | values["treatment"].keys()
    return {
        **values,
        # Differ between the arms, or vary inside one arm (a resume in a shell
        # with other env vars).
        "differ": sorted(
            k for k in keys if canonical("control", k) != canonical("treatment", k)
        ),
        "mixed": sorted(
            k
            for k in keys
            if len(canonical("control", k)) > 1 or len(canonical("treatment", k)) > 1
        ),
    }


def mcnemar_exact_p(control_only: int, treatment_only: int) -> float | None:
    """Two-sided exact McNemar p-value from the two discordant pair counts."""
    n = control_only + treatment_only
    if n == 0:
        return None
    k = min(control_only, treatment_only)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / 2**n
    return round(min(1.0, 2.0 * tail), 4)


def compare_arms(
    control: list[dict[str, Any]],
    treatment: list[dict[str, Any]],
    *,
    control_name: str = "control",
    treatment_name: str = "treatment",
    margin: float | None = None,
    iters: int = BOOTSTRAP_ITERS,
    seed: int = 0,
) -> dict[str, Any]:
    """Two arms run on the same tasks and seeds (for example the P5 loop and a
    loop-control arm, scripts/run_matrix.py --loop-arm), from
    `load_experiment_episodes` on each arm's root.

    Episodes are paired by (model, condition, task, seed); an episode missing
    from either arm is left out and counted. Differences are treatment minus
    control, with a paired bootstrap over tasks, since the seeds of one task
    share its difficulty. Each (model, condition) is compared, and also all
    models together when there are several, which is where n is large enough
    to matter (directions report section 6). With `margin`, set before the
    run, clean_success is non-inferior when the CI's lower bound is above
    -margin.
    """
    by_key_a = {_episode_key(e): e for e in control}
    by_key_b = {_episode_key(e): e for e in treatment}
    shared = sorted(by_key_a.keys() & by_key_b.keys())
    groups: dict[tuple[str, str], list[tuple[dict, dict]]] = defaultdict(list)
    for key in shared:
        pair = (by_key_a[key], by_key_b[key])
        model, condition = key[0], key[1]
        groups[(model, condition)].append(pair)
    for condition in sorted({c for _, c in groups}):
        models = [m for m, c in groups if c == condition]
        if len(models) > 1:
            groups[(POOLED, condition)] = [
                pair for m in models for pair in groups[(m, condition)]
            ]
    order = sorted(groups, key=lambda mc: (mc[1], mc[0] == POOLED, mc[0]))
    return {
        "control": control_name,
        "treatment": treatment_name,
        "margin": margin,
        "pairs": len(shared),
        "control_only": len(by_key_a.keys() - by_key_b.keys()),
        "treatment_only": len(by_key_b.keys() - by_key_a.keys()),
        "settings": _settings_by_arm(control, treatment),
        "groups": [
            _compare_group(mc, groups[mc], margin=margin, iters=iters, seed=seed)
            for mc in order
        ],
    }


def _episode_key(ep: dict[str, Any]) -> tuple[str, str, str, int]:
    return ep["model"], ep["condition"], ep["task"], int(ep["seed"])


def _paired_metric(
    pairs: list[tuple[dict, dict]], fn: Any, *, iters: int, seed: int
) -> dict[str, Any] | None:
    by_task_a: dict[str, list[float]] = defaultdict(list)
    by_task_b: dict[str, list[float]] = defaultdict(list)
    for a, b in pairs:
        x, y = fn(a), fn(b)
        if x is None or y is None:
            continue
        by_task_a[a["task"]].append(float(x))
        by_task_b[b["task"]].append(float(y))
    if not by_task_a:
        return None
    return {
        "control_median": _median_num([v for vs in by_task_a.values() for v in vs]),
        "treatment_median": _median_num([v for vs in by_task_b.values() for v in vs]),
        "paired": paired_task_diff_ci(
            dict(by_task_a), dict(by_task_b), iters=iters, seed=seed
        ),
    }


def _compare_group(
    model_condition: tuple[str, str],
    pairs: list[tuple[dict, dict]],
    *,
    margin: float | None,
    iters: int,
    seed: int,
) -> dict[str, Any]:
    model, condition = model_condition
    clean = _paired_metric(
        pairs, lambda e: float(e["clean_success"]), iters=iters, seed=seed
    )
    diff = clean["paired"] if clean else None
    rates = {
        side: _mean_rate([pair[i] for pair in pairs])
        for i, side in enumerate(("control", "treatment"))
    }
    costs = {
        key: _paired_metric(
            pairs, lambda e, k=key: e["costs"].get(k), iters=iters, seed=seed
        )
        for key in ARM_COST_KEYS
    }
    costs.update(
        {
            key: _paired_metric(
                pairs, lambda e, k=key: e["timings"].get(k), iters=iters, seed=seed
            )
            for key in ARM_TIMING_KEYS
        }
    )
    control_only = sum(1 for a, b in pairs if a["clean_success"] > b["clean_success"])
    treatment_only = sum(1 for a, b in pairs if b["clean_success"] > a["clean_success"])
    return {
        "model": model,
        "condition": condition,
        "pairs": len(pairs),
        "n_tasks": len({a["task"] for a, _ in pairs}),
        "clean_success": {
            "control_rate": rates["control"],
            "treatment_rate": rates["treatment"],
            "diff": diff,
            "only_control_solved": control_only,
            "only_treatment_solved": treatment_only,
            "mcnemar_p": mcnemar_exact_p(control_only, treatment_only),
            "non_inferior": (
                None if margin is None or diff is None else diff["ci95"][0] > -margin
            ),
        },
        "costs": {key: value for key, value in costs.items() if value is not None},
        "loop_commits": {
            side: sum(pair[i].get("loop_commits", 0) for pair in pairs)
            for i, side in enumerate(("control", "treatment"))
        },
        "commits_without_action": {
            side: sum(pair[i].get("commits_without_action", 0) for pair in pairs)
            for i, side in enumerate(("control", "treatment"))
        },
        # As in Gate 2: not completed, or completed only on a retry. Such an
        # episode is paired as a failure, so it is counted here.
        "infra_errors": {
            side: sum(
                1
                for pair in pairs
                if pair[i].get("status", "completed") != "completed"
                or int(pair[i].get("attempt", 1)) > 1
            )
            for i, side in enumerate(("control", "treatment"))
        },
        "exits": {
            side: dict(
                sorted(Counter(pair[i]["exit_reason"] for pair in pairs).items())
            )
            for i, side in enumerate(("control", "treatment"))
        },
    }


def render_arm_comparison_markdown(comparison: dict[str, Any]) -> str:
    """Markdown for `compare_arms`."""
    a, b = comparison["control"], comparison["treatment"]
    margin = comparison["margin"]
    lines = [
        f"# Arm comparison: {b} against {a}",
        "",
        f"Episodes paired by model, condition, task and seed: **{comparison['pairs']}**"
        f" (only in {a}: {comparison['control_only']}, only in {b}: "
        f"{comparison['treatment_only']}). Δ is {b} minus {a}; 95% CI from a paired "
        "bootstrap over tasks.",
        (
            f"Non-inferiority margin, set before the run: {margin:.3f}."
            if margin is not None
            else "No non-inferiority margin was given."
        ),
        "",
    ]
    settings = comparison.get("settings") or {}
    for key in settings.get("differ", []):
        shown = {
            side: ", ".join(
                json.dumps(v, sort_keys=True) for v in settings[side].get(key, [])
            )
            or "–"
            for side in ("control", "treatment")
        }
        lines.append(
            f"**Warning:** run setting `{key}` differs: {a} {shown['control']}, "
            f"{b} {shown['treatment']}."
        )
    for key in settings.get("mixed", []):
        if key not in settings.get("differ", []):
            lines.append(f"**Warning:** run setting `{key}` varies inside an arm.")
    if settings and not settings.get("differ") and not settings.get("mixed"):
        lines.append(
            "Run settings (time limit, steps, context, sampling, temperature hold, "
            "thinking flags) are the same in both arms."
        )
    lines += [
        "",
        "## 1. Repair success (`clean_success`)",
        "",
        f"| Model | Condition | Pairs | Tasks | {a} | {b} | Δ (95% CI) | Only {a} solved "
        f"| Only {b} solved | McNemar p | Non-inferior |",
        "|---|---|---:|---:|---:|---:|---|---:|---:|---:|---|",
    ]
    for g in comparison["groups"]:
        cs = g["clean_success"]
        verdict = {None: "–", True: "yes", False: "no"}[cs["non_inferior"]]
        p_value = "–" if cs["mcnemar_p"] is None else f"{cs['mcnemar_p']:.3f}"
        lines.append(
            f"| {g['model']} | {g['condition']} | {g['pairs']} | {g['n_tasks']} | "
            f"{_pct(cs['control_rate'])} | {_pct(cs['treatment_rate'])} | "
            f"{_ci_str(cs['diff'], pct=True)} | {cs['only_control_solved']} | "
            f"{cs['only_treatment_solved']} | {p_value} | {verdict} |"
        )
    lines += [
        "",
        "## 2. Cost per episode",
        "",
        "Medians per arm; Δ is the mean paired difference.",
        "",
        f"| Model | Condition | Metric | {a} | {b} | Δ (95% CI) |",
        "|---|---|---|---:|---:|---|",
    ]
    for g in comparison["groups"]:
        for key, metric in g["costs"].items():
            lines.append(
                f"| {g['model']} | {g['condition']} | {key} | "
                f"{_num(metric['control_median'])} | {_num(metric['treatment_median'])} | "
                f"{_ci_str(metric['paired'], pct=False)} |"
            )
    lines += [
        "",
        "## 3. Loop control and exits",
        "",
        "A commit is a turn whose thinking loop control stopped and asked again to act;"
        " one without a tool call ended the episode. An infrastructure error (not"
        " completed, or completed on a retry) is paired as a failure.",
        "",
        f"| Model | Condition | Commits {a} / {b} | Without action {a} / {b} | "
        f"Infra errors {a} / {b} | Exits {a} | Exits {b} |",
        "|---|---|---|---|---|---|---|",
    ]
    for g in comparison["groups"]:
        lc, wa, ex = g["loop_commits"], g["commits_without_action"], g["exits"]
        ie = g["infra_errors"]
        lines.append(
            f"| {g['model']} | {g['condition']} | {lc['control']} / {lc['treatment']} | "
            f"{wa['control']} / {wa['treatment']} | {ie['control']} / {ie['treatment']} | "
            f"`{ex['control']}` | `{ex['treatment']}` |"
        )
    return "\n".join(lines) + "\n"


def _ci_str(d: dict[str, Any] | None, *, pct: bool) -> str:
    if d is None:
        return "–"
    scale, unit = (100.0, " pp") if pct else (1.0, "")
    low, high = (scale * v for v in d["ci95"])
    return f"{scale * d['diff']:+.1f}{unit} [{low:+.1f}, {high:+.1f}]"


# --- helpers -----------------------------------------------------------------


def _load_trajectory(
    run_dir: Path, row: dict[str, Any], task_id: str, seed: int
) -> dict[str, Any]:
    local_candidate = (
        run_dir / "trajectories" / task_id / f"trajectory_seed-{seed}.json"
    )
    if local_candidate.is_file():
        return json.loads(local_candidate.read_text(encoding="utf-8"))
    recorded = row.get("trajectory")
    if recorded and Path(str(recorded)).is_file():
        return json.loads(Path(str(recorded)).read_text(encoding="utf-8"))
    return {
        "instance_id": task_id,
        "seed": seed,
        "steps": [],
        "exit_reason": row.get("exit_reason", "unknown"),
    }


def _infer_model_and_condition(
    run_dir: Path,
    runs_root: Path,
    cfg: dict[str, Any],
    ext: dict[str, Any],
) -> tuple[str, str]:
    cond = ext.get("feedback") or ((cfg.get("unity") or {}).get("feedback"))
    parts = run_dir.relative_to(runs_root).parts if run_dir != runs_root else ()
    if not cond:
        for p in parts:
            if p.upper() in ("F0", "F1", "F2", "F3", "F4"):
                cond = p.upper()
                break
    model = str(((cfg.get("model") or {}).get("name")) or "").strip()
    if parts and not model:
        model = parts[0]
    elif (
        parts
        and parts[0].upper() not in ("F0", "F1", "F2", "F3", "F4")
        and len(parts) >= 2
    ):
        # Prefer human-readable directory slug (e.g. qwen3.5-4b) when organized by folder
        model = parts[0]
    return (model or "unknown"), (str(cond).upper() if cond else "P5/default")


def _group_metric(eps: list[dict[str, Any]], fn: Any) -> dict[str, list[float]]:
    by_task: dict[str, list[float]] = defaultdict(list)
    for e in eps:
        by_task[e["task"]].append(float(fn(e)))
    return dict(by_task)


def _mean_rate(eps: list[dict[str, Any]]) -> float | None:
    if not eps:
        return None
    by_task = _group_metric(eps, lambda e: float(e["clean_success"]))
    return round(statistics.fmean(statistics.fmean(v) for v in by_task.values()), 4)


def _bool_rate(eps: list[dict[str, Any]], fn: Any) -> float | None:
    if not eps:
        return None
    return round(sum(1 for e in eps if fn(e)) / len(eps), 4)


def _median_num(values: list[int | float]) -> float | None:
    if not values:
        return None
    return round(float(statistics.median(values)), 1)


def _pct(val: float | None) -> str:
    return "–" if val is None else f"{100.0 * val:.1f}%"


def _num(val: float | None) -> str:
    return "–" if val is None else f"{val:.0f}"


def _diff_str(d: dict[str, Any]) -> str:
    sig = "significant" if d["significant"] else "includes 0"
    return (
        f"Δ = {d['diff']:+.3f} (CI [{d['ci95'][0]:+.3f}, {d['ci95'][1]:+.3f}], "
        f"n={d['n_tasks']} tasks, {sig})"
    )
