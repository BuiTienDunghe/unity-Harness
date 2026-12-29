"""Run v7, v8-clean, and vf-hehe with nanbeige4.3-3b-q4-128k (on Colab Ollama)
on the 5 hardest tasks of bench-v9-30 (stress-10: b9-x10-01..05).

Uses runtime: local (no Docker Desktop required) by adding LocalHostRuntime into
the temporary v7 and vf-hehe worktrees without changing any harness logic.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(r"d:\nlp_project\unity-Harness")
BENCH_STRESS = REPO / "tasks" / "bench-v9-30" / "stress-10"
STRESS_TASKS = ["b9-x10-01", "b9-x10-02", "b9-x10-03", "b9-x10-04", "b9-x10-05"]

# Exact fixed commits from origin/main:scripts/compare_versions.py
VERSIONS = {
    "v7": ("63413d3", "configs/v7-heldout.yaml", ["--loop-arm", "rescue"]),
    "v8-clean": ("cfdfb9c", "configs/v8-clean.yaml", []),
    "vf-hehe": ("1eb3177", "configs/vf-hehe.yaml", []),
}


def one(pattern: str, new: str, text: str, count: int = 1) -> str:
    text, n = re.subn(pattern, lambda _: new, text)
    if n != count:
        raise SystemExit(f"config mismatch: {pattern!r} found {n} times, expected {count}")
    return text


def ensure_worktree_with_local_runtime(name: str, commit: str, work: Path) -> Path:
    folder = work / name
    if not folder.is_dir():
        subprocess.run(["git", "-C", str(REPO), "worktree", "add", "--detach", str(folder), commit], check=True)

    # Enable runtime: local in v7 and vf-hehe worktrees without touching harness logic.
    local_py = folder / "frognano" / "runtimes" / "local.py"
    if not local_py.is_file():
        src_local = subprocess.run(
            ["git", "-C", str(REPO), "show", "cfdfb9c:frognano/runtimes/local.py"],
            check=True, capture_output=True, text=True,
        ).stdout
        local_py.write_text(src_local, encoding="utf-8", newline="\n")

    cfg_py = folder / "frognano" / "config.py"
    cfg_txt = cfg_py.read_text(encoding="utf-8")
    if '("kubernetes", "docker")' in cfg_txt:
        cfg_txt = cfg_txt.replace('("kubernetes", "docker")', '("kubernetes", "docker", "local")')
    if 'config.runtime != "docker"' in cfg_txt:
        cfg_txt = cfg_txt.replace('config.runtime != "docker"', 'config.runtime not in ("docker", "local")')
    cfg_py.write_text(cfg_txt, encoding="utf-8", newline="\n")

    run_py = folder / "frognano" / "runner.py"
    run_txt = run_py.read_text(encoding="utf-8")
    if 'config.runtime == "local"' not in run_txt:
        target = '    if config.runtime == "docker":\n'
        insert = (
            '    if config.runtime == "local":\n'
            '        from frognano.runtimes.local import LocalHostRuntime\n\n'
            '        return LocalHostRuntime(task, run_id=run_id)\n'
        )
        assert target in run_txt, f"Could not patch runner.py in {name}"
        run_txt = run_txt.replace(target, insert + target, 1)
        run_py.write_text(run_txt, encoding="utf-8", newline="\n")

    return folder


def make_config(name: str, source: str, task: str, game: str, baseline: Path, uw: Path) -> str:
    s = "dataset:" + re.split(r"(?m)^dataset:", source)[1]
    s = one(r"(?m)^task_ids:(?: \[\]\n|\n(?:  - .*\n)+)", f"task_ids:\n  - {task}\n", s)
    s = one(r"(?m)^  baseline: null.*\n", f"  baseline: {baseline.as_posix()}\n", s)
    s = one(r"(?m)^  open_scene: .*\n", f"  open_scene: Assets/Scenes/{'Play' if game == 'redrunner' else 'Main'}.unity\n", s)
    s = re.sub(r"(?m)^  package_url: .*\n", "", s)
    uw_str = uw.as_posix()
    for kind in ("s", "eval"):
        s = one(rf"(?m)^  workspace_root: .*/{kind}\s*\n", f"  workspace_root: {uw_str}/{kind}nb\n", s)
        s = one(rf"(?m)^  library_seed: .*/{kind}/_seed-\{{project\}}.*\n", f"  library_seed: {uw_str}/{kind}/_seed-{{project}}\n", s)
    s = one(r"(?m)^  editor_path: .*\n", "  editor_path: ${UNITY_EDITOR_PATH:-}\n", s, 2)
    s = one(r"(?m)^runtime: .*\n", "runtime: local\n", s)
    # Remote Colab GPU: disable local PC nvidia-smi thermal pause!
    s = one(r"(?m)^  gpu_temp_pause_c: .*\n", "  gpu_temp_pause_c: null\n", s)
    return s


def graded(out: Path) -> bool:
    for file in out.rglob("results.jsonl"):
        for row in file.read_text("utf-8").splitlines():
            if row.strip():
                d = json.loads(row)
                if d.get("reward") is not None and not d.get("error"):
                    return True
    return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=Path(r"D:\Unity\runs\nanbeige-stress5"))
    ap.add_argument("--work", type=Path, default=Path(r"D:\Unity\uw\nb_cmp"))
    ap.add_argument("--model", default="nanbeige4.3-3b-q4-128k")
    ap.add_argument("--tokenizer", default="Nanbeige/Nanbeige4.3-3B")
    ap.add_argument("--tasks", nargs="*", default=STRESS_TASKS)
    ap.add_argument("--versions", nargs="*", default=list(VERSIONS))
    ap.add_argument("--max-time", type=int, default=1800)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    out = args.out.resolve()
    work = args.work.resolve()
    uw = Path(os.environ.get("FROGNANO_UNITY_WORKSPACES", r"D:\Unity\uw")).resolve()
    out.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)

    # Materialize stress-10 tasks in <work>/tasks/<game>/<task> with base games/redrunner above
    tasks_root = work / "tasks"
    if not (tasks_root / "games" / "redrunner").is_dir():
        shutil.copytree(REPO / "games" / "redrunner", tasks_root / "games" / "redrunner")

    reference: dict[str, dict[str, str]] = {}
    todo: list[tuple[str, str]] = []
    for tid in args.tasks:
        src_dir = BENCH_STRESS / tid
        exp = json.loads((src_dir / "tests" / "expected.json").read_text("utf-8"))
        game = "redrunner" if exp["game"] == "redrunner" else "coin-arena-headless"
        dst_dir = tasks_root / game / tid
        if not dst_dir.is_dir():
            shutil.copytree(src_dir, dst_dir)
        reference[tid] = exp["baseline_hidden_outcomes"]
        todo.append((tid, game))

    cfg_dir = out / "configs"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    baseline_path = cfg_dir / "baseline.json"
    baseline_path.write_text(json.dumps(reference, indent=1, sort_keys=True), encoding="utf-8")

    trees = {v: ensure_worktree_with_local_runtime(v, VERSIONS[v][0], work) for v in args.versions}

    failed = 0
    for idx, (tid, game) in enumerate(todo):
        turn = idx % len(args.versions)
        order = args.versions[turn:] + args.versions[:turn]
        for vname in order:
            _, cfg_rel, extra = VERSIONS[vname]
            cfg_file = cfg_dir / f"{vname}-{tid}.yaml"
            target_out = out / vname / tid
            src_cfg = (trees[vname] / cfg_rel).read_text("utf-8")
            cfg_file.write_text(make_config(vname, src_cfg, tid, game, baseline_path, uw), encoding="utf-8", newline="\n")

            if graded(target_out):
                print(f"[skip] already graded: {vname} {tid}", flush=True)
                continue
            print(f"[{'dry' if args.dry_run else 'start'}] {vname} {tid} ({game})", flush=True)
            if args.dry_run:
                continue

            env = {
                **os.environ,
                "PYTHONPATH": str(trees[vname]),
                "UNITY_EDITOR_PATH": os.environ.get("UNITY_EDITOR_PATH", r"D:\Unity\Editors\2022.3.62f3\Editor\Unity.exe"),
                "FROGNANO_UNITY_WORKSPACES": str(uw),
                "FROGNANO_LOCAL_TASKS": (tasks_root / game).as_posix(),
                "FROGNANO_MODEL_BASE_URL": os.environ.get("FROGNANO_MODEL_BASE_URL", "http://127.0.0.1:11434/v1"),
                "OPENAI_API_KEY": "ollama",
                "FROGNANO_MAX_TOTAL_TIME_SEC": str(args.max_time),
                "FROGNANO_UNITY_PORTS": "6410-6454",
            }
            cmd = [
                sys.executable, "scripts/run_matrix.py",
                "--config", str(cfg_file),
                "--out", str(target_out),
                "--models", args.model,
                "--tokenizer", args.tokenizer,
                "--conditions", "F4",
                "--no-gpu-temp-hold",
                *extra,
            ]
            t0 = time.time()
            rc = subprocess.run(cmd, cwd=trees[vname], env=env, check=False).returncode
            dt = round((time.time() - t0) / 60, 1)
            ok = rc == 0 and graded(target_out)
            if not ok:
                failed += 1
            print(f"[done] {vname} {tid}: ok={ok} rc={rc} elapsed={dt}m", flush=True)

    print(f"\nALL DONE: failed={failed}", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
