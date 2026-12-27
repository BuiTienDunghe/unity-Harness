"""Multi-dimensional benchmark scorer for bench-v9-30.

Computes four research-grounded metrics from a harness evaluation run:
  1. Strict Pass Rate       (clean_success: all hidden targets pass & 0 regressions)
  2. Partial Fault Score    (UnityBench-Mini3D style: k/N faults resolved + milestone_pass_rate)
  3. Localization Recall/F1 (SWE-PolyBench / LocAgent style: edited files vs fault_locations)
  4. Fake-Fix Gap           (SWE-ABS style: visible suite passes while hidden suite fails)

Usage:
    python scripts/score_bench_v9.py --run-dir PATH/TO/RUN [--tasks-root tasks/bench-v9-30] [--out report.json]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


def load_expected_map(tasks_root: Path) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for ep in tasks_root.rglob("expected.json"):
        data = json.loads(ep.read_text(encoding="utf-8"))
        out[str(data["task"])] = data
    return out


def score_episode(expected: dict[str, Any], episode: dict[str, Any]) -> dict[str, Any]:
    grade = episode.get("unity_grade") or episode.get("grade") or {}
    targets: dict[str, str] = grade.get("targets") or {}
    regressions: list[str] = grade.get("regressions") or []
    clean_success = bool(grade.get("clean_success"))

    # Milestone pass rate (fraction of target hidden tests passing)
    total_targets = len(targets) or len(expected.get("target_tests") or [])
    passed_targets = sum(1 for v in targets.values() if v == "passed")
    milestone_rate = (passed_targets / total_targets) if total_targets else 0.0

    # Partial fault score (k / N faults using fault_to_targets map when available)
    f2t: dict[str, list[str]] = expected.get("fault_to_targets") or {}
    if f2t:
        resolved_faults = 0
        for _, req_tests in f2t.items():
            if req_tests and all(targets.get(t) == "passed" for t in req_tests):
                resolved_faults += 1
        total_faults = len(f2t)
    else:
        total_faults = int(expected.get("fault_count") or 1)
        resolved_faults = total_faults if clean_success else 0

    # File-level Localization Recall & F1
    gold_files = {
        str(loc.get("file") or "").replace("\\", "/")
        for loc in (expected.get("fault_locations") or [])
        if loc.get("file")
    }
    edited_files = {
        str(p).replace("\\", "/")
        for p in (episode.get("edited_files") or episode.get("modified_files") or [])
    }
    hit = len(gold_files & edited_files)
    recall = (hit / len(gold_files)) if gold_files else 0.0
    precision = (hit / len(edited_files)) if edited_files else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0

    # SWE-ABS fake-fix detection: visible tests all green, yet hidden grade failed
    vis_pass = bool(episode.get("visible_all_passed"))
    fake_fix = bool(vis_pass and not clean_success)

    return {
        "task": expected["task"],
        "suite": expected.get("suite", ""),
        "game": expected.get("game", ""),
        "clean_success": clean_success,
        "regressions": len(regressions),
        "passed_targets": passed_targets,
        "total_targets": total_targets,
        "milestone_pass_rate": round(milestone_rate, 4),
        "resolved_faults": resolved_faults,
        "total_faults": total_faults,
        "partial_fault_rate": round(resolved_faults / max(1, total_faults), 4),
        "loc_recall": round(recall, 4),
        "loc_precision": round(precision, 4),
        "loc_f1": round(f1, 4),
        "fake_fix": fake_fix,
    }


def aggregate(rows: list[dict[str, Any]]) -> dict[str, Any]:
    def _agg(sub: list[dict[str, Any]]) -> dict[str, Any]:
        n = len(sub)
        if n == 0:
            return {"count": 0}
        return {
            "count": n,
            "strict_pass": sum(1 for r in sub if r["clean_success"]),
            "strict_pass_rate": round(sum(1 for r in sub if r["clean_success"]) / n, 4),
            "avg_milestone_pass_rate": round(sum(r["milestone_pass_rate"] for r in sub) / n, 4),
            "resolved_faults": sum(r["resolved_faults"] for r in sub),
            "total_faults": sum(r["total_faults"] for r in sub),
            "partial_fault_rate": round(
                sum(r["resolved_faults"] for r in sub) / max(1, sum(r["total_faults"] for r in sub)),
                4,
            ),
            "avg_loc_recall": round(sum(r["loc_recall"] for r in sub) / n, 4),
            "avg_loc_f1": round(sum(r["loc_f1"] for r in sub) / n, 4),
            "fake_fix_count": sum(1 for r in sub if r["fake_fix"]),
        }

    suites = sorted({r["suite"] for r in rows})
    return {
        "overall": _agg(rows),
        "by_suite": {s: _agg([r for r in rows if r["suite"] == s]) for s in suites},
        "tasks": rows,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Score a bench-v9-30 run with partial-credit & localization metrics.")
    ap.add_argument("--run-dir", required=True)
    ap.add_argument("--tasks-root", default="tasks/bench-v9-30")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    exp_map = load_expected_map(Path(args.tasks_root))
    run_dir = Path(args.run_dir)
    rows: list[dict[str, Any]] = []
    for res_file in sorted(run_dir.rglob("result.json")):
        ep = json.loads(res_file.read_text(encoding="utf-8"))
        tid = str(ep.get("task") or res_file.parent.name)
        if tid in exp_map:
            rows.append(score_episode(exp_map[tid], ep))

    summary = aggregate(rows)
    txt = json.dumps(summary, indent=2) + "\n"
    if args.out:
        Path(args.out).write_text(txt, encoding="utf-8")
    print(txt)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
