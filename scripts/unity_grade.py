"""Grade coin-arena tasks with a real Unity Editor in batchmode (no model, no MCP).

    python scripts/unity_grade.py oracle --out DIR [--task ID ...] [--repeat 2]
    python scripts/unity_grade.py regrade RUN_DIR --baseline DIR/baseline.json

oracle   For every task, grade the reference solution and the untouched task.
         The solution must get reward 1 with every hidden test passing, EditMode
         and PlayMode; the untouched task must get reward 0. Writes oracle.jsonl
         and baseline.json (the hidden-test outcomes on the solved project, which
         regrade measures regressions against). --repeat grades each solution
         more than once and requires the same outcomes (PlayMode stability).
regrade  Grade the Assets/ kept for each episode of a Leaf-Unity run
         (trajectories/<task>/assets_seed-<n>) and write unity_grades.jsonl in
         the run folder, each row beside the headless grade of the same episode.
         The Editor log and result file of every grade go to RUN_DIR/unity-grade.

Needs a licensed Unity 2022.3 Editor on this machine. One Editor at a time.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

from frognano.unity.evaluator import UnityEvaluator, UnityGrade

REPO = Path(__file__).resolve().parents[1]


def task_dirs(tasks: Path, wanted: list[str] | None) -> list[Path]:
    found = sorted(p for p in tasks.iterdir() if (p / "task.toml").is_file())
    if wanted:
        unknown = set(wanted) - {p.name for p in found}
        if unknown:
            raise SystemExit(f"unknown task IDs: {sorted(unknown)}")
        found = [p for p in found if p.name in wanted]
    return found


def solved_assets(task_dir: Path, scratch: Path) -> Path:
    """The task's Assets/ with the reference solution applied, in `scratch`."""
    files = task_dir / "solution" / "files"
    outside = [
        p
        for p in files.rglob("*")
        if p.is_file() and p.relative_to(files).parts[0] != "Assets"
    ]
    if outside:
        raise SystemExit(f"{task_dir.name}: solution changes files outside Assets/")
    dest = scratch / f"{task_dir.name}-solved"
    shutil.copytree(task_dir / "workspace" / "Assets", dest)
    shutil.copytree(files / "Assets", dest, dirs_exist_ok=True)
    return dest


def oracle(evaluator: UnityEvaluator, args: argparse.Namespace) -> int:
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    rows, baselines, ok = [], {}, True
    with tempfile.TemporaryDirectory(prefix="unity-oracle-") as tmp:
        for task_dir in task_dirs(Path(args.tasks), args.task):
            task = task_dir.name
            solved = solved_assets(task_dir, Path(tmp))
            first: UnityGrade | None = None
            for attempt in range(args.repeat):
                grade = evaluator.grade(
                    task_dir,
                    solved,
                    baseline=None,
                    tag=f"solution-{attempt}",
                    evidence_dir=out / "evidence" / task / f"solution-{attempt}",
                )
                good = (
                    grade.status == "graded"
                    and grade.reward == 1.0
                    and bool(grade.outcomes)
                    and all(o == "passed" for o in grade.outcomes.values())
                    and (first is None or grade.outcomes == first.outcomes)
                )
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
                print(json.dumps(_brief(rows[-1])), flush=True)
            baselines[task] = first.outcomes if first else {}
            grade = evaluator.grade(
                task_dir,
                task_dir / "workspace" / "Assets",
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
            print(json.dumps(_brief(rows[-1])), flush=True)
    _write_lines(out / "oracle.jsonl", rows)
    if ok:
        (out / "baseline.json").write_text(
            json.dumps(baselines, indent=1, sort_keys=True) + "\n",
            encoding="utf-8",
            newline="\n",
        )
    print("ORACLE_OK" if ok else "ORACLE_FAILED", flush=True)
    return 0 if ok else 1


def regrade(evaluator: UnityEvaluator, args: argparse.Namespace) -> int:
    run = Path(args.run_dir)
    baselines = json.loads(Path(args.baseline).read_text(encoding="utf-8"))
    out = Path(args.out) if args.out else run / "unity_grades.jsonl"
    evidence = run / "unity-grade"
    done = {}
    if out.is_file() and not args.force:
        for line in out.read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                if row["unity"].get("status") == "graded":
                    done[(row["task"], row["seed"])] = row
    latest = {}
    for line in (run / "results.jsonl").read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            latest[(row["instance_id"], int(row["seed"]))] = row
    tasks = Path(args.tasks)
    rows = []
    for (task, seed), result in sorted(latest.items()):
        if (task, seed) in done:
            rows.append(done[(task, seed)])
            continue
        folder = run / "trajectories" / task
        assets = folder / f"assets_seed-{seed}"
        row = {
            "task": task,
            "seed": seed,
            "result_status": result.get("status"),
            "headless": _headless(folder / f"trajectory_seed-{seed}.json"),
        }
        if task not in baselines:
            row["unity"] = {"status": "error", "notes": ["no baseline for this task"]}
        elif not assets.is_dir():
            row["unity"] = {"status": "error", "notes": ["no kept Assets"]}
        else:
            for attempt in range(2):  # an Editor that delivered nothing: once more
                grade = evaluator.grade(
                    tasks / task,
                    assets,
                    baseline=baselines[task],
                    tag=f"seed{seed}-{attempt}",
                    evidence_dir=evidence / task / f"seed-{seed}",
                )
                if grade.status == "graded":
                    break
            row["unity"] = {"attempts": attempt + 1, **grade.to_dict()}
        rows.append(row)
        _write_lines(out, rows)
        print(
            json.dumps(
                {
                    "task": task,
                    "seed": seed,
                    "headless": row["headless"],
                    **_brief(row["unity"]),
                }
            ),
            flush=True,
        )
    _write_lines(out, rows)
    graded = [r for r in rows if r["unity"].get("status") == "graded"]
    print(
        json.dumps(
            {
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
        ),
        flush=True,
    )
    return 0 if len(graded) == len(rows) else 1


def _headless(trajectory: Path) -> dict | None:
    """Reward and clean_success the headless verifier gave this episode."""
    if not trajectory.is_file():
        return None
    data = json.loads(trajectory.read_text(encoding="utf-8"))
    lines = re.findall(r"GRADE (\{.*\})", str(data.get("test_output") or ""))
    if not lines:
        return None
    grade = json.loads(lines[-1])
    return {
        "reward": grade.get("reward"),
        "clean_success": grade.get("clean_success"),
        "regressions": grade.get("regressions"),
        "not_evaluated": grade.get("not_evaluated_headless"),
    }


def _brief(row: dict) -> dict:
    keys = (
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
    brief = {key: row[key] for key in keys if key in row}
    brief["tests"] = len(row.get("outcomes") or {})
    return brief


def _write_lines(path: Path, rows: list[dict]) -> None:
    path.write_text(
        "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8", newline="\n"
    )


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
