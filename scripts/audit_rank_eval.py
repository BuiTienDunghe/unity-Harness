"""Offline check of unity.audit_rank: located@4 of the audit cards, ranked vs unranked.

No Unity, no GPU. Reads the static audit's findings per task (jsonl rows written by
`scripts/game_audit/static/run.py ... --out`, the format of audit-v6/step0.py), the pretest
text from recorded trajectories (first user message), and the gold location from the task's
tests/expected.json fault_locations.

usage: python scripts/audit_rank_eval.py FINDINGS_DIR TASKS_DIR TRAJECTORY_ROOT [TRAJECTORY_ROOT ...]
  FINDINGS_DIR   folder with <task>.jsonl
  TASKS_DIR      folder with <task>/tests/expected.json
  TRAJECTORY_ROOT  folders with <task>/trajectory_seed-*.json
"""

from __future__ import annotations

import glob
import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace

from frognano.harness.leaf_unity import audit_cards


def load(path: Path) -> list[SimpleNamespace]:
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        rows.append(
            SimpleNamespace(
                detector=r["detector"],
                severity=r["severity"],
                message=r["message"],
                evidence=r.get("evidence") or {},
                anchor=SimpleNamespace(**{k: r["anchor"].get(k) for k in ("file", "object", "component", "field", "script")}),
            )
        )
    return rows


def context_of(task: str, roots: list[Path]) -> str | None:
    for root in roots:
        for p in sorted(glob.glob(str(root / task / "trajectory_seed-*.json"))):
            d = json.load(open(p, encoding="utf-8"))
            text = next(m["content"] for m in d["messages"] if m["role"] == "user")
            # what the harness had when the cards were built: no cards themselves
            return "\n".join(l for l in text.splitlines() if not l.startswith("[audit]"))
    return None


def main() -> None:
    findings_dir, tasks_dir = Path(sys.argv[1]), Path(sys.argv[2])
    roots = [Path(p) for p in sys.argv[3:]]
    totals = {False: [0, 0, 0, 0.0], True: [0, 0, 0, 0.0]}  # located, shown tasks, wrong, first-rank sum
    n = 0
    print("task | unranked (hit,wrong,pos) | ranked (hit,wrong,pos)")
    for jf in sorted(findings_dir.glob("*.jsonl")):
        task = jf.stem
        exp_file = tasks_dir / task / "tests" / "expected.json"
        context = context_of(task, roots)
        if task == "clean" or not exp_file.is_file() or context is None:
            continue
        gold = {f["file"] for f in json.load(open(exp_file))["fault_locations"]}
        findings = load(jf)
        row = [task]
        n += 1
        for rank in (False, True):
            shown = audit_cards.cards(findings, context, rank)
            hit_pos = [i + 1 for i, (f, _) in enumerate(shown) if f.anchor.file in gold]
            wrong = sum(1 for f, _ in shown if f.anchor.file not in gold)
            t = totals[rank]
            t[0] += bool(hit_pos)
            t[1] += bool(shown)
            t[2] += wrong
            t[3] += hit_pos[0] if hit_pos else 0
            row.append(f"{'Y' if hit_pos else 'N'},{wrong},{hit_pos[0] if hit_pos else '-'}")
        print(" | ".join(row))
    print(f"\ntasks={n}")
    for rank, (hit, shown, wrong, pos) in totals.items():
        print(
            f"ranked={rank}: located@cards={hit}/{n}, tasks with cards={shown}, "
            f"wrong cards total={wrong} (mean {wrong / max(n, 1):.2f}), "
            f"mean position of first correct card={pos / max(hit, 1):.2f}"
        )


if __name__ == "__main__":
    main()
