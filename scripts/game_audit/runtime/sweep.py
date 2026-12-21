"""Runs the runtime audit over a stratified sample of development mutants, one Editor at a time, resumable.

    python scripts/game_audit/runtime/sweep.py run --out ~/audit-rt/sweep [--clean 2]
    python scripts/game_audit/runtime/sweep.py summary --out ~/audit-rt/sweep

Development manifest only (mutation-2026-12-19); the held-out 2026-12-20 manifest is never read here. Traces are
kept per mutant so the verdict rules can be re-run (`summary --reanalyse`) without Unity.
"""

from __future__ import annotations

import argparse
import json
import random
import shutil
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "scripts"))

import mutation_coverage as mc  # noqa: E402
from scripts.game_audit.runtime import invariants, unity_run  # noqa: E402
from scripts.game_audit.runtime.run import compile_findings  # noqa: E402
from scripts.game_audit.runtime.trace import Trace  # noqa: E402

MANIFEST = Path(r"C:\Users\dungbt06\unity-harness\phase0\runs\mutation-2026-12-19\manifest.json")
SEED = 20261221
QUOTA = {  # (kind, system) -> how many
    ("code", "character"): 5, ("code", "chest"): 3, ("code", "coins"): 3, ("code", "hazards"): 4, ("code", "terrain"): 4,
    ("code", "game-manager"): 4, ("code", "camera"): 2, ("code", "path-motion"): 2, ("code", "ui-screens"): 2, ("code", "eye"): 1,
    ("asset", "character"): 3, ("asset", "chest"): 3, ("asset", "coins"): 3, ("asset", "hazards"): 5, ("asset", "level-geometry"): 5,
    ("asset", "terrain"): 2, ("asset", "path-motion"): 2, ("asset", "game-manager"): 1, ("asset", "camera"): 1,
}


def sample() -> list[dict]:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    if manifest["base_assets_hash"] != mc.tree_hash(mc.BASE):
        raise SystemExit("games/redrunner/Assets differs from the manifest base")
    rng = random.Random(SEED)
    picked = []
    for (kind, system), n in QUOTA.items():
        pool = [m for m in manifest["mutants"] if m["kind"] == kind and m["system"] == system]
        rng.shuffle(pool)
        picked += pool[:n]
    return picked


def brief(f) -> dict:
    return {"detector": f.detector, "severity": f.severity, "anchor": {k: v for k, v in f.anchor.__dict__.items() if v is not None},
            "message": f.message}


def analyse(trace_path: Path | None, compile_errors: list[str]) -> list:
    out = compile_findings(compile_errors)
    if not compile_errors:
        out += invariants.all_findings(Trace.load(trace_path))
    return out


def run_one(m: dict | None, tag: str, out: Path) -> dict:
    scratch = unity_run.WORKSPACE / f"s-{tag}"
    if scratch.exists():
        mc.remove_path(scratch)
    row: dict = {"id": tag, "probe": unity_run.probe_hash()}
    t0 = time.monotonic()
    try:
        shutil.copytree(mc.BASE, scratch / "Assets")
        if m is not None:
            rel = mc.apply(m, scratch / "Assets")
            row["mutation_applied"] = (scratch / "Assets" / rel).read_bytes() != (mc.BASE / rel).read_bytes()
        keep = out / "runs" / tag
        run = unity_run.run_probe(scratch / "Assets", tag, timeout=600, keep=keep)
        findings = analyse(run.trace, run.compile_errors)
        row |= {"seconds": run.seconds, "timed_out": run.timed_out, "compile": bool(run.compile_errors),
                "findings": [brief(f) for f in findings]}
    except Exception as exc:  # noqa: BLE001
        row["error"] = repr(exc)[:400]
    finally:
        mc.remove_path(scratch)
    row["wall"] = round(time.monotonic() - t0, 1)
    if m is not None:
        row |= {k: m.get(k) for k in ("kind", "system", "op", "file", "line", "object", "field", "type", "value", "old", "detail")}
    return row


def run(args) -> None:
    out = Path(args.out).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    res = out / "results.jsonl"
    done = {json.loads(l)["id"] for l in res.read_text().splitlines()} if res.exists() else set()
    jobs = [(f"clean{i}", None) for i in range(args.clean)] + [(m["id"], m) for m in sample()]
    for tag, m in jobs:
        if tag in done:
            continue
        row = run_one(m, tag, out)
        with res.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
        print(json.dumps({k: row.get(k) for k in ("id", "seconds", "compile", "error")} | {"n": len(row.get("findings", []))}), flush=True)
    print("SWEEP_DONE", flush=True)


def hit(row: dict, f: dict) -> tuple[bool, bool]:
    """(anchor names the mutated file or script, anchor names the mutated object) for a finding of a mutant row."""
    a = f["anchor"]
    stem = Path(row.get("file") or "").stem
    file_hit = a.get("file") == row.get("file") or (a.get("script") == stem and row.get("kind") == "code") \
        or (row.get("kind") == "code" and Path(a.get("file") or "").stem == stem)
    obj_hit = bool(row.get("object")) and a.get("object") == row.get("object") and a.get("file") == row.get("file")
    return bool(file_hit), obj_hit


def summary(args) -> None:
    out = Path(args.out).expanduser()
    rows = [json.loads(l) for l in (out / "results.jsonl").read_text().splitlines()]
    if args.reanalyse:
        for r in rows:
            tp = out / "runs" / r["id"] / "trace.jsonl"
            if tp.exists() and not r.get("compile"):
                r["findings"] = [brief(f) for f in invariants.all_findings(Trace.load(tp))]
    clean = [r for r in rows if r["id"].startswith("clean")]
    mut = [r for r in rows if not r["id"].startswith("clean")]
    print("clean runs:", [(r["id"], len(r.get("findings", [])), r.get("seconds")) for r in clean])
    base = {(f["detector"], json.dumps(f["anchor"], sort_keys=True)) for r in clean for f in r.get("findings", [])}
    table: dict = {}
    lines = []
    for r in mut:
        fs = [f for f in r.get("findings", []) if f["severity"] in ("error", "warning")
              and (f["detector"], json.dumps(f["anchor"], sort_keys=True)) not in base]
        info = [f for f in r.get("findings", []) if f["severity"] == "info"]
        detected = bool(fs) or r.get("timed_out")
        kinds = sorted({f["detector"].split(".", 1)[1] for f in fs})
        hits = [hit(r, f) for f in fs]
        key = (r.get("kind"), r.get("system"))
        t = table.setdefault(key, {"n": 0, "det": 0, "comp": 0, "file_hit": 0, "obj_hit": 0, "err": 0})
        t["n"] += 1
        t["det"] += bool(detected)
        t["comp"] += bool(r.get("compile"))
        t["err"] += bool(r.get("error"))
        t["file_hit"] += any(h[0] for h in hits)
        t["obj_hit"] += any(h[1] for h in hits)
        lines.append((r["id"], r.get("kind"), r.get("system"), r.get("op"), r.get("file", "").split("/")[-1], r.get("line") or r.get("object"),
                      "COMPILE" if r.get("compile") else ("ERR" if r.get("error") else ("DET" if detected else "miss")), ",".join(kinds)[:90],
                      "file" if any(h[0] for h in hits) else "", "obj" if any(h[1] for h in hits) else "", len(info)))
    for ln in lines:
        print(" | ".join(str(x) for x in ln))
    print()
    tot = {k: sum(t[k] for t in table.values()) for k in ("n", "det", "comp", "file_hit", "obj_hit", "err")}
    for key, t in sorted(table.items()):
        print(key, t)
    print("TOTAL", tot, "excluding compile/err:", tot["det"] - tot["comp"], "/", tot["n"] - tot["comp"] - tot["err"])


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--out", default=str(Path.home() / "audit-rt" / "sweep_v2"))
    r.add_argument("--clean", type=int, default=2)
    s = sub.add_parser("summary")
    s.add_argument("--out", default=str(Path.home() / "audit-rt" / "sweep_v2"))
    s.add_argument("--reanalyse", action="store_true")
    args = ap.parse_args()
    {"run": run, "summary": summary}[args.cmd](args)


if __name__ == "__main__":
    main()
