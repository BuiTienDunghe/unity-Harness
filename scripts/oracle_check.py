"""Check a Harbor dataset's verifier through DockerTaskRuntime without a model.

For each task: start the task container exactly as an evaluation would, run the
dataset's reference solution (solution/solve.sh) in it, then grade with the
task's own tests. With --noop, also grade an untouched container (expected 0).
Usage:
    python scripts/oracle_check.py --dataset swebench_verified \
        --lock sweb-v-20260904 --task psf__requests-2317 [--noop]
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from frognano.config import DockerConfig, _resolve_image_digest_lock
from frognano.datasets import load_dataset
from frognano.datasets.harbor import apply_image_digest_lock
from frognano.runtimes.docker import DockerTaskRuntime


def grade(task, docker, *, solve):
    started = time.monotonic()
    runtime = DockerTaskRuntime(
        dict(task), docker, run_id="oracle" if solve else "noop"
    )
    try:
        solve_output = ""
        if solve:
            solution = Path(task["tests_dir"]).parent / "solution"
            runtime.copy_to_container(solution, "/solution")
            solve_output, code = runtime.run("bash /solution/solve.sh", timeout=1800)
            if code != 0:
                return {
                    "task": task["instance_id"],
                    "solve_exit": code,
                    "solve_tail": solve_output[-500:],
                    "ok": False,
                }
        reward, output = runtime.compute_reward()
    finally:
        runtime.close()
    expected = 1.0 if solve else 0.0
    return {
        "task": task["instance_id"],
        "mode": "oracle" if solve else "noop",
        "reward": reward,
        "expected": expected,
        "sec": round(time.monotonic() - started, 1),
        "verifier_tail": output[-300:],
        "ok": reward == expected,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", default="swebench_verified")
    parser.add_argument("--lock", default=None)
    parser.add_argument("--task", action="append", required=True)
    parser.add_argument("--noop", action="store_true")
    parser.add_argument("--cache-dir", default="~/.cache/frognano/harbor")
    args = parser.parse_args()
    tasks = load_dataset(
        args.dataset,
        cache_dir=Path(args.cache_dir).expanduser(),
        image_registry=None,
        task_ids=tuple(args.task),
    )
    if args.lock:
        tasks = apply_image_digest_lock(tasks, _resolve_image_digest_lock(args.lock))
    docker = DockerConfig(memory_limit="8G")
    results = []
    for task in tasks:
        results.append(grade(task, docker, solve=True))
        print(json.dumps(results[-1]), flush=True)
        if args.noop:
            results.append(grade(task, docker, solve=False))
            print(json.dumps(results[-1]), flush=True)
    return 0 if all(r["ok"] for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
