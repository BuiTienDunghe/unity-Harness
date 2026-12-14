"""Audit a RedRunner P3 gate directory against Gate 2's Verifier criterion (Step 10).

Gate 2 (docs/go-no-go-proposal.md) requires:
- 100% of mutants caught by the visible verifier (`visible_catches`).
- 100% of unfixed faulty tasks rejected by the hidden evaluator (`buggy_fails_targets_only`,
  `buggy_fails_by_fault`, `buggy_same_every_run`).
- 100% of reference (gold) solutions accepted (`gold_is_base`).
- 100% of alternative correct solutions accepted (`alt` == True on every task that
  declares one).
- 100% of naive / near-miss fixes rejected (`near-*` == True on every declared
  near-miss variant).

Usage:
    python scripts/check_verifier_gate.py --gate ../phase0/runs/p3-tasks-2026-12-05/gate-final
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


def audit_verifier_gate(*, gate_dir: Path, tasks_dir: Path) -> dict[str, Any]:
    summary_path = Path(gate_dir) / "summary.json"
    if not summary_path.is_file():
        raise FileNotFoundError(f"Gate summary not found: {summary_path}")
    gate_summary: dict[str, Any] = json.loads(summary_path.read_text(encoding="utf-8"))

    by_split: dict[str, list[dict[str, Any]]] = {"dev": [], "test": [], "all": []}
    for task_id, entry in sorted(gate_summary.items()):
        exp_path = tasks_dir / task_id / "tests" / "expected.json"
        if not exp_path.is_file():
            continue
        expected = json.loads(exp_path.read_text(encoding="utf-8"))
        conds = entry.get("conditions") or {}
        near_keys = [k for k in conds if k.startswith("near-")]
        row = {
            "task": task_id,
            "split": str(expected.get("split") or "unknown"),
            "kind": str(expected.get("kind") or "unknown"),
            "family": str(expected.get("family") or "unknown"),
            "visible_caught": bool(conds.get("visible_catches")),
            "hidden_rejected_buggy": bool(
                conds.get("buggy_fails_targets_only")
                and conds.get("buggy_fails_by_fault")
                and conds.get("buggy_same_every_run")
            ),
            "gold_accepted": bool(conds.get("gold_is_base")),
            "has_alt": conds.get("alt") is not None,
            "alt_accepted": (
                bool(conds.get("alt")) if conds.get("alt") is not None else None
            ),
            "near_count": len(near_keys),
            "near_all_rejected": (
                all(bool(conds[k]) for k in near_keys) if near_keys else None
            ),
            "gate_passed": bool(entry.get("passed")),
        }
        if row["split"] in ("dev", "test"):
            by_split[row["split"]].append(row)
        by_split["all"].append(row)

    return {split: _summarize_split(rows) for split, rows in by_split.items()}


def _summarize_split(rows: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(rows)
    if n == 0:
        return {"n_tasks": 0, "verdict": "NO_DATA"}
    vis = sum(1 for r in rows if r["visible_caught"])
    hid = sum(1 for r in rows if r["hidden_rejected_buggy"])
    gold = sum(1 for r in rows if r["gold_accepted"])
    alts = [r["alt_accepted"] for r in rows if r["has_alt"]]
    alt_ok = sum(1 for a in alts if a)
    nears_tasks = [r["near_all_rejected"] for r in rows if r["near_count"] > 0]
    near_ok = sum(1 for x in nears_tasks if x)
    near_variants_total = sum(r["near_count"] for r in rows)

    go = (
        vis == n
        and hid == n
        and gold == n
        and alt_ok == len(alts)
        and near_ok == len(nears_tasks)
    )
    return {
        "n_tasks": n,
        "visible_catches_mutant": f"{vis}/{n}",
        "hidden_rejects_buggy_5x": f"{hid}/{n}",
        "gold_accepted": f"{gold}/{n}",
        "alternative_fixes_accepted": f"{alt_ok}/{len(alts)}",
        "near_miss_tasks_rejected": f"{near_ok}/{len(nears_tasks)} ({near_variants_total} variants)",
        "verdict": "GO" if go else "NO-GO",
    }


def main() -> None:
    repo = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gate", type=Path, required=True)
    parser.add_argument("--tasks-dir", type=Path, default=repo / "tasks" / "redrunner")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    result = audit_verifier_gate(gate_dir=args.gate, tasks_dir=args.tasks_dir)
    text = json.dumps(result, indent=2, ensure_ascii=False)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n", encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
