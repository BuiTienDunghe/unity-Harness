"""Run a harness version on the multi-place faults with one local model (docs/harness-v8-plan.md, sections 4 and 5).

    python scripts/run_multi_place.py --out DIR --model lfm3-1.7b-q8-128k --base-url http://127.0.0.1:11555/v1 \
        --tokenizer PATH [--split dev] [--all | --task ID ...] [--config configs/v7-heldout.yaml]

Without --all or --task only the trial tasks of the split run (multi_place_dev.TRIAL). The harness settings come from
--config; what changes here is the task list, the scene of the game, the model, and the loop arm of the v7 exam
(--conditions F4 --loop-arm rescue). The two games open different scenes, so each has its own run folder,
DIR/<game>; an interrupted run goes on where it stopped.
"""

from __future__ import annotations

import argparse
import importlib
import json
import sys
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import multi_place_tasks as mp  # noqa: E402
import run_matrix  # noqa: E402

from frognano.config import EvalConfig, LoopConfig, UnityConfig, load_config  # noqa: E402

SCENES = {"redrunner": "Assets/Scenes/Play.unity", "coin-arena": "Assets/Scenes/Main.unity"}


def choose(split: str, everything: bool, named: list[str] | None) -> list[mp.MultiTask]:
    found = mp.tasks(split)
    ids = set(named or ()) or (None if everything else set(getattr(importlib.import_module(mp.SPECS[split]), "TRIAL", ())))
    unknown = sorted((ids or set()) - {t.id for t in found})
    if unknown:
        raise SystemExit(f"unknown tasks: {unknown}")
    return [t for t in found if not ids or t.id in ids]


def package_url(url: str) -> str:
    """The config's MCP package; the pinned public release where the config names a folder of another machine."""
    return UnityConfig().package_url if url.startswith("file:") and not Path(url[5:]).is_dir() else url


def config_for(base: EvalConfig, args: argparse.Namespace, game: str, ids: list[str]) -> EvalConfig:
    model = replace(base.model, name=args.model, base_url=args.base_url.rstrip("/"), tokenizer=args.tokenizer)
    return replace(
        base,
        dataset=f"local:{mp.OUT[args.split]}",
        task_ids=tuple(ids),
        output_dir=Path(args.out) / game,
        seed=args.seed,
        model=model,
        unity=replace(base.unity, feedback="F4", open_scene=SCENES[game], package_url=package_url(base.unity.package_url)),
        unity_grading=replace(base.unity_grading, enabled=False) if args.no_grade else base.unity_grading,
        loop=LoopConfig.from_dict(run_matrix.loop_settings_for_arm("rescue", None)),
    )


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--base-url", required=True)
    ap.add_argument("--tokenizer", required=True)
    ap.add_argument("--config", default=str(mp.REPO / "configs" / "v7-heldout.yaml"))
    ap.add_argument("--split", choices=sorted(mp.SPECS), default="dev")
    ap.add_argument("--task", action="append")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--no-grade", action="store_true", help="leave out the grading in a second Editor after each episode")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    base = load_config(args.config)
    chosen = choose(args.split, args.all, args.task)
    from frognano.runner import run_evaluation

    for game in SCENES:
        ids = [t.id for t in chosen if t.game == game]
        if not ids:
            continue
        config = config_for(base, args, game, ids)
        print(json.dumps({"game": game, "tasks": ids, "out": str(config.output_dir), "package": config.unity.package_url, "loop": str(config.loop)}), flush=True)
        if not args.dry_run:
            print(json.dumps(run_evaluation(config), default=str), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
