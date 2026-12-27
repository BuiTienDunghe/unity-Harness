"""Run v7, v8-clean and vf-hehe on the same tasks of bench-v9-30, each from its own fixed commit.

    python scripts/compare_versions.py --suite stress-10 --out D:\\out
    python scripts/compare_versions.py --task b9-x10-01 b9-x10-02 --out D:\\out --dry-run

The three versions share file names and flag names but not their meaning, so they are not merged into one checkout: this
script makes one worktree per version (in --work) and starts scripts/run_matrix.py there with the version's own config.
These are the commits and settings of the comparison run of 2026-12-28; do not edit the worktrees while results are compared.

Before the first run set, for this machine:
    UNITY_EDITOR_PATH            Unity.exe of 2022.3.62f3
    FROGNANO_UNITY_WORKSPACES    a short folder, e.g. D:\\uw
    FROGNANO_MODEL_BASE_URL      default http://127.0.0.1:11434/v1
Docker must be running. An episode that has a grade is not run again, so the command can simply be repeated after a stop.
Two lanes: start it twice, with --shard 1/2 and --shard 2/2.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
BENCH = REPO / "tasks" / "bench-v9-30"
# name -> commit, config, extra arguments of run_matrix.py. vf-hehe and v8-clean carry their loop settings in the config.
VERSIONS = {
    "v7": ("63413d3", "configs/v7-heldout.yaml", ["--loop-arm", "rescue"]),
    "v8-clean": ("cfdfb9c", "configs/v8-clean.yaml", []),
    "vf-hehe": ("1eb3177", "configs/vf-hehe.yaml", []),
}
PORTS = ("6410-6454", "6455-6480")


def one(pattern: str, new: str, text: str, count: int = 1) -> str:
    text, n = re.subn(pattern, lambda _: new, text)
    if n != count:
        raise SystemExit(f"the config is not as expected: {pattern!r} found {n} times, not {count}")
    return text


def make_config(name: str, source: str, task: str, game: str, baseline: Path, lane: int) -> str:
    """The version's own config for one task; changed only in task, scene, folders, reference grades and, for v8-clean, Docker."""
    s = "dataset:" + re.split(r"(?m)^dataset:", source)[1]
    s = one(r"(?m)^task_ids:(?: \[\]\n|\n(?:  - .*\n)+)", f"task_ids:\n  - {task}\n", s)
    s = one(r"(?m)^  baseline: null.*\n", f"  baseline: {baseline.as_posix()}\n", s)
    s = one(r"(?m)^  open_scene: .*\n", f"  open_scene: Assets/Scenes/{'Play' if game == 'redrunner' else 'Main'}.unity\n", s)
    s = re.sub(r"(?m)^  package_url: .*\n", "", s)  # the version pinned in frognano/config.py
    uw = Path(os.environ["FROGNANO_UNITY_WORKSPACES"]).as_posix()
    for kind in ("s", "eval"):
        s = one(rf"(?m)^  workspace_root: .*/{kind}\s*\n", f"  workspace_root: {uw}/{kind}{lane}\n", s)
        s = one(rf"(?m)^  library_seed: .*/{kind}/_seed-\{{project\}}.*\n", f"  library_seed: {uw}/{kind}/_seed-{{project}}\n", s)
    s = one(r"(?m)^  editor_path: .*\n", "  editor_path: ${UNITY_EDITOR_PATH:-}\n", s, 2)
    s = one(r"(?m)^runtime: .*\n", "runtime: docker\n", s)
    return one(r"(?m)^  gpu_temp_pause_c: .*\n", "  gpu_temp_pause_c: ${FROGNANO_GPU_TEMP_PAUSE_C:-72}\n", s)


def worktree(name: str, commit: str, work: Path) -> Path:
    folder = work / name
    if not folder.is_dir():
        subprocess.run(["git", "-C", str(REPO), "fetch", "-q", "origin"], check=True)
        subprocess.run(["git", "-C", str(REPO), "worktree", "add", "--detach", str(folder), commit], check=True)
    git = ["git", "-C", str(folder)]
    head = subprocess.run([*git, "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout
    changed = subprocess.run([*git, "status", "--short"], check=True, capture_output=True, text=True).stdout.strip()
    if not head.startswith(commit) or changed:
        raise SystemExit(f"{folder} is not a clean checkout of {commit}")
    return folder


def graded(out: Path) -> bool:
    for file in out.rglob("results.jsonl"):
        for row in file.read_text("utf-8").splitlines():
            if row.strip() and json.loads(row).get("reward") is not None and not json.loads(row).get("error"):
                return True
    return False


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--suite", nargs="*", default=[], choices=["single-1", "multi-2-3", "stress-10"])
    parser.add_argument("--task", nargs="*", default=[])
    parser.add_argument("--versions", nargs="*", default=list(VERSIONS), choices=list(VERSIONS))
    parser.add_argument("--model", default="qwen3.5-4b")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--work", type=Path, default=REPO.parent / "compare")
    parser.add_argument("--shard", default="1/1", help="i/n: every n-th task, beginning with the i-th")
    parser.add_argument("--dry-run", action="store_true", help="write the configs and show the order, run nothing")
    args = parser.parse_args()
    for name in ("UNITY_EDITOR_PATH", "FROGNANO_UNITY_WORKSPACES"):
        if not os.environ.get(name):
            parser.error(f"set {name} first (see the top of this file)")
    out, work = args.out.resolve(), args.work.resolve()
    lane, lanes = (int(x) for x in args.shard.split("/"))
    folders = [d for d in sorted(BENCH.glob("*/b9-*")) if d.parent.name in args.suite or d.name in args.task]
    if not folders:
        parser.error("no task chosen: --suite or --task")

    # A layout every version reads: <game>/<task>, with the base game in a folder above.
    tasks = work / "tasks"
    if not (tasks / "games" / "redrunner").is_dir():
        shutil.copytree(REPO / "games" / "redrunner", tasks / "games" / "redrunner")
    reference, todo = {}, []
    for folder in folders:
        expected = json.loads((folder / "tests" / "expected.json").read_text("utf-8"))
        game = "redrunner" if expected["game"] == "redrunner" else "coin-arena-headless"
        if not (tasks / game / folder.name).is_dir():
            shutil.copytree(folder, tasks / game / folder.name)
        reference[folder.name] = expected["baseline_hidden_outcomes"]
        todo.append((folder.name, game))
    configs = out / f"configs-{lane}"
    configs.mkdir(parents=True, exist_ok=True)
    baseline = configs / "baseline.json"
    baseline.write_text(json.dumps(reference, indent=1, sort_keys=True), "utf-8")
    trees = {name: worktree(name, VERSIONS[name][0], work) for name in args.versions}

    failed = 0
    for number, (task, game) in enumerate(todo[lane - 1 :: lanes]):
        turn = number % len(args.versions)
        for name in args.versions[turn:] + args.versions[:turn]:  # the version that goes first rotates
            _, config, extra = VERSIONS[name]
            file, target = configs / f"{name}-{task}.yaml", out / name / task
            source = (trees[name] / config).read_text("utf-8")
            file.write_text(make_config(name, source, task, game, baseline, lane), "utf-8", newline="\n")
            if graded(target):
                print(f"done before: {name} {task}")
                continue
            print(f"{'would run' if args.dry_run else 'start'}: {name} {task}", flush=True)
            if args.dry_run:
                continue
            env = {**os.environ, "PYTHONPATH": str(trees[name]), "FROGNANO_LOCAL_TASKS": (tasks / game).as_posix()}
            env.setdefault("OPENAI_API_KEY", "ollama")
            env.setdefault("FROGNANO_MODEL_BASE_URL", "http://127.0.0.1:11434/v1")
            env.setdefault("FROGNANO_UNITY_PORTS", PORTS[(lane - 1) % len(PORTS)])
            command = [sys.executable, "scripts/run_matrix.py", "--config", str(file), "--out", str(target)]
            command += ["--models", args.model, "--conditions", "F4", *extra]
            code = subprocess.run(command, cwd=trees[name], env=env, check=False).returncode
            if code or not graded(target):
                failed += 1
                print(f"NO GRADE: {name} {task} (exit {code}); repeat the command to run it again", flush=True)
    print(f"finished, {failed} without a grade")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
