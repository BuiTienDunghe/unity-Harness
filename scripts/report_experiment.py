"""Generate JSON and Markdown statistical reports (H0-H3, hit@k, Gate 2) from run directories.

Works on both single-condition pilots (such as `phase0/runs/p5-2026-12-07`) and
full multi-model F0-F4 matrix directories (`<root>/<model>/<F0..F4>/...`).

Usage:
    python scripts/report_experiment.py --runs ../phase0/runs/p5-2026-12-07 --out-md docs/reports/generated.md --out-json report.json
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from frognano.harness.leaf_unity.report import (
    build_experiment_report,
    load_experiment_episodes,
    render_experiment_markdown,
)


def main() -> None:
    repo = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--runs",
        type=Path,
        required=True,
        help="Root directory containing one or more run subdirectories with results.jsonl",
    )
    parser.add_argument(
        "--tasks-dir",
        type=Path,
        default=repo / "tasks" / "redrunner",
    )
    parser.add_argument(
        "--base-project",
        type=Path,
        default=repo / "games" / "redrunner",
    )
    parser.add_argument("--out-md", type=Path, default=None)
    parser.add_argument("--out-json", type=Path, default=None)
    args = parser.parse_args()

    episodes, summaries = load_experiment_episodes(
        args.runs,
        tasks_dir=args.tasks_dir,
        base_project=args.base_project if args.base_project.is_dir() else None,
    )
    report = build_experiment_report(episodes, summaries)
    markdown = render_experiment_markdown(report)

    if args.out_json is not None:
        args.out_json.parent.mkdir(parents=True, exist_ok=True)
        args.out_json.write_text(
            json.dumps(report, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    if args.out_md is not None:
        args.out_md.parent.mkdir(parents=True, exist_ok=True)
        args.out_md.write_text(markdown, encoding="utf-8")
    print(markdown)


if __name__ == "__main__":
    main()
