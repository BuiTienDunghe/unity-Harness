"""Fuses the findings of all game_audit layers into ranked bug candidates and short bug cards.

    python scripts/game_audit/fuse.py --in static.jsonl runtime.jsonl ui.jsonl --out bugs.json
        [--weights weights.json] [--baseline clean_bugs.json] [--cards cards.txt]

Steps
1. Group findings by place: the anchor key (file, object or script). A code finding on class X is
   linked to asset findings on objects that carry component X, so a runtime symptom, a static
   contract violation and a peer outlier on the same object end up in one group.
2. Score each group with a noisy-OR over layers: within a layer only the strongest detector counts,
   because detectors of one layer read the same data and are correlated. A detector's weight is
   its measured precision on development mutants (weights.json); without one, a default by
   severity is used.
3. Gate: a group made only of `info` rows from a single detector is kept as a hint, not a bug.
   It becomes a bug when a second, independent detector (another layer, or another detector
   reading different data) points at the same place. This is the rule that would have stopped the
   wrong "inverted/empty range" chest hint (one statistical rule, no confirmation).
4. Order the evidence upstream first (static -> runtime -> ui) and name the root-cause candidate:
   the most upstream anchor with a field or a line.
5. Write one bug card (< ~300 tokens) per bug, with a stable id derived from the place, so a later
   audit can tell whether the same bug is still there.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import defaultdict
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.game_audit.evidence import Anchor, Finding, read_jsonl  # noqa: E402

DEFAULT_WEIGHT = {"error": 0.95, "warning": 0.7, "info": 0.3}
LAYER_ORDER = {"static": 0, "runtime": 1, "ui": 2, "fuse": 3}
BUG_THRESHOLD = 0.5


def finding_key(f: Finding) -> tuple:
    """Identity of a finding for baseline subtraction (same detector, same place, same message)."""
    a = f.anchor
    return (f.detector, a.file or "", a.file_id or "", a.object or "", a.field or "", a.script or "",
            a.method or "", f.message)


def _place(a: Anchor) -> tuple:
    return a.key()


def group_findings(findings: list[Finding]) -> dict[tuple, list[Finding]]:
    groups: dict[tuple, list[Finding]] = defaultdict(list)
    for f in findings:
        groups[_place(f.anchor)].append(f)
    # Link script-level groups (code file + class) to object groups whose component is that class.
    by_script: dict[str, tuple] = {}
    for place, fs in groups.items():
        for f in fs:
            if f.anchor.script and (f.anchor.file or "").endswith(".cs"):
                by_script.setdefault(f.anchor.script, place)
    merged: dict[tuple, list[Finding]] = defaultdict(list)
    alias: dict[tuple, tuple] = {}
    for place, fs in groups.items():
        comps = {f.anchor.component for f in fs if f.anchor.component}
        target = next((by_script[c] for c in comps if c in by_script and by_script[c] != place), None)
        if target is not None:
            alias[target] = place  # code group joins the object group that uses the class
    for place, fs in groups.items():
        merged[alias.get(place, place)].extend(fs)
    return merged


def weight(f: Finding, weights: dict[str, float]) -> float:
    if f.confidence is not None:
        return f.confidence
    return weights.get(f.detector, DEFAULT_WEIGHT.get(f.severity, 0.3))


def score_group(fs: list[Finding], weights: dict[str, float]) -> tuple[float, bool]:
    best: dict[str, float] = {}
    for f in fs:
        best[f.layer] = max(best.get(f.layer, 0.0), weight(f, weights))
    p_none = 1.0
    for w in best.values():
        p_none *= 1.0 - w
    score = 1.0 - p_none
    detectors = {f.detector for f in fs}
    only_info = all(f.severity == "info" for f in fs)
    confirmed = len(best) >= 2 or len(detectors) >= 2
    is_bug = (not only_info or confirmed) and score >= BUG_THRESHOLD
    return round(score, 3), is_bug


def root_anchor(fs: list[Finding]) -> Anchor:
    ordered = sorted(fs, key=lambda f: (LAYER_ORDER.get(f.layer, 9),
                                        0 if (f.anchor.field or f.anchor.line) else 1,
                                        {"error": 0, "warning": 1, "info": 2}[f.severity]))
    return ordered[0].anchor


def bug_id(place: tuple) -> str:
    return "BUG-" + hashlib.sha1(json.dumps(place).encode()).hexdigest()[:8]


def where(a: Anchor) -> str:
    parts = [a.file or "?"]
    if a.object:
        parts.append(f'object "{a.object}"')
    if a.component:
        parts.append(a.component)
    if a.field:
        parts.append(f"field {a.field}")
    if a.method:
        parts.append(f"method {a.method}")
    if a.line:
        parts.append(f"line {a.line}")
    return ", ".join(parts)


def card(b: dict) -> str:
    lines = [f"{b['id']} (score {b['score']}): {b['summary']}", f"Where: {where(Anchor(**b['root']))}", "Evidence:"]
    for e in b["evidence"][:4]:
        lines.append(f"- [{e['layer']}] {e['message']}")
    if len(b["evidence"]) > 4:
        lines.append(f"- ... {len(b['evidence']) - 4} more")
    return "\n".join(lines)


def fuse(findings: list[Finding], weights: dict[str, float] | None = None,
         baseline_keys: set[tuple] | None = None) -> list[dict]:
    weights = weights or {}
    if baseline_keys:
        findings = [f for f in findings if finding_key(f) not in baseline_keys]
    out = []
    for place, fs in group_findings(findings).items():
        score, is_bug = score_group(fs, weights)
        fs_sorted = sorted(fs, key=lambda f: (LAYER_ORDER.get(f.layer, 9), -weight(f, weights)))
        root = root_anchor(fs)
        out.append({
            "id": bug_id(place), "place": list(place), "score": score, "is_bug": is_bug,
            "layers": sorted({f.layer for f in fs}, key=lambda l: LAYER_ORDER.get(l, 9)),
            "detectors": sorted({f.detector for f in fs}),
            "summary": fs_sorted[0].message,
            "root": {k: v for k, v in root.__dict__.items() if v is not None},
            "evidence": [{"layer": f.layer, "detector": f.detector, "severity": f.severity,
                          "message": f.message} for f in fs_sorted],
        })
    out.sort(key=lambda b: (not b["is_bug"], -b["score"]))
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--in", dest="inputs", nargs="+", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--weights", type=Path)
    ap.add_argument("--baseline", nargs="*", type=Path, default=[],
                    help="finding JSONLs of the same layers on a reference run to subtract (e.g. the pre-edit game)")
    ap.add_argument("--cards", type=Path)
    args = ap.parse_args()
    findings = [f for p in args.inputs for f in read_jsonl(p)]
    base = {finding_key(f) for p in args.baseline for f in read_jsonl(p)}
    weights = json.loads(args.weights.read_text()) if args.weights else {}
    bugs = fuse(findings, weights, base)
    args.out.write_text(json.dumps(bugs, indent=1, ensure_ascii=False), encoding="utf-8")
    if args.cards:
        args.cards.write_text("\n\n".join(card(b) for b in bugs if b["is_bug"]), encoding="utf-8")
    print(f"{len(findings)} findings -> {len(bugs)} places, {sum(b['is_bug'] for b in bugs)} bugs")


if __name__ == "__main__":
    main()
