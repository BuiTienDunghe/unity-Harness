"""Run or resume a multi-model x F0-F4 Leaf-Unity experiment matrix.

Pins each model alias (`qwen3.5-4b`, `spark-x2.6-4b`, `frognano-4b`, `qwen3.5-2b`)
to its verified Ollama 128k tag and Hugging Face tokenizer ID (Phase 0d / PLAN.md)
so context token accounting never silently falls back to `bytes/4`.

Writes each `(model, condition)` cell under `<out_root>/<model>/<condition>/`
with `resume: true`, and regenerates `<out_root>/report.md` and
`<out_root>/report.json` after each cell completes.

Examples:
    # Step 11: F0-F4 dev pilot
    python scripts/run_matrix.py --config configs/redrunner-unity-128k.yaml --out ../phase0/runs/f0-f4-dev --models qwen3.5-4b --conditions F0 F1 F2 F3 F4 --retry-thinking-cutoff --abort-thinking-loop

    # Step 12: Main experiment across all 4 models on 30 held-out test tasks
    python scripts/run_matrix.py --config configs/redrunner-test-128k.yaml --out ../phase0/runs/main-redrunner --models qwen3.5-4b frognano-4b qwen3.5-2b spark-x2.6-4b --conditions F0 F1 F2 F3 F4 --retry-thinking-cutoff --abort-thinking-loop
"""

from __future__ import annotations

import argparse
import json
import os
from dataclasses import replace
from pathlib import Path
from typing import Any

from frognano.config import EvalConfig, load_config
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
    )


def main() -> None:
    repo = Path(__file__).resolve().parents[1]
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
    parser.add_argument("--tasks-dir", type=Path, default=repo / "tasks" / "redrunner")
    parser.add_argument(
        "--base-project", type=Path, default=repo / "games" / "redrunner"
    )
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    os.environ.setdefault("OPENAI_API_KEY", "ollama")
    base_cfg = load_config(args.config)
    plan: list[dict[str, Any]] = []
    cells: list[EvalConfig] = []

    for m_arg in args.models:
        slug, tag, tok = resolve_model_spec(m_arg, args.tokenizer)
        for cond in args.conditions:
            cell = build_cell_config(
                base_cfg,
                out_root=args.out,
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
            )
            cells.append(cell)
            plan.append(
                {
                    "model_slug": slug,
                    "model_tag": cell.model.name,
                    "tokenizer": cell.model.tokenizer,
                    "condition": cell.unity.feedback,
                    "tasks": len(cell.task_ids) if cell.task_ids else "all",
                    "seeds": cell.seeds_per_task,
                    "retry_thinking_cutoff": cell.model.retry_thinking_cutoff,
                    "abort_thinking_loop": cell.model.abort_thinking_loop,
                    "max_thinking_cutoffs": cell.model.max_thinking_cutoffs,
                    "output_dir": str(cell.output_dir),
                }
            )

    if args.dry_run:
        print(json.dumps({"cells": len(plan), "plan": plan}, indent=2))
        return

    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "matrix_plan.json").write_text(
        json.dumps(plan, indent=2) + "\n", encoding="utf-8"
    )

    for cell in cells:
        run_evaluation(cell)
        if args.tasks_dir.is_dir():
            episodes, summaries = load_experiment_episodes(
                args.out,
                tasks_dir=args.tasks_dir,
                base_project=args.base_project if args.base_project.is_dir() else None,
            )
            if episodes:
                rep = build_experiment_report(episodes, summaries)
                (args.out / "report.json").write_text(
                    json.dumps(rep, indent=2, ensure_ascii=False) + "\n",
                    encoding="utf-8",
                )
                (args.out / "report.md").write_text(
                    render_experiment_markdown(rep),
                    encoding="utf-8",
                )


if __name__ == "__main__":
    main()
