"""Grade coin-arena tasks with a real Unity Editor in batchmode (no model, no MCP).

    python scripts/unity_grade.py oracle --out DIR [--task ID ...] [--repeat 2]
    python scripts/unity_grade.py regrade RUN_DIR --baseline DIR/baseline.json

oracle   For every task, grade the reference solution and the untouched task.
         The solution must get reward 1 with every hidden test passing, EditMode
         and PlayMode; the untouched task must get reward 0. Writes oracle.jsonl
         and baseline.json (the hidden-test outcomes on the solved project, which
         regrade measures regressions against). --repeat grades each solution
         more than once and requires the same outcomes (PlayMode stability).
regrade  Grade the Assets/ kept for each episode of a run (Leaf-Unity, or any
         run with unity_grading enabled; trajectories/<task>/assets_seed-<n>)
         and write unity_grades.jsonl in
         the run folder, each row beside the headless grade of the same episode.
         The Editor log and result file of every grade go to RUN_DIR/unity-grade.
         An episode of a task whose verifier is Unity was graded when it ran;
         that grade is its row unless --force.

Tasks on a shared base project are graded from their materialized workspace
(frognano/datasets/workspace.py), and kept Assets/ that hold only the changed
files are rebuilt from it. `{project}` in --library-seed is replaced by each
task's project name, so each base project gets its own seed.

Needs a licensed Unity 2022.3 Editor on this machine. One Editor at a time.
The work is done in frognano/unity/grading.py, which the runner also uses when
a config has `unity_grading.enabled` (it then grades each run by itself).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from frognano.unity import grading
from frognano.unity.evaluator import UnityEvaluator

REPO = Path(__file__).resolve().parents[1]


def task_dirs(tasks: Path, wanted: list[str] | None) -> list[Path]:
    found = sorted(p for p in tasks.iterdir() if (p / "task.toml").is_file())
    if wanted:
        unknown = set(wanted) - {p.name for p in found}
        if unknown:
            raise SystemExit(f"unknown task IDs: {sorted(unknown)}")
        found = [p for p in found if p.name in wanted]
    return found


def oracle(evaluator: UnityEvaluator, args: argparse.Namespace) -> int:
    try:
        ok = grading.oracle(
            evaluator,
            task_dirs(Path(args.tasks), args.task),
            Path(args.out),
            repeat=args.repeat,
            report=_print,
        )
    except grading.SolutionError as exc:
        raise SystemExit(str(exc)) from None
    print("ORACLE_OK" if ok else "ORACLE_FAILED", flush=True)
    return 0 if ok else 1


def regrade(evaluator: UnityEvaluator, args: argparse.Namespace) -> int:
    run = Path(args.run_dir)
    results = grading.latest_results(run / "results.jsonl")
    tasks = Path(args.tasks)
    rows = grading.regrade(
        evaluator,
        run,
        results,
        {task: tasks / task for task, _ in results},
        grading.Baselines(grading.load_baselines(Path(args.baseline))),
        out=Path(args.out) if args.out else None,
        reuse=not args.force,
        report=_print,
        verifier_grades=not args.force,
    )
    counts = grading.tally(rows)
    _print(counts)
    return 0 if counts["graded"] == counts["episodes"] else 1


def _print(line: dict) -> None:
    print(json.dumps(line), flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--tasks", default=str(REPO / "tasks" / "coin-arena-headless"))
    parser.add_argument("--workspace-root", default="~/frognano-unity-workspaces/eval")
    parser.add_argument(
        "--library-seed", default=None, help="default: <workspace-root>/_library-seed"
    )
    parser.add_argument("--editor", default=None, help="path to Unity.exe")
    parser.add_argument(
        "--timeout", type=int, default=300, help="seconds per test assembly"
    )
    sub = parser.add_subparsers(dest="command", required=True)
    oracle_args = sub.add_parser(
        "oracle", help="reference solutions and untouched tasks"
    )
    oracle_args.add_argument("--out", required=True)
    oracle_args.add_argument("--task", action="append")
    oracle_args.add_argument("--repeat", type=int, default=1)
    regrade_args = sub.add_parser("regrade", help="kept Assets/ of a Leaf-Unity run")
    regrade_args.add_argument("run_dir")
    regrade_args.add_argument("--baseline", required=True)
    regrade_args.add_argument("--out", default=None)
    regrade_args.add_argument(
        "--force", action="store_true", help="grade again what is graded"
    )
    args = parser.parse_args()
    root = Path(args.workspace_root).expanduser()
    evaluator = UnityEvaluator(
        workspace_root=root,
        library_seed=(
            Path(args.library_seed) if args.library_seed else root / "_library-seed"
        ),
        editor_path=args.editor,
        timeout_sec=args.timeout,
    )
    return (
        oracle(evaluator, args)
        if args.command == "oracle"
        else regrade(evaluator, args)
    )


if __name__ == "__main__":
    sys.exit(main())
