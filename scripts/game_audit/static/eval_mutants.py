"""Recall of the static layer on the development mutants (one persistent temp copy, apply/revert).

    python scripts/game_audit/static/eval_mutants.py --manifest <manifest.json> [--limit N] [--out results.json]

A mutant is detected when the run yields a finding that is NEW (its detector/file/file_id/field is not in the
clean-game run) and whose anchor file is the mutated file; "tight" additionally needs the same object/file_id
(assets) or the same line/method (code).
"""

from __future__ import annotations

import argparse
import faulthandler
import json
import shutil
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO))

from scripts import mutation_coverage as mc  # noqa: E402
from scripts.game_audit.static import compile_gate  # noqa: E402
from scripts.game_audit.static.run import ALL, run_checks  # noqa: E402
from scripts.game_audit.static.codeindex import CodeIndex  # noqa: E402
from scripts.game_audit.static.project import Project  # noqa: E402

SRC = REPO / "games" / "redrunner"


def key(f) -> tuple:
    a = f.anchor
    return (f.detector, a.file, a.file_id, a.field, a.component, a.script, a.method, a.line if f.detector.startswith("static.compile") else None)


def run_selected(project: Project, ix: CodeIndex, code: bool, rel: str | None) -> list:
    """Baseline (rel None) runs everything; a mutant runs the checks its kind can change."""
    if rel is None:
        names, only = set(ALL), None
    elif code:
        names, only = {"compile", "messages", "contracts", "codesmells"}, None
    else:
        names, only = {"assets", "contracts", "peers", "codesmells"}, {rel}
    return run_checks(project, ix, names, only)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", required=True, type=Path)
    ap.add_argument("--limit", type=int)
    ap.add_argument("--only", help="comma list of mutant ids")
    ap.add_argument("--kind", choices=["code", "asset"])
    ap.add_argument("--out", type=Path)
    a = ap.parse_args()
    root = Path.home() / "audit-static"
    if root.exists():
        shutil.rmtree(root)
    shutil.copytree(SRC / "Assets", root / "Assets")
    shutil.copytree(SRC / "ProjectSettings", root / "ProjectSettings")
    try:
        mutants = json.loads(a.manifest.read_text(encoding="utf-8"))["mutants"]
        if a.only:
            want = set(a.only.split(","))
            mutants = [m for m in mutants if m["id"] in want]
        if a.kind:
            mutants = [m for m in mutants if m["kind"] == a.kind]
        if a.limit:
            mutants = mutants[: a.limit]
        project = Project(root / "Assets", root / "ProjectSettings")
        ed, _ = compile_gate.project_defines(project)
        ix0 = CodeIndex.build(project, ed)
        t = time.time()
        base = run_selected(project, ix0, True, None)
        print(f"baseline {len(base)} findings in {time.time() - t:.1f}s", flush=True)
        base_keys = {key(f) for f in base}
        rows = []
        for i, m in enumerate(mutants):
            rel = m["file"]
            path = root / rel
            orig = path.read_bytes()
            t = time.time()
            faulthandler.dump_traceback_later(75, exit=False)   # a stuck mutant prints its stack
            try:
                mc.apply(m, root / "Assets")
                project._files.pop(rel, None)
                ix = CodeIndex.build(project, ed) if m["kind"] == "code" else ix0
                fs = run_selected(project, ix, m["kind"] == "code", rel)
            except Exception as exc:  # noqa: BLE001
                rows.append({"id": m["id"], "error": f"{type(exc).__name__}: {exc}"})
                continue
            finally:
                path.write_bytes(orig)
                project._files.pop(rel, None)
            new = [f for f in fs if key(f) not in base_keys and f.anchor.file == rel]
            if m["kind"] == "code":
                tight = [f for f in new if f.anchor.line == m["line"] or (f.anchor.method and f.anchor.method == m.get("method"))]
            else:
                tight = [f for f in new if (f.anchor.file_id == m["file_id"]) or (f.anchor.object and f.anchor.object == m.get("object"))]
            sev = lambda xs: min((["error", "warning", "info"].index(f.severity) for f in xs), default=9)  # noqa: E731
            rows.append({"id": m["id"], "kind": m["kind"], "system": m["system"], "op": m["op"], "file": rel,
                         "loose": len(new), "tight": len(tight), "sev_loose": sev(new), "sev_tight": sev(tight),
                         "detectors": sorted({f.detector for f in new}), "secs": round(time.time() - t, 2)})
            if (i + 1) % 10 == 0 or rows[-1].get("secs", 0) > 15:
                print(f"{i + 1}/{len(mutants)} last={rows[-1].get('secs')}s {m['id']}", flush=True)
        if a.out:
            a.out.write_text(json.dumps(rows, indent=1), encoding="utf-8")
        report(rows)
    finally:
        shutil.rmtree(root, ignore_errors=True)


def report(rows: list[dict]) -> None:
    ok = [r for r in rows if "error" not in r]
    print(f"mutants {len(ok)} (errors {len(rows) - len(ok)})")

    def table(title: str, keyf) -> None:
        g = defaultdict(list)
        for r in ok:
            g[keyf(r)].append(r)
        print(f"\n{title}\n{'group':<18}{'n':>4}{'loose':>7}{'tight':>7}{'err/warn':>10}{'info-only':>10}")
        for k, v in sorted(g.items(), key=lambda kv: str(kv[0])):
            n = len(v)
            lo = sum(1 for r in v if r["loose"])
            ti = sum(1 for r in v if r["tight"])
            ew = sum(1 for r in v if r["sev_loose"] <= 1)
            io = sum(1 for r in v if r["sev_loose"] == 2)
            print(f"{str(k):<18}{n:>4}{lo:>7}{ti:>7}{ew:>10}{io:>10}")
    table("by kind", lambda r: r["kind"])
    table("by system", lambda r: r["system"])
    table("by kind/op", lambda r: f"{r['kind']}/{r['op']}")
    c = Counter(d for r in ok for d in r["detectors"])
    print("\ndetectors on mutants:", dict(c))


if __name__ == "__main__":
    main()
