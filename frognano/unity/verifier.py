"""Unity as a task's verifier: `[verifier] kind = "unity"` in task.toml.

Such a task has nothing that grades inside its container: the runner does not
run tests/test.sh (Harbor still wants the file, so it may be a stub) and calls
`unity_reward` instead, at the point where it would grade in the container:

1. The episode's final Assets/ is kept beside the trajectory, as
   trajectories/<task>/assets_seed-<n>/ (only what changed, for a task on a
   base project). With the Leaf-Unity Editor the session is closed first, so
   the Editor has stopped before anything is copied; without it Assets/ is
   copied out of the container.
2. The Unity evaluator (frognano/unity/evaluator.py) runs every hidden test on
   it, with the settings of the config's `unity_grading` block whether or not
   that block is `enabled` (`enabled` only adds the post-run grading of every
   episode). Regressions are measured against the outcomes on the task's
   reference solution: the `unity_grading.baseline` file, or else the solution
   graded once per run and cached in <output_dir>/unity_baseline.json, the
   same cache the post-run grading uses.
3. The Unity reward is the episode's reward. The trajectory keeps the whole
   grade as `unity_grade`, and its `test_output` ends with a line
   `GRADE {...}` as the headless verifier printed, so the analysis scripts read
   it unchanged. The post-run `grade_run` takes `unity_grade` as the episode's
   row instead of grading it again.

A grade that is not "graded" (the Editor gave no result twice, no kept
Assets/, no baseline for the task) is no score: `UnityVerifierError` is raised
and the runner treats the attempt as failed, like any infrastructure error,
and tries again. After the last attempt the episode's row in results.jsonl has
status "failed", and its error lines start with "UnityVerifierError".

Up to `unity_grading.workers` Unity grades run at once in a process (one
Editor each; 1 by default, as for scripts/unity_grade.py). A task's reference
solution is still graded once: SolutionBaselines locks per task.
"""

from __future__ import annotations

import json
import logging
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from frognano.config import EvalConfig
from frognano.unity import grading

logger = logging.getLogger(__name__)

UNITY = "unity"
GRADE_KEYS = (
    "status",
    "reward",
    "clean_success",
    "compiled",
    "targets",
    "regressions",
    "compile_errors",
    "notes",
    "attempts",
    "seconds",
)


class UnityVerifierError(RuntimeError):
    """Unity gave the episode no grade; the attempt does not count."""


def unity_verified(task: dict[str, Any]) -> bool:
    return task.get("verifier_kind") == UNITY


@dataclass
class _RunGrader:
    """The evaluator and the baselines of one run, shared by its jobs."""

    config: EvalConfig
    evaluator: Any
    baselines: grading.Baselines
    task_dirs: dict[str, Path] = field(default_factory=dict)


_lock = threading.Lock()  # creating a run's grader, recording task folders
_slots: dict[int, threading.Semaphore] = {}  # per run: grades at once
_graders: dict[int, _RunGrader] = {}


def unity_reward(
    config: EvalConfig,
    task: dict[str, Any],
    seed: int,
    runtime: Any,
    extension: Any,
    trajectory: dict[str, Any],
) -> tuple[float, str]:
    """(reward, test_output) of a finished episode, graded by Unity.

    Raises UnityVerifierError when Unity gives no grade.
    """
    instance_id = str(task["instance_id"])
    output_dir = config.output_dir.expanduser()
    if getattr(extension, "session", None) is not None:
        # Leaf-Unity: stop the Editor; the session keeps Assets/ as it closes.
        extension.close()
    else:
        grading.keep_final_assets(
            runtime, grading.assets_path(output_dir, instance_id, seed), trajectory
        )
    try:
        with _lock:
            grader = _run_grader(config)
            grader.task_dirs[instance_id] = Path(str(task["tests_dir"])).parent
            slots = _slots.setdefault(
                id(config), threading.Semaphore(config.unity_grading.workers)
            )
        with slots:
            row = grading.grade_episode(
                grader.evaluator,
                output_dir,
                instance_id,
                seed,
                trajectory,
                grader.task_dirs,
                grader.baselines,
                attempts=2,
            )
    except Exception as exc:  # noqa: BLE001 - becomes the attempt's error
        logger.exception("Unity grade of %s seed %s failed", instance_id, seed)
        row = {"status": "error", "notes": [f"{type(exc).__name__}: {exc}"]}
    trajectory["unity_grade"] = row
    if row.get("status") != "graded":
        notes = "; ".join(str(note) for note in row.get("notes") or ()) or "no notes"
        raise UnityVerifierError(f"Unity gave no grade: {notes}")
    return float(row["reward"]), grade_output(row)


def grade_output(row: dict[str, Any]) -> str:
    """The verifier output of a Unity grade, ending in its GRADE line."""
    grade = {"verifier": UNITY, **{key: row.get(key) for key in GRADE_KEYS}}
    targets = row.get("targets") or {}
    passed = sum(outcome == "passed" for outcome in targets.values())
    summary = (
        f"Unity verifier: reward {row.get('reward')}, {passed}/{len(targets)} "
        f"targets passed, {len(row.get('regressions') or ())} regressions"
    )
    return f"{summary}\nGRADE {json.dumps(grade, sort_keys=True)}\n"


def _run_grader(config: EvalConfig) -> _RunGrader:
    """One per run (the runner passes every job the same config object), so
    a task's reference solution is graded once, not once per episode."""
    grader = _graders.get(id(config))
    if grader is not None and grader.config is config:
        return grader
    settings = config.unity_grading
    output_dir = config.output_dir.expanduser()
    evaluator = grading.UnityEvaluator.from_config(settings)
    task_dirs: dict[str, Path] = {}
    baselines: grading.Baselines
    if settings.baseline is not None:
        baselines = grading.Baselines(
            grading.load_baselines(settings.baseline.expanduser())
        )
    else:
        baselines = grading.SolutionBaselines(
            evaluator,
            task_dirs,
            cache=output_dir / grading.BASELINE_CACHE,
            evidence=output_dir / grading.EVIDENCE_DIR,
            reuse=config.resume,
        )
    grader = _RunGrader(config, evaluator, baselines, task_dirs)
    _graders[id(config)] = grader
    return grader
