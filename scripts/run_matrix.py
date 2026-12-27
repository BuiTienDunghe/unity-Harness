"""Run or resume a multi-model x F0-F4 Leaf-Unity experiment matrix.

Pins each model alias (`qwen3.5-4b`, `spark-x2.6-4b`, `frognano-4b`, `qwen3.5-2b`)
to its verified Ollama 128k tag and Hugging Face tokenizer ID (Phase 0d / PLAN.md)
so context token accounting never silently falls back to `bytes/4`.

Writes each `(model, condition)` cell under `<out_root>/<model>/<condition>/`
with `resume: true`, and regenerates `<out_root>/report.md` and
`<out_root>/report.json` after each cell completes.

Loop control (`loop:`, frognano/harness/leaf_unity/loop_control.py) comes from
the config unless `--loop-arm` names one of the arms the G5 replay asked
(scripts/replay_states.py ARMS). The arm is then built per model from that
model's own thinking caps (`--loop-baseline MODEL=FILE`, scripts/loop_baseline.py
output), so every turn is asked with the policy and shown the view the replay
used for that arm, and `<out_root>` becomes `<out>/<arm>/`: each arm keeps its
own cells, resume state and report. A cell (model, condition) whose earlier run
in `<out_root>` had other settings is refused, since resume would count that
run's episodes as this one's. Keep the model's own thinking flags
(--retry-thinking-cutoff, --abort-thinking-loop, --thinking-budget-chars) the
same for every arm compared.

Examples:
    # Step 11: F0-F4 dev pilot
    python scripts/run_matrix.py --config configs/redrunner-unity-128k.yaml --out ../phase0/runs/f0-f4-dev --models qwen3.5-4b --conditions F0 F1 F2 F3 F4 --retry-thinking-cutoff --abort-thinking-loop

    # Loop pilot (docs/reports/reasoning-loop-context-directions-2026-12-10.md §6),
    # run before Step 11 so Step 11 runs on the locked harness: the P5 loop
    # against the arm G5 picks (<ARM>), at F2, the same tasks and seeds,
    # compared paired by task and seed (report.py compare_arms). Long runs go to
    # the Colab L4 with the same settings for every arm: no PC temperature hold
    # (FROGNANO_GPU_TEMP_PAUSE_C=, or --no-gpu-temp-hold) and
    # FROGNANO_MAX_TOTAL_TIME_SEC=3000, since the L4 decodes at about 0.6x the PC.
    python scripts/run_matrix.py --out ../phase0/runs/loop-pilot-dev --models qwen3.5-4b spark-x2.6-4b --conditions F2 --base-url <L4>/v1 --no-gpu-temp-hold --loop-arm baseline
    python scripts/run_matrix.py --out ../phase0/runs/loop-pilot-dev --models qwen3.5-4b spark-x2.6-4b --conditions F2 --base-url <L4>/v1 --no-gpu-temp-hold --loop-arm <ARM> --loop-baseline qwen3.5-4b=<G1>/baseline-qwen3.5-4b.json --loop-baseline spark-x2.6-4b=<G1>/baseline-spark-x2.6-4b.json

    # Step 12: Main experiment across all 4 models on 30 held-out test tasks
    python scripts/run_matrix.py --config configs/redrunner-test-128k.yaml --out ../phase0/runs/main-redrunner --models qwen3.5-4b frognano-4b qwen3.5-2b spark-x2.6-4b --conditions F0 F1 F2 F3 F4 --retry-thinking-cutoff --abort-thinking-loop
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sys
from dataclasses import asdict, replace
from pathlib import Path
from types import ModuleType
from typing import Any

from frognano.config import EvalConfig, LoopConfig, load_config
from frognano.harness.leaf_unity.feedback import FEEDBACK_CONDITIONS
from frognano.harness.leaf_unity.report import (
    build_experiment_report,
    load_experiment_episodes,
    render_experiment_markdown,
)
from frognano.runner import run_evaluation

# Verified Ollama 128k tags and GGUF-matched Hugging Face tokenizers (PLAN.md).
MODEL_REGISTRY: dict[str, dict[str, str]] = {
    "qwen3.5-4b": {
        "tag": "qwen3.5-4b-128k-fn",
        "tokenizer": "Qwen/Qwen3.5-4B",
    },
    "spark-x2.6-4b": {
        "tag": "spark-x2.6-4b-xht-q4-128k-fn",
        "tokenizer": "XHToken/Spark-X2.6-4B",
    },
    "frognano-4b": {
        "tag": "frognano-4b-128k-fn",
        "tokenizer": "Qwen/Qwen3.5-4B",
    },
    "qwen3.5-2b": {
        "tag": "qwen3.5-2b-128k-fn",
        "tokenizer": "Qwen/Qwen3.5-4B",
    },
}


def resolve_model_spec(
    alias_or_tag: str, explicit_tokenizer: str | None = None
) -> tuple[str, str, str]:
    """Return `(slug, served_model_tag, tokenizer_id)`."""
    key = alias_or_tag.strip()
    if key in MODEL_REGISTRY:
        entry = MODEL_REGISTRY[key]
        return key, entry["tag"], explicit_tokenizer or entry["tokenizer"]
    for slug, entry in MODEL_REGISTRY.items():
        if entry["tag"] == key:
            return slug, entry["tag"], explicit_tokenizer or entry["tokenizer"]
    if not explicit_tokenizer:
        raise ValueError(
            f"Unknown model {alias_or_tag!r}; pass --tokenizer explicitly or use one of {sorted(MODEL_REGISTRY)}"
        )
    slug = key.replace(":", "-").replace("/", "-")
    return slug, key, explicit_tokenizer


def _replay_states() -> ModuleType:
    """scripts/replay_states.py, whose ARMS are the arms G5 replayed."""
    name = "replay_states"
    if name not in sys.modules:
        path = Path(__file__).resolve().with_name("replay_states.py")
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        # Registered first: dataclasses look their module up while being created.
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def loop_settings_for_arm(arm: str, caps: dict[str, Any] | None) -> dict[str, Any]:
    """The `loop:` settings that run replay arm `arm` in live episodes.

    Built from the arm's own thinking policy and context view rather than
    restated, so the two cannot drift apart. `caps` is the model's
    `cap_options_by_phase` (scripts/loop_baseline.py); arms that cap thinking
    need it. An empty result is the P5 loop (`baseline`).
    """
    arms = _replay_states().ARMS
    if arm not in arms:
        raise ValueError(f"unknown loop arm {arm!r}; known: {list(arms)}")
    spec = arms[arm]
    if spec.cap and not caps:
        raise ValueError(
            f"loop arm {arm!r} caps thinking: give the model's "
            "--loop-baseline MODEL=FILE (scripts/loop_baseline.py output)"
        )
    settings: dict[str, Any] = {}
    policy = spec.policy(caps)
    if policy is not None:
        detector = policy.loop_detector
        settings.update(
            thinking_policy="phase",
            phase_budget_chars={
                phase: budget
                for phase, budget in policy.phase_budget_chars.items()
                if budget is not None
            },
            default_budget_chars=policy.default_budget_chars,
            commit_on_cut=policy.commit_on_cut,
            detect_loops=detector is not None,
            loop_detector=asdict(detector) if detector is not None else {},
        )
        # Only when on, so the settings (and plan files) of earlier arms are unchanged.
        if policy.avoid_repeats:
            settings["commit_avoid_repeats"] = True
    view = spec.view
    if view is not None:
        settings.update(
            context_view="mask" if view.mask_observations else "off",
            obs_window=view.obs_window,
            compact_every=view.compact_every,
            past_reasoning=view.past_reasoning,
            keep_reasoning_turns=view.keep_reasoning_turns,
        )
    return settings


def load_loop_baselines(pairs: list[str]) -> dict[str, dict[str, Any]]:
    """--loop-baseline MODEL=FILE, read as the replay reads --baseline; MODEL
    is an alias or a tag, and the result is keyed by the model's slug."""
    caps = _replay_states().load_baselines(pairs)
    # The tokenizer plays no part in the slug; a placeholder lets explicit tags through.
    return {resolve_model_spec(model, "-")[0]: value for model, value in caps.items()}


def _cell_key(entry: dict[str, Any]) -> tuple[Any, Any]:
    # A plan file belongs to one out_root, where (model, condition) names the
    # cell directory however --out was spelled (relative or absolute).
    return entry.get("model_slug"), entry.get("condition")


def check_plan_matches(
    previous: list[dict[str, Any]], plan: list[dict[str, Any]]
) -> None:
    """Refuse a cell whose earlier run in this out_root had other settings:
    `resume: true` would count that run's episodes as this one's. Settings a
    previous plan did not record are not compared."""
    before = {_cell_key(entry): entry for entry in previous}
    for entry in plan:
        old = before.get(_cell_key(entry))
        if old is None:
            continue
        new = json.loads(json.dumps(entry))
        changed = sorted(
            key
            for key in new.keys() & old.keys()
            if key != "output_dir" and new[key] != old[key]
        )
        if changed:
            raise SystemExit(
                f"{entry['output_dir']} already holds a run with other settings "
                f"({', '.join(changed)}); use another --out or --loop-arm"
            )


def merge_plans(
    previous: list[dict[str, Any]], plan: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """The plan file after this run: cells run before (other models or
    conditions) stay, this run's cells replace their earlier entries."""
    merged = {_cell_key(entry): entry for entry in previous}
    merged.update({_cell_key(entry): entry for entry in plan})
    return list(merged.values())


def build_cell_config(
    base_config: EvalConfig,
    *,
    out_root: Path,
    model_slug: str,
    model_tag: str,
    tokenizer_id: str,
    condition: str,
    base_url: str | None = None,
    retry_thinking_cutoff: bool | None = None,
    abort_thinking_loop: bool | None = None,
    max_thinking_cutoffs: int | None = None,
    thinking_budget_chars: int | None = None,
    gpu_temp_pause_c: int | None = -1,
    loop: LoopConfig | None = None,
) -> EvalConfig:
    cond = condition.strip().upper()
    if cond not in FEEDBACK_CONDITIONS:
        raise ValueError(
            f"condition must be in {FEEDBACK_CONDITIONS}, got {condition!r}"
        )

    model_updates: dict[str, Any] = {
        "name": model_tag,
        "tokenizer": tokenizer_id,
    }
    if base_url:
        model_updates["base_url"] = base_url.rstrip("/")
    if retry_thinking_cutoff is not None:
        model_updates["retry_thinking_cutoff"] = retry_thinking_cutoff
    if abort_thinking_loop is not None:
        model_updates["abort_thinking_loop"] = abort_thinking_loop
    if max_thinking_cutoffs is not None:
        model_updates["max_thinking_cutoffs"] = max_thinking_cutoffs
    if thinking_budget_chars is not None:
        model_updates["thinking_budget_chars"] = thinking_budget_chars
    if gpu_temp_pause_c != -1:
        model_updates["gpu_temp_pause_c"] = gpu_temp_pause_c

    new_model = replace(base_config.model, **model_updates)
    new_unity = replace(base_config.unity, feedback=cond)
    cell_dir = Path(out_root) / model_slug / cond
    return replace(
        base_config,
        output_dir=cell_dir,
        model=new_model,
        unity=new_unity,
        loop=base_config.loop if loop is None else loop,
    )


def harness_outside(repo: Path) -> Path | None:
    """The frognano package in use, when it is not this checkout's.

    The venv's frognano is an editable install of one checkout; run from
    another worktree, this script would run that checkout's harness while the
    run records this one's commit (2026-12-13). None when they match.
    """
    import frognano

    package = Path(frognano.__file__).resolve().parent
    return None if package.is_relative_to(repo) else package


def main() -> None:
    repo = Path(__file__).resolve().parents[1]
    outside = harness_outside(repo)
    if outside is not None:
        raise SystemExit(
            f"frognano is imported from {outside}, not from {repo}: put {repo} "
            "first on PYTHONPATH so this checkout's harness is the one that runs"
        )
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config",
        type=Path,
        default=repo / "configs" / "redrunner-unity-128k.yaml",
    )
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--models",
        nargs="+",
        default=["qwen3.5-4b"],
        help=f"Model aliases ({', '.join(MODEL_REGISTRY)}) or explicit Ollama tags",
    )
    parser.add_argument(
        "--conditions",
        nargs="+",
        default=list(FEEDBACK_CONDITIONS),
    )
    parser.add_argument("--base-url", type=str, default=None)
    parser.add_argument("--tokenizer", type=str, default=None)
    parser.add_argument(
        "--retry-thinking-cutoff",
        action="store_true",
        default=None,
    )
    parser.add_argument(
        "--abort-thinking-loop",
        action="store_true",
        default=None,
    )
    parser.add_argument("--max-thinking-cutoffs", type=int, default=None)
    parser.add_argument("--thinking-budget-chars", type=int, default=None)
    parser.add_argument(
        "--no-gpu-temp-hold",
        action="store_true",
        help="Disable local GPU temperature pause (use when serving model from Colab)",
    )
    parser.add_argument(
        "--loop-arm",
        default=None,
        help="A G5 replay arm (scripts/replay_states.py ARMS) as every model's "
        "loop control, in place of the config's `loop:`; cells go under <out>/<arm>/",
    )
    parser.add_argument(
        "--loop-baseline",
        action="append",
        default=[],
        metavar="MODEL=FILE",
        help="A model's scripts/loop_baseline.py output (its thinking caps); "
        "arms that cap thinking need one per model",
    )
    parser.add_argument(
        "--rerun-failed-with",
        metavar="TEXT",
        default=None,
        help="Resume running again only the failed episodes whose error contains "
        "TEXT (resume_retry_error_contains); other failed episodes stay as they are",
    )
    parser.add_argument("--tasks-dir", type=Path, default=repo / "tasks" / "redrunner")
    parser.add_argument(
        "--base-project", type=Path, default=repo / "games" / "redrunner"
    )
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if args.loop_baseline and not args.loop_arm:
        parser.error("--loop-baseline needs --loop-arm")

    os.environ.setdefault("OPENAI_API_KEY", "ollama")
    base_cfg = load_config(args.config)
    if args.loop_arm and base_cfg.loop != LoopConfig():
        parser.error(
            f"--loop-arm {args.loop_arm} would replace the whole loop: section of {args.config}, which is not the default one; "
            "leave --loop-arm out"
        )
    out_root = args.out / args.loop_arm if args.loop_arm else args.out
    caps = load_loop_baselines(args.loop_baseline) if args.loop_baseline else {}
    plan: list[dict[str, Any]] = []
    cells: list[EvalConfig] = []

    for m_arg in args.models:
        slug, tag, tok = resolve_model_spec(m_arg, args.tokenizer)
        loop = None
        if args.loop_arm:
            loop = LoopConfig.from_dict(
                loop_settings_for_arm(args.loop_arm, caps.get(slug))
            )
        for cond in args.conditions:
            cell = build_cell_config(
                base_cfg,
                out_root=out_root,
                model_slug=slug,
                model_tag=tag,
                tokenizer_id=tok,
                condition=cond,
                base_url=args.base_url,
                retry_thinking_cutoff=args.retry_thinking_cutoff,
                abort_thinking_loop=args.abort_thinking_loop,
                max_thinking_cutoffs=args.max_thinking_cutoffs,
                thinking_budget_chars=args.thinking_budget_chars,
                gpu_temp_pause_c=None if args.no_gpu_temp_hold else -1,
                loop=loop,
            )
            if args.rerun_failed_with:
                # Not a setting of the episodes, so not in the plan: it picks
                # which failed episodes of this out_root run again.
                cell = replace(cell, resume_retry_error_contains=args.rerun_failed_with)
            cells.append(cell)
            entry = {
                "model_slug": slug,
                "model_tag": cell.model.name,
                "tokenizer": cell.model.tokenizer,
                "condition": cell.unity.feedback,
                "tasks": len(cell.task_ids) if cell.task_ids else "all",
                "seeds": cell.seeds_per_task,
                "retry_thinking_cutoff": cell.model.retry_thinking_cutoff,
                "abort_thinking_loop": cell.model.abort_thinking_loop,
                "max_thinking_cutoffs": cell.model.max_thinking_cutoffs,
                "thinking_budget_chars": cell.model.thinking_budget_chars,
                # Set by env vars per shell: a resume elsewhere must match.
                "max_total_time_sec": cell.max_total_time_sec,
                "gpu_temp_pause_c": cell.model.gpu_temp_pause_c,
                "edit_feedback": cell.unity.edit_feedback,
                "loop_arm": args.loop_arm,
                "loop": asdict(cell.loop),
                "output_dir": str(cell.output_dir),
            }
            # v2 options only when on, so plan files (and resumes) of earlier runs match.
            for name in (
                "edit_reindent",
                "pretest",
                "value_notes",
                "fixation_note",
                "tool_repair",
                "read_outline",
                "test_reminder",
                "error_hints",
                "consistency",
                "read_annotations",
                "yaml_edit_guard",
                "finding_fixes",
                "strict_checks",
                "new_failure_note",
                "pass_note",
            ):
                if getattr(cell.unity, name):
                    entry[name] = True
            if cell.model.repeat_abort_as_cut:
                entry["repeat_abort_as_cut"] = True
            plan.append(entry)

    plan_file = out_root / "matrix_plan.json"
    previous = (
        json.loads(plan_file.read_text(encoding="utf-8")) if plan_file.is_file() else []
    )
    check_plan_matches(previous, plan)

    if args.dry_run:
        print(json.dumps({"cells": len(plan), "plan": plan}, indent=2))
        return

    out_root.mkdir(parents=True, exist_ok=True)
    plan_file.write_text(
        json.dumps(merge_plans(previous, plan), indent=2) + "\n", encoding="utf-8"
    )

    for cell in cells:
        run_evaluation(cell)
        if args.tasks_dir.is_dir():
            episodes, summaries = load_experiment_episodes(
                out_root,
                tasks_dir=args.tasks_dir,
                base_project=args.base_project if args.base_project.is_dir() else None,
            )
            if episodes:
                rep = build_experiment_report(episodes, summaries)
                (out_root / "report.json").write_text(
                    json.dumps(rep, indent=2, ensure_ascii=False) + "\n",
                    encoding="utf-8",
                )
                (out_root / "report.md").write_text(
                    render_experiment_markdown(rep),
                    encoding="utf-8",
                )


if __name__ == "__main__":
    main()
