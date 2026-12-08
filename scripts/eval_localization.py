"""Offline evaluation of F3 (code-only) vs F4 (Runtime-to-Asset Mapping) hit@k.

Evaluates `CodeAssetGraph.localize` on RedRunner tasks using saved NUnit
visible-test XML outputs (for example from the P3 gate evidence directory),
without starting Unity or querying an LLM. This provides the independent offline
localization benchmark required before running F0-F4 (PLAN.md, Step 4).

Usage:
    python scripts/eval_localization.py --evidence ../phase0/runs/p3-tasks-2026-12-05/gate-final/evidence --split dev
"""

from __future__ import annotations

import argparse
import json
import shutil
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from frognano.harness.leaf_unity.code_asset_graph import (
    CodeAssetGraph,
    CounterexampleInput,
)
from frognano.harness.leaf_unity.feedback import parse_counterexample
from frognano.harness.leaf_unity.localization_metrics import (
    acceptable_locations_from_expected,
    all_hit_at_k,
    hit_at_k,
)
from frognano.harness.leaf_unity.toolbox import _first_project_frame


def parse_nunit_xml(xml_path: Path) -> list[CounterexampleInput]:
    root = ET.parse(xml_path).getroot()
    out: list[CounterexampleInput] = []
    for case in root.iter("test-case"):
        if case.attrib.get("result") != "Failed":
            continue
        name = case.attrib.get("name") or "?"
        msg = (case.findtext("failure/message") or "").strip()
        stack = (case.findtext("failure/stack-trace") or "").strip()
        frame = _first_project_frame(stack)
        out.append(
            parse_counterexample(
                test_name=name,
                message=msg,
                stack_trace=stack,
                project_frame=frame,
            )
        )
    return out


def evaluate_tasks(
    *,
    base_project: Path,
    tasks_dir: Path,
    evidence_dir: Path,
    split: str = "dev",
    open_scene: str = "Assets/Scenes/Play.unity",
) -> dict[str, Any]:
    task_dirs = sorted(
        p
        for p in tasks_dir.iterdir()
        if p.is_dir() and (p / "tests" / "expected.json").is_file()
    )
    rows: list[dict[str, Any]] = []

    with tempfile.TemporaryDirectory() as tmp:
        ws = Path(tmp) / "workspace"
        shutil.copytree(base_project / "Assets", ws / "Assets")
        for tdir in task_dirs:
            expected = json.loads(
                (tdir / "tests" / "expected.json").read_text(encoding="utf-8")
            )
            if split != "all" and expected.get("split") != split:
                continue
            xml_candidates = sorted(
                (evidence_dir / tdir.name / "visible").glob("*.xml")
            )
            if not xml_candidates:
                continue
            ces: list[CounterexampleInput] = []
            for xp in xml_candidates:
                ces.extend(parse_nunit_xml(xp))

            overlay = tdir / "workspace" / "Assets"
            pristine = tdir / "solution" / "files" / "Assets"
            touched: list[Path] = []
            if overlay.is_dir():
                for file in overlay.rglob("*"):
                    if file.is_file():
                        rel = file.relative_to(overlay)
                        dest = ws / "Assets" / rel
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(file, dest)
                        touched.append(rel)

            t0 = time.perf_counter()
            graph = CodeAssetGraph(ws, open_scene=open_scene)
            f3 = [loc.to_dict() for loc in graph.localize(ces, scope="code", k=5)]
            f4 = [loc.to_dict() for loc in graph.localize(ces, scope="all", k=5)]
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
            graph.close()

            for rel in touched:
                src = pristine / rel
                dest = ws / "Assets" / rel
                if src.is_file():
                    shutil.copy2(src, dest)
                elif dest.is_file():
                    dest.unlink()

            acceptable = acceptable_locations_from_expected(expected)
            primary = list(expected.get("fault_locations") or [])
            row: dict[str, Any] = {
                "task": tdir.name,
                "split": expected.get("split"),
                "kind": expected.get("kind"),
                "family": expected.get("family"),
                "difficulty": expected.get("difficulty"),
                "pair": expected.get("pair"),
                "elapsed_ms": elapsed_ms,
                "f3": _score_arm(f3, acceptable, primary),
                "f4": _score_arm(f4, acceptable, primary),
                "f3_top3": f3[:3],
                "f4_top5": f4[:5],
            }
            rows.append(row)

    return {
        "split": split,
        "n_tasks": len(rows),
        "overall": _aggregate(rows),
        "asset": _aggregate([r for r in rows if r["kind"] == "asset"]),
        "code": _aggregate([r for r in rows if r["kind"] == "code"]),
        "pairs": _aggregate([r for r in rows if r.get("pair")]),
        "tasks": rows,
    }


def _score_arm(
    preds: list[dict[str, Any]],
    acceptable: list[dict[str, Any]],
    primary: list[dict[str, Any]],
) -> dict[str, bool]:
    out: dict[str, bool] = {}
    for level in ("file", "fine"):
        for k in (1, 3, 5):
            out[f"{level}_hit@{k}"] = hit_at_k(preds, acceptable, k=k, level=level)
        out[f"{level}_all@5"] = all_hit_at_k(preds, primary, k=5, level=level)
    return out


def _aggregate(rows: list[dict[str, Any]]) -> dict[str, Any]:
    if not rows:
        return {"n": 0}
    n = len(rows)
    summary: dict[str, Any] = {"n": n}
    for arm in ("f3", "f4"):
        metrics: dict[str, float] = {}
        for key in (
            "file_hit@1",
            "file_hit@3",
            "file_hit@5",
            "fine_hit@1",
            "fine_hit@3",
            "fine_hit@5",
            "fine_all@5",
        ):
            hits = sum(1 for r in rows if r[arm][key])
            metrics[key] = round(hits / n, 3)
        summary[arm] = metrics
    return summary


def main() -> None:
    repo = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--base-project",
        type=Path,
        default=repo / "games" / "redrunner",
    )
    parser.add_argument(
        "--tasks-dir",
        type=Path,
        default=repo / "tasks" / "redrunner",
    )
    parser.add_argument(
        "--evidence",
        type=Path,
        required=True,
        help="Gate evidence directory containing <task>/visible/*.xml",
    )
    parser.add_argument(
        "--split",
        choices=("dev", "test", "all"),
        default="dev",
    )
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    report = evaluate_tasks(
        base_project=args.base_project,
        tasks_dir=args.tasks_dir,
        evidence_dir=args.evidence,
        split=args.split,
    )
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(
            json.dumps(report, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    print(
        json.dumps(
            {k: v for k, v in report.items() if k != "tasks"},
            indent=2,
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
