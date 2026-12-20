"""Unity grading of evaluation runs: the outer verifier of PLAN.md step 3.

One implementation, two callers:
- scripts/unity_grade.py: `oracle` grades every task's reference solution and
  the untouched task; `regrade` grades the kept Assets/ of a finished run.
- frognano/runner.py, with `unity_grading.enabled`: `keep_final_assets` keeps
  each episode's final Assets/ (runs with the Leaf-Unity Editor keep it
  through their session instead), and `grade_run` grades every completed
  episode once all jobs of the run have finished.
- frognano/unity/verifier.py, for a task whose verifier is Unity: grades the
  episode as soon as it ends (`grade_episode`), and `grade_run` then takes that
  grade from the trajectory instead of grading the episode again.

A task on a base project (frognano/datasets/workspace.py) keeps only the
files of Assets/ that changed (frognano/unity/kept_assets.py); the evaluator
rebuilds the full folder from the task's workspace.

Each episode is one row of unity_grades.jsonl:

    {"task", "seed", "result_status", "headless", "unity"}

`headless` is the grade the run's own verifier printed (the GRADE line of the
trajectory's test_output; None for a task whose verifier is Unity). `unity` is
a UnityGrade as a dict plus "attempts", or {"status": "error" | "skipped",
"notes": [...]} when nothing was graded.
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import tempfile
import threading
import time
import uuid
from collections.abc import Callable, Collection, Iterable, Mapping
from pathlib import Path
from typing import Any

from frognano.config import EvalConfig
from frognano.datasets.workspace import apply_overlay, task_workspace
from frognano.unity.evaluator import UnityEvaluator, UnityGrade
from frognano.unity.kept_assets import diff_base, keep_assets

logger = logging.getLogger(__name__)

Key = tuple[str, int]  # (task, seed)
Report = Callable[[dict[str, Any]], None]

GRADES_FILE = "unity_grades.jsonl"
BASELINE_CACHE = "unity_baseline.json"
EVIDENCE_DIR = "unity-grade"
NO_ASSETS = "no kept Assets"
_BRIEF_KEYS = (
    "task",
    "variant",
    "run",
    "ok",
    "status",
    "reward",
    "clean_success",
    "targets",
    "regressions",
    "compile_errors",
    "notes",
    "seconds",
)


class SolutionError(ValueError):
    """A task's reference solution is not an overlay of its Assets/ folder."""


def _ignore(line: dict[str, Any]) -> None:
    pass


# --- reference solutions and baselines ----------------------------------------


def solved_assets(task_dir: Path, scratch: Path) -> Path:
    """The task's Assets/ with the reference solution applied, in `scratch`."""
    files = task_dir / "solution" / "files"
    outside = [
        p
        for p in files.rglob("*")
        if p.is_file() and p.relative_to(files).parts[0] != "Assets"
    ]
    if outside:
        raise SolutionError(f"{task_dir.name}: solution changes files outside Assets/")
    dest = scratch / f"{task_dir.name}-solved"
    shutil.copytree(task_workspace(task_dir).path / "Assets", dest)
    apply_overlay(dest, files / "Assets")
    return dest


def solution_passes(grade: UnityGrade, first: UnityGrade | None = None) -> bool:
    """Reward 1 with every hidden test passing; on a repeat, the same outcomes."""
    return (
        grade.status == "graded"
        and grade.reward == 1.0
        and bool(grade.outcomes)
        and all(o == "passed" for o in grade.outcomes.values())
        and (first is None or grade.outcomes == first.outcomes)
    )


def oracle(
    evaluator: UnityEvaluator,
    task_dirs: Iterable[Path],
    out: Path,
    *,
    repeat: int = 1,
    report: Report = _ignore,
) -> bool:
    """Grade each task's reference solution (`repeat` times) and the untouched task.

    Writes out/oracle.jsonl, and out/baseline.json if every solution got reward
    1 with all hidden tests passing and every untouched task reward 0.
    """
    out.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, Any]] = []
    baselines: dict[str, dict[str, str]] = {}
    ok = True
    with tempfile.TemporaryDirectory(
        prefix="unity-oracle-", ignore_cleanup_errors=True
    ) as tmp:
        for task_dir in task_dirs:
            task = task_dir.name
            solved = solved_assets(task_dir, Path(tmp))
            first: UnityGrade | None = None
            for attempt in range(repeat):
                grade = evaluator.grade(
                    task_dir,
                    solved,
                    baseline=None,
                    tag=f"solution-{attempt}",
                    evidence_dir=out / "evidence" / task / f"solution-{attempt}",
                )
                good = solution_passes(grade, first)
                first = first or grade
                ok &= good
                rows.append(
                    {
                        "task": task,
                        "variant": "solution",
                        "run": attempt,
                        "ok": good,
                        **grade.to_dict(),
                    }
                )
                report(brief(rows[-1]))
            baselines[task] = first.outcomes if first else {}
            grade = evaluator.grade(
                task_dir,
                task_workspace(task_dir).path / "Assets",
                baseline=baselines[task],
                tag="noop",
                evidence_dir=out / "evidence" / task / "noop",
            )
            good = grade.status == "graded" and grade.reward == 0.0
            ok &= good
            rows.append(
                {
                    "task": task,
                    "variant": "noop",
                    "run": 0,
                    "ok": good,
                    **grade.to_dict(),
                }
            )
            report(brief(rows[-1]))
    write_lines(out / "oracle.jsonl", rows)
    if ok:
        write_baselines(out / "baseline.json", baselines)
    return ok


def load_baselines(path: Path) -> dict[str, dict[str, str]]:
    return json.loads(path.read_text(encoding="utf-8"))


def write_baselines(path: Path, baselines: Mapping[str, dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _write_text(path, json.dumps(baselines, indent=1, sort_keys=True) + "\n")


class Baselines:
    """Hidden-test outcomes on each task's solved project (a baseline.json)."""

    def __init__(self, known: Mapping[str, dict[str, str]]) -> None:
        self.known = dict(known)
        self.problems: dict[str, str] = {}

    def unavailable(self, task: str) -> bool:
        """Known to have no baseline, without grading anything."""
        return task not in self.known

    def get(self, task: str) -> dict[str, str] | None:
        return self.known.get(task)

    def problem(self, task: str) -> str:
        return self.problems.get(task, "no baseline for this task")


class SolutionBaselines(Baselines):
    """Baselines measured on each task's reference solution when first needed.

    The oracle's rule applies: only a solution with reward 1 and every hidden
    test passing gives a baseline. Those are cached in `cache`, in the format
    of baseline.json; a failure is not cached, so a later run tries again.
    """

    def __init__(
        self,
        evaluator: UnityEvaluator,
        task_dirs: Mapping[str, Path],
        *,
        cache: Path,
        evidence: Path,
        reuse: bool = True,
        attempts: int = 2,
    ) -> None:
        super().__init__(load_baselines(cache) if reuse and cache.is_file() else {})
        self.evaluator = evaluator
        self.task_dirs = task_dirs
        self.cache = cache
        self.evidence = evidence
        self.attempts = attempts
        # Episodes graded at once (unity_grading.workers) may ask for the same
        # task: its solution is graded by the first, the others wait for it.
        self._guard = threading.Lock()
        self._task_locks: dict[str, threading.Lock] = {}

    def unavailable(self, task: str) -> bool:
        return task in self.problems

    def get(self, task: str) -> dict[str, str] | None:
        with self._guard:
            lock = self._task_locks.setdefault(task, threading.Lock())
        with lock:
            return self._get(task)

    def _get(self, task: str) -> dict[str, str] | None:
        if task in self.known or task in self.problems:
            return self.known.get(task)
        try:
            grade = self._grade_solution(task)
            if not solution_passes(grade):
                self.problems[task] = (
                    "reference solution does not pass every hidden test: "
                    + json.dumps(brief(grade.to_dict()))
                )
                return None
            with self._guard:
                self.known[task] = dict(grade.outcomes)
                write_baselines(self.cache, self.known)
        except Exception as exc:  # noqa: BLE001 - becomes the episodes' rows
            logger.warning("Reference solution of %s not graded", task, exc_info=True)
            self.problems[task] = (
                f"reference solution not graded: {type(exc).__name__}: {exc}"
            )
            return None
        return self.known[task]

    def _grade_solution(self, task: str) -> UnityGrade:
        task_dir = self.task_dirs[task]
        with tempfile.TemporaryDirectory(
            prefix="unity-solution-", ignore_cleanup_errors=True
        ) as tmp:
            solved = solved_assets(task_dir, Path(tmp))
            for attempt in range(self.attempts):
                try:
                    grade = self.evaluator.grade(
                        task_dir,
                        solved,
                        baseline=None,
                        tag=f"solution-{attempt}",
                        evidence_dir=self.evidence / task / "solution",
                    )
                except Exception as exc:  # noqa: BLE001 - once more, as an episode's grade
                    # Before, one failure here (a workspace folder left by an
                    # earlier grade) left the task without a baseline for the run.
                    logger.warning(
                        "Grade of %s's solution failed", task, exc_info=True
                    )
                    grade = UnityGrade(
                        status="error", notes=[f"{type(exc).__name__}: {exc}"]
                    )
                if grade.status == "graded":
                    break
        return grade


# --- episodes -------------------------------------------------------------------


def assets_path(run_dir: Path, task: str, seed: int) -> Path:
    return run_dir / "trajectories" / task / f"assets_seed-{seed}"


def regrade(
    evaluator: UnityEvaluator,
    run_dir: Path,
    results: Mapping[Key, dict[str, Any]],
    task_dirs: Mapping[str, Path],
    baselines: Baselines,
    *,
    out: Path | None = None,
    reuse: bool = True,
    fresh: Collection[Key] = (),
    completed_only: bool = False,
    attempts: int = 2,
    report: Report = _ignore,
    verifier_grades: bool = True,
) -> list[dict[str, Any]]:
    """Grade the kept Assets/ of each episode in `results` (the latest result
    row per task and seed) and write the rows to `out`, sorted.

    With `reuse`, a row of `out` that was graded is kept when its episode has
    the same result status and is not in `fresh` (episodes run again since).
    With `completed_only`, an episode whose result is not "completed" is not
    graded; its row has status "skipped". With `verifier_grades`, an episode
    that Unity already graded as its verifier (the trajectory's `unity_grade`)
    is not graded again: that grade is its row. The file is rewritten after
    every episode, so an interrupted grading keeps what it has done.
    """
    out = out or run_dir / GRADES_FILE
    rows: dict[Key, dict[str, Any]] = {}
    if reuse:
        for key, row in read_grades(out).items():
            result = results.get(key)
            if (
                result is not None
                and key not in fresh
                and row["unity"].get("status") == "graded"
                and row.get("result_status") == result.get("status")
            ):
                rows[key] = row
    for key in sorted(results):
        if key in rows:
            continue
        task, seed = key
        result = results[key]
        trajectory = _read_json(
            run_dir / "trajectories" / task / f"trajectory_seed-{seed}.json"
        )
        verified = (trajectory or {}).get("unity_grade")
        row: dict[str, Any] = {
            "task": task,
            "seed": seed,
            "result_status": result.get("status"),
            # Its GRADE line is Unity's own: there was no headless verifier.
            "headless": None if verified else headless_grade(trajectory),
        }
        if completed_only and result.get("status") != "completed":
            row["unity"] = _not_graded(
                f"episode did not complete ({result.get('status')})", "skipped"
            )
        elif verified and verifier_grades:
            row["unity"] = verified
        else:
            row["unity"] = grade_episode(
                evaluator,
                run_dir,
                task,
                seed,
                trajectory,
                task_dirs,
                baselines,
                attempts,
            )
        rows[key] = row
        write_lines(out, [rows[k] for k in sorted(rows)])
        report(
            {
                "task": task,
                "seed": seed,
                "headless": row["headless"],
                **brief(row["unity"]),
            }
        )
    ordered = [rows[k] for k in sorted(rows)]
    write_lines(out, ordered)
    return ordered


def grade_episode(
    evaluator: UnityEvaluator,
    run_dir: Path,
    task: str,
    seed: int,
    trajectory: dict[str, Any] | None,
    task_dirs: Mapping[str, Path],
    baselines: Baselines,
    attempts: int,
) -> dict[str, Any]:
    """The `unity` value of one episode's row: its kept Assets/ graded (an
    Editor that delivers nothing is tried once more), or why not."""
    if task not in task_dirs:
        return _not_graded("task folder not found")
    if baselines.unavailable(task):
        return _not_graded(baselines.problem(task))
    kept_error = (trajectory or {}).get("final_assets_error")
    if kept_error:  # the runner's copy failed; an older copy may still be there
        return _not_graded(f"{NO_ASSETS}: {kept_error}")
    assets = assets_path(run_dir, task, seed)
    if not assets.is_dir():
        return _not_graded(NO_ASSETS)
    baseline = baselines.get(task)  # may grade the reference solution
    if baseline is None:
        return _not_graded(baselines.problem(task))
    for attempt in range(attempts):  # an Editor that delivered nothing: once more
        try:
            grade = evaluator.grade(
                task_dirs[task],
                assets,
                baseline=baseline,
                tag=f"seed{seed}-{attempt}",
                evidence_dir=run_dir / EVIDENCE_DIR / task / f"seed-{seed}",
            )
        except Exception as exc:  # noqa: BLE001 - one episode, not the run
            logger.warning(
                "Unity grade of %s seed %s failed", task, seed, exc_info=True
            )
            grade = UnityGrade(status="error", notes=[f"{type(exc).__name__}: {exc}"])
        if grade.status == "graded":
            break
    return {"attempts": attempt + 1, **grade.to_dict()}


def _not_graded(note: str, status: str = "error") -> dict[str, Any]:
    return {"status": status, "notes": [note]}


def headless_grade(trajectory: dict[str, Any] | None) -> dict[str, Any] | None:
    """Reward and clean_success the headless verifier gave this episode."""
    if not trajectory:
        return None
    lines = re.findall(r"GRADE (\{.*\})", str(trajectory.get("test_output") or ""))
    if not lines:
        return None
    try:
        grade = json.loads(lines[-1])
    except ValueError:
        return None
    return {
        "reward": grade.get("reward"),
        "clean_success": grade.get("clean_success"),
        "regressions": grade.get("regressions"),
        "not_evaluated": grade.get("not_evaluated_headless"),
    }


def tally(rows: list[dict[str, Any]]) -> dict[str, int]:
    """Counts over all rows, as scripts/unity_grade.py regrade prints them."""
    graded = [r for r in rows if r["unity"].get("status") == "graded"]
    return {
        "episodes": len(rows),
        "graded": len(graded),
        "unity_reward_1": sum(r["unity"]["reward"] == 1.0 for r in graded),
        "unity_clean": sum(bool(r["unity"]["clean_success"]) for r in graded),
        "headless_reward_1": sum(
            (r["headless"] or {}).get("reward") == 1.0 for r in rows
        ),
        "headless_clean": sum(
            bool((r["headless"] or {}).get("clean_success")) for r in rows
        ),
    }


def run_counts(rows: list[dict[str, Any]]) -> dict[str, int]:
    """Counts for summary.json, over the completed episodes only.

    Failed episodes are not graded (the baseline arm keeps nothing for them),
    so they are left out here as they are of `resolved`. unity_errors counts
    completed episodes without a Unity score; unity_no_assets is the part of
    them that had no kept Assets/ to grade.
    """
    completed = [r for r in rows if r.get("result_status") == "completed"]
    graded = [r for r in completed if r["unity"].get("status") == "graded"]
    errors = [r for r in completed if r["unity"].get("status") != "graded"]
    return {
        "unity_graded": len(graded),
        "unity_errors": len(errors),
        "unity_no_assets": sum(
            str((r["unity"].get("notes") or [""])[0]).startswith(NO_ASSETS)
            for r in errors
        ),
        "unity_reward_1": sum(r["unity"].get("reward") == 1.0 for r in graded),
        "unity_clean_success": sum(
            bool(r["unity"].get("clean_success")) for r in graded
        ),
    }


def brief(row: dict[str, Any]) -> dict[str, Any]:
    short = {key: row[key] for key in _BRIEF_KEYS if key in row}
    short["tests"] = len(row.get("outcomes") or {})
    return short


# --- files --------------------------------------------------------------------


def latest_results(path: Path) -> dict[Key, dict[str, Any]]:
    """The last result row of each (task, seed) in a results.jsonl."""
    latest = {}
    for row in _read_lines(path):
        latest[(str(row["instance_id"]), int(row.get("seed", 0)))] = row
    return latest


def read_grades(path: Path) -> dict[Key, dict[str, Any]]:
    return {(str(row["task"]), int(row["seed"])): row for row in _read_lines(path)}


def write_lines(path: Path, rows: list[dict[str, Any]]) -> None:
    _write_text(path, "".join(json.dumps(row) + "\n" for row in rows))


def _write_text(path: Path, text: str) -> None:
    """Write in one step: an interrupted write leaves the old file whole."""
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    temporary.write_text(text, encoding="utf-8", newline="\n")
    temporary.replace(path)


def _read_lines(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


# --- the runner's two hooks -----------------------------------------------------


def keep_final_assets(runtime: Any, dest: Path, trajectory: dict[str, Any]) -> None:
    """Copy <repo_path>/Assets out of the task container to `dest`.

    For runs without the Leaf-Unity Editor, whose session keeps its own copy.
    The runner calls this after the verifier and before the container closes;
    an earlier copy (from an attempt that was retried, or an earlier run) is
    replaced. For a task on a base project only the files that changed are
    kept (frognano/unity/kept_assets.py). Never raises: the outcome goes into
    the trajectory, as final_assets (the folder name) or final_assets_error,
    and the episode's result stands either way.
    """
    try:
        copy = getattr(runtime, "copy_from_container", None)
        if copy is None:
            raise NotImplementedError(
                f"{type(runtime).__name__} cannot copy files out of its container"
            )
        if dest.exists():
            shutil.rmtree(dest)
        repo = str(runtime.task["repo_path"]).rstrip("/")
        tests_dir = runtime.task.get("tests_dir")
        base = diff_base(Path(str(tests_dir)).parent) if tests_dir else None
        if base is None:
            copy(f"{repo}/Assets", dest)
        else:
            full = dest.parent / f".{dest.name}.full-{uuid.uuid4().hex[:8]}"
            try:
                copy(f"{repo}/Assets", full)
                keep_assets(full, dest, base=base[0], key=base[1])
            finally:
                shutil.rmtree(full, ignore_errors=True)
        trajectory["final_assets"] = dest.name
    except Exception as exc:  # noqa: BLE001 - see the docstring
        logger.warning("Could not keep the final Assets in %s", dest, exc_info=True)
        trajectory["final_assets"] = None
        trajectory["final_assets_error"] = f"{type(exc).__name__}: {exc}"
        # No partial copy; grading also reads the error from the trajectory.
        shutil.rmtree(dest, ignore_errors=True)


def grade_run(
    config: EvalConfig,
    tasks: Iterable[dict[str, Any]],
    results: Iterable[dict[str, Any]],
    *,
    ran: Collection[Key] = (),
) -> dict[str, Any]:
    """Grade the completed episodes of a finished run; counts for summary.json.

    `results` are the run's latest result rows, `ran` the (task, seed) pairs
    run by this invocation (their earlier grades are not reused). Writes
    <output_dir>/unity_grades.jsonl and, without `unity_grading.baseline`,
    <output_dir>/unity_baseline.json. Never raises: a failure is logged and
    returned as unity_grading_error, and the run's other results stand.
    """
    started = time.monotonic()
    output_dir = config.output_dir.expanduser()
    settings = config.unity_grading
    try:
        evaluator = UnityEvaluator.from_config(settings)
        task_dirs = {
            str(task["instance_id"]): Path(str(task["tests_dir"])).parent
            for task in tasks
            if task.get("tests_dir")
        }
        baselines: Baselines
        if settings.baseline is not None:
            baselines = Baselines(load_baselines(settings.baseline.expanduser()))
        else:
            baselines = SolutionBaselines(
                evaluator,
                task_dirs,
                cache=output_dir / BASELINE_CACHE,
                evidence=output_dir / EVIDENCE_DIR,
                reuse=config.resume,
            )
        episodes = {
            (str(row["instance_id"]), int(row.get("seed", 0))): row for row in results
        }
        logger.info("Grading %d episodes with Unity", len(episodes))
        rows = regrade(
            evaluator,
            output_dir,
            episodes,
            task_dirs,
            baselines,
            reuse=config.resume,
            fresh=set(ran),
            completed_only=True,
            report=lambda line: logger.info("Unity grade %s", json.dumps(line)),
        )
        counts: dict[str, Any] = run_counts(rows)
    except Exception as exc:  # noqa: BLE001 - see the docstring
        logger.exception("Unity grading failed; the run's results stand")
        counts = {"unity_grading_error": f"{type(exc).__name__}: {exc}"}
    counts["unity_grading_sec"] = round(time.monotonic() - started, 1)
    return counts
