"""Measures game_audit on known bugs: mutants, and final states the models left broken.

    python scripts/game_audit/evaluate.py mutants --manifest M.json --out DIR [--layers static,runtime,ui]
        [--ids c001 a002 ...] [--sample N --seed S]
    python scripts/game_audit/evaluate.py states --out DIR [--layers static,runtime]
    python scripts/game_audit/evaluate.py summary --out DIR

mutants  For each mutant: copy games/redrunner/Assets, apply it (scripts/mutation_coverage.py:apply),
         run the chosen layers, keep the findings. The clean game is run once first; a mutant is
         DETECTED when a finding that the clean game does not have appears (error/warning, or a
         fused bug), and LOCATED when such a finding's anchor names the mutated file (and the
         mutated object or line when the layer can tell).
states   Final states that the Strong regrade marked broken although the old grader called them
         clean (phase0/runs/mutation-2026-12-19). Layers run on the model's final Assets with
         --before the task's own faulty workspace; the reference is the pre-edit game, never the
         original. DETECTED = a new finding versus the pre-edit game.
summary  Tables from DIR/rows.jsonl.

Resumable: rows already in DIR/rows.jsonl are skipped. Layers run one after another as
subprocesses (`<layer>/run.py --assets ... --out ...`), so a layer that is missing is reported,
not fatal.
"""

from __future__ import annotations

import argparse
import json
import random
import shutil
import subprocess
import sys
import time
from collections import defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from scripts.game_audit.evidence import Anchor, read_jsonl  # noqa: E402
from scripts.game_audit.fuse import finding_key, fuse  # noqa: E402

BASE = REPO / "games" / "redrunner" / "Assets"
SETTINGS = REPO / "games" / "redrunner" / "ProjectSettings"
PY = sys.executable
SCRATCH = Path.home() / "audit-eval"
MUT19 = REPO.parent / "phase0" / "runs" / "mutation-2026-12-19"


def run_layer(layer: str, assets: Path, out: Path, before: Path | None = None) -> dict:
    script = REPO / "scripts" / "game_audit" / layer / "run.py"
    if not script.exists():
        return {"layer": layer, "status": "missing"}
    cmd = [PY, str(script), "--assets", str(assets), "--out", str(out)]
    if layer == "static":
        cmd += ["--project-settings", str(SETTINGS)]
    if before is not None and layer != "static":
        cmd += ["--before", str(before)]
    t0 = time.monotonic()
    env = {**__import__("os").environ, "PYTHONPATH": str(REPO)}
    p = subprocess.run(cmd, cwd=REPO, env=env, capture_output=True, text=True, timeout=1800)
    return {"layer": layer, "status": "ok" if p.returncode == 0 and out.exists() else "fail",
            "seconds": round(time.monotonic() - t0, 1), "stderr": p.stderr[-600:] if p.returncode else ""}


def audit(assets: Path, outdir: Path, layers: list[str], before: Path | None = None) -> dict:
    outdir.mkdir(parents=True, exist_ok=True)
    runs = {}
    for layer in layers:
        out = outdir / f"{layer}.jsonl"
        runs[layer] = out if out.exists() else None
        if runs[layer] is None:
            info = run_layer(layer, assets, out, before)
            (outdir / f"{layer}.status.json").write_text(json.dumps(info))
            runs[layer] = out if out.exists() else None
    return runs


def new_findings(paths: dict, base_paths: dict) -> list:
    base = {finding_key(f) for p in base_paths.values() if p for f in read_jsonl(p)}
    return [f for p in paths.values() if p for f in read_jsonl(p) if finding_key(f) not in base]


def located(a: Anchor, m: dict) -> bool:
    if not a.file or a.file.replace("\\", "/") != m["file"]:
        return False
    if m["kind"] == "code":
        return a.line is None or abs(a.line - m["line"]) <= 3 or a.method == m.get("method")
    return (a.file_id in (None, m.get("file_id"))) or a.object == m.get("object")


def row_for(m: dict | None, fs: list, statuses: dict) -> dict:
    strong = [f for f in fs if f.severity in ("error", "warning")]
    bugs = [b for b in fuse(fs) if b["is_bug"]]
    row = {"n_new": len(fs), "n_new_strong": len(strong), "n_bugs": len(bugs),
           "detected": bool(strong or bugs),
           "by_layer": sorted({f.layer for f in strong}),
           "detectors": sorted({f.detector for f in strong}), "status": statuses}
    if m is not None:
        row["located"] = any(located(f.anchor, m) for f in strong) or any(
            located(Anchor(**b["root"]), m) for b in bugs)
    return row


def statuses(outdir: Path, layers: list[str]) -> dict:
    s = {}
    for layer in layers:
        p = outdir / f"{layer}.status.json"
        s[layer] = json.loads(p.read_text())["status"] if p.exists() else "cached"
    return s


def cmd_mutants(args) -> None:
    sys.path.insert(0, str(REPO / "scripts"))
    import mutation_coverage as mc  # noqa: E402
    layers = args.layers.split(",")
    man = json.loads(Path(args.manifest).read_text())
    muts = [m for m in man["mutants"]] if "mutants" in man else man
    if args.ids:
        muts = [m for m in muts if m["id"] in set(args.ids)]
    if args.sample:
        by = defaultdict(list)
        for m in muts:
            by[m["system"]].append(m)
        rng = random.Random(args.seed)
        pick = []
        while len(pick) < args.sample and any(by.values()):
            for k in sorted(by):
                if by[k] and len(pick) < args.sample:
                    pick.append(by[k].pop(rng.randrange(len(by[k]))))
        muts = pick
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    base_runs = audit(BASE, out / "clean", layers)
    rows_path = out / "rows.jsonl"
    done = {json.loads(l)["id"] for l in rows_path.read_text().splitlines()} if rows_path.exists() else set()
    for m in muts:
        if m["id"] in done:
            continue
        work = SCRATCH / m["id"]
        if work.exists():
            shutil.rmtree(work, ignore_errors=True)
        try:
            shutil.copytree(BASE, work / "Assets")
            mc.apply(m, work / "Assets")
            runs = audit(work / "Assets", out / "mutants" / m["id"], layers)
            row = {"id": m["id"], "kind": m["kind"], "system": m["system"], "op": m["op"], "file": m["file"]}
            row |= row_for(m, new_findings(runs, base_runs), statuses(out / "mutants" / m["id"], layers))
        except Exception as e:  # noqa: BLE001
            row = {"id": m["id"], "error": repr(e)[:300]}
        finally:
            shutil.rmtree(work, ignore_errors=True)
        with rows_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
        print(json.dumps({k: row.get(k) for k in ("id", "detected", "located", "by_layer")}), flush=True)


def broken_states() -> list[dict]:
    states = json.loads((MUT19 / "clean_states.json").read_text())
    res = {json.loads(l)["i"]: json.loads(l) for l in (MUT19 / "regrade" / "results.jsonl").read_text().splitlines()}
    out = []
    for i, st in enumerate(states):
        r = res.get(i)
        if r and r["outcome"] == "broken":
            out.append({"i": i, "task": st["task"], "assets": st["assets"][0], "failed": sorted(r.get("failed") or {})})
    return out


def task_dir(task: str) -> Path:
    sets = {"dev": "redrunner", "test": "redrunner", "ho": "redrunner-heldout", "v5ho": "redrunner-heldout-v5"}
    return REPO / "tasks" / sets[task.split("-")[1]] / task


def cmd_states(args) -> None:
    from frognano.datasets.workspace import task_workspace
    from frognano.unity.kept_assets import restore_task_assets
    layers = args.layers.split(",")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    rows_path = out / "rows.jsonl"
    done = {json.loads(l)["id"] for l in rows_path.read_text().splitlines()} if rows_path.exists() else set()
    for st in broken_states():
        sid = f"s{st['i']:03d}"
        if sid in done:
            continue
        work = SCRATCH / sid
        shutil.rmtree(work, ignore_errors=True)
        try:
            td = task_dir(st["task"])
            before = task_workspace(td).path / "Assets"
            restore_task_assets(Path(st["assets"]), td, work / "Assets")
            pre = audit(before, out / "before" / st["task"], layers)
            runs = audit(work / "Assets", out / "states" / sid, layers, before=before)
            row = {"id": sid, "task": st["task"], "strong_failed": st["failed"]}
            row |= row_for(None, new_findings(runs, pre), statuses(out / "states" / sid, layers))
        except Exception as e:  # noqa: BLE001
            row = {"id": sid, "task": st["task"], "error": repr(e)[:300]}
        finally:
            shutil.rmtree(work, ignore_errors=True)
        with rows_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
        print(json.dumps({k: row.get(k) for k in ("id", "task", "detected", "by_layer")}), flush=True)


def cmd_summary(args) -> None:
    rows = [json.loads(l) for l in (Path(args.out) / "rows.jsonl").read_text().splitlines()]
    ok = [r for r in rows if "error" not in r]
    print(f"rows {len(rows)}, errors {len(rows) - len(ok)}")
    print(f"detected {sum(r['detected'] for r in ok)}/{len(ok)}", end="")
    if ok and "located" in ok[0]:
        print(f", located {sum(r.get('located', False) for r in ok)}/{len(ok)}")
    else:
        print()
    for key in ("kind", "system", "task"):
        if ok and key in ok[0]:
            t = defaultdict(lambda: [0, 0])
            for r in ok:
                t[r[key]][0] += r["detected"]
                t[r[key]][1] += 1
            print(key, {k: f"{a}/{b}" for k, (a, b) in sorted(t.items())})
    lay = defaultdict(int)
    for r in ok:
        for l in r.get("by_layer", []):
            lay[l] += 1
    print("detected by layer", dict(lay))


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("mutants")
    a.add_argument("--manifest", required=True)
    a.add_argument("--out", required=True)
    a.add_argument("--layers", default="static")
    a.add_argument("--ids", nargs="*")
    a.add_argument("--sample", type=int)
    a.add_argument("--seed", type=int, default=20261221)
    b = sub.add_parser("states")
    b.add_argument("--out", required=True)
    b.add_argument("--layers", default="static")
    c = sub.add_parser("summary")
    c.add_argument("--out", required=True)
    args = ap.parse_args()
    {"mutants": cmd_mutants, "states": cmd_states, "summary": cmd_summary}[args.cmd](args)


if __name__ == "__main__":
    main()
