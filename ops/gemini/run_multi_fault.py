"""Run v8 harness on tasks/multi-fault-independent/ (mf-rr-10, mf-ca-7) with a local model."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import replace
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))

import run_matrix  # noqa: E402
from frognano.config import EvalConfig, LoopConfig, UnityConfig, load_config  # noqa: E402

DATASET = REPO / "tasks" / "multi-fault-independent"
TASK_GAME = {"mf-rr-10": "redrunner", "mf-ca-7": "coin-arena"}
SCENES = {"redrunner": "Assets/Scenes/Play.unity", "coin-arena": "Assets/Scenes/Main.unity"}


def package_url(url: str) -> str:
    return UnityConfig().package_url if url.startswith("file:") and not Path(url[5:]).is_dir() else url


def config_for(base: EvalConfig, args: argparse.Namespace, game: str, ids: list[str]) -> EvalConfig:
    model = replace(base.model, name=args.model, base_url=args.base_url.rstrip("/"), tokenizer=args.tokenizer)
    return replace(
        base,
        dataset=f"local:{DATASET}",
        task_ids=tuple(ids),
        output_dir=Path(args.out) / game,
        seed=args.seed,
        model=model,
        unity=replace(base.unity, feedback="F4", open_scene=SCENES[game], package_url=package_url(base.unity.package_url)),
        unity_grading=replace(base.unity_grading, enabled=False) if args.no_grade else base.unity_grading,
        loop=LoopConfig.from_dict(run_matrix.loop_settings_for_arm("rescue", None)),
    )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--base-url", required=True)
    ap.add_argument("--tokenizer", required=True)
    ap.add_argument("--config", default=str(REPO / "configs" / "v8-multi-place.yaml"))
    ap.add_argument("--task", action="append")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--no-grade", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    base = load_config(args.config)
    wanted = args.task or ["mf-ca-7", "mf-rr-10"]
    unknown = [t for t in wanted if t not in TASK_GAME]
    if unknown:
        raise SystemExit(f"unknown tasks: {unknown}")
    from frognano.runner import run_evaluation

    for game in ("coin-arena", "redrunner"):
        ids = [t for t in wanted if TASK_GAME[t] == game]
        if not ids:
            continue
        config = config_for(base, args, game, ids)
        print(json.dumps({"game": game, "tasks": ids, "out": str(config.output_dir)}), flush=True)
        if not args.dry_run:
            print(json.dumps(run_evaluation(config), default=str), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
