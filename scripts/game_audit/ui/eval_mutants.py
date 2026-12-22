"""Runs the UI audit on development mutants and counts detections (resumable).

    python scripts/game_audit/ui/eval_mutants.py --out DIR [--clean clean.jsonl] [--limit N]
    python scripts/game_audit/ui/eval_mutants.py --out DIR --summary

Mutants come from phase0/runs/mutation-2026-12-19/manifest.json (development set; the 2026-12-20 set
is held out and never opened here): every mutant of the systems ui-screens, ui-widgets, game-manager
and utils, plus one control per other system. Detected = the mutant run has an error/warning finding
whose (detector, object) pair is absent from the clean game's findings, or the project no longer
compiles (that one is counted apart: the static layer owns it).
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO))

from scripts.game_audit.ui import run as ui_run  # noqa: E402
from scripts.mutation_coverage import BASE, apply  # noqa: E402

MANIFEST = Path(r"C:\Users\dungbt06\unity-harness\phase0\runs\mutation-2026-12-19\manifest.json")  # override with --manifest
HELDOUT_OK = False  # set by --heldout-final: the one final evaluation of the frozen layer
UI_SYSTEMS = ("ui-screens", "ui-widgets", "game-manager", "utils")


def select() -> list[dict]:
    ms = json.loads(MANIFEST.read_text(encoding="utf-8"))["mutants"]
    assert HELDOUT_OK or "2026-12-20" not in str(MANIFEST), "the 2026-12-20 manifest is held out (--heldout-final)"
    chosen = [m for m in ms if m["system"] in UI_SYSTEMS]
    seen: set[str] = set()
    for m in ms:   # one control per other system, in manifest order
        if m["system"] not in UI_SYSTEMS and m["system"] not in seen:
            seen.add(m["system"])
            chosen.append(m)
    return chosen


def key(f: dict) -> tuple:
    return (f["detector"], f["anchor"].get("object") or f["anchor"].get("script"))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--clean", type=Path, default=None, help="findings.jsonl of the clean game")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--summary", action="store_true")
    ap.add_argument("--manifest", type=Path, default=None)
    ap.add_argument("--heldout-final", action="store_true")
    a = ap.parse_args()
    global MANIFEST, HELDOUT_OK
    HELDOUT_OK = a.heldout_final
    if a.manifest:
        MANIFEST = a.manifest
    a.out.mkdir(parents=True, exist_ok=True)
    results = a.out / "results.jsonl"
    done = {json.loads(l)["id"]: json.loads(l) for l in results.read_text(encoding="utf-8").splitlines()} if results.exists() else {}
    clean_path = a.clean or a.out / "clean.jsonl"
    clean = {key(json.loads(l)) for l in clean_path.read_text(encoding="utf-8").splitlines() if l.strip()}
    if a.summary:
        summary(done, select())
        return
    todo = [m for m in select() if m["id"] not in done]
    if a.limit:
        todo = todo[: a.limit]
    scratch = ui_run.WORKSPACE / "mut-copy"
    for m in todo:
        t0 = time.monotonic()
        row = {"id": m["id"], "system": m["system"], "kind": m["kind"], "file": m["file"], "op": m.get("op")}
        try:
            if scratch.exists():
                shutil.rmtree(scratch, ignore_errors=True)
            shutil.copytree(BASE, scratch / "Assets")
            apply(m, scratch / "Assets")
            findings, res = ui_run.audit(scratch / "Assets", tag="m", timeout=420)
            row["status"] = res["status"]
            fl = [f.to_json() for f in findings]
            new = [f for f in fl if f["severity"] in ("error", "warning") and f["detector"] != "ui.not_run" and key(f) not in clean]
            row["new"] = [{"detector": f["detector"], "severity": f["severity"], "object": f["anchor"].get("object"),
                           "message": f["message"][:160]} for f in new[:10]]
            row["n_new"] = len(new)
            row["detected"] = bool(new) and res["status"] == "ok"
            row["compile"] = res["status"] == "compile"
            mutated_obj = Path(m["file"]).stem
            row["anchor_hits_mutated"] = any(mutated_obj.lower() in json.dumps(f).lower() for f in new)
        except Exception as e:  # noqa: BLE001
            row["status"] = "infra"
            row["error"] = repr(e)[:300]
        row["seconds"] = round(time.monotonic() - t0, 1)
        with results.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
        print(json.dumps({k: row.get(k) for k in ("id", "system", "status", "detected", "n_new", "seconds")}), flush=True)
    shutil.rmtree(scratch, ignore_errors=True)


RUNTIME_OVERLAP = ("ui.start_screen_never_opens", "ui.end_screen_never_opens", "ui.state_not_reached",
                   "ui.exception_during_action", "ui.probe_error")


def mutated_object(m: dict) -> str:
    """Name of the GameObject (asset mutant) or class (code mutant) the mutant touched."""
    if m["kind"] == "code":
        return Path(m["file"]).stem
    text = (BASE / "Scenes" / "Play.unity").read_text(encoding="utf-8")
    fid = str(m["file_id"])
    mm = re.search(rf"^--- !u!\d+ &{fid}\n(.*?)(?=^--- )", text, re.M | re.S)
    owner = re.search(r"m_GameObject: \{fileID: (\d+)\}", mm.group(1)) if mm else None
    gid = owner.group(1) if owner else fid
    nm = re.search(rf"^--- !u!1 &{gid}\n.*?m_Name: (.*?)\n", text, re.M | re.S)
    return nm.group(1) if nm else "?"


def norm(x: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (x or "").lower())


def summary(done: dict, chosen: list[dict]) -> None:
    by_id = {m["id"]: m for m in chosen}
    rows = [done[i] for i in by_id if i in done]
    for r in rows:
        target = norm(mutated_object(by_id[r["id"]]))
        r["target"] = mutated_object(by_id[r["id"]])
        r["anchor_hit"] = any(target and (target in norm(n["object"]) or norm(n["object"]) in target and norm(n["object"]))
                              for n in r.get("new", []))
        r["ui_specific"] = any(n["detector"] not in RUNTIME_OVERLAP for n in r.get("new", []))
    ui = [r for r in rows if r["system"] in UI_SYSTEMS]
    ctl = [r for r in rows if r["system"] not in UI_SYSTEMS]
    for name, grp in (("ui systems", ui), ("controls", ctl)):
        ok = [r for r in grp if r["status"] == "ok"]
        print(f"{name}: {len(grp)} run, {len(ok)} ok, detected {sum(r['detected'] for r in ok)}/{len(ok)}, "
              f"of which UI-specific checks {sum(r['detected'] and r['ui_specific'] for r in ok)}, anchor on the mutated object {sum(r['detected'] and r['anchor_hit'] for r in ok)}, "
              f"compile-fail {sum(r['compile'] for r in grp)}, infra/timeout {sum(r['status'] not in ('ok', 'compile') for r in grp)}")
    by: dict[str, list] = {}
    for r in ui:
        by.setdefault(r["system"] + "/" + r["kind"], []).append(r)
    for s, grp in sorted(by.items()):
        ok = [r for r in grp if r["status"] == "ok"]
        print(f"  {s}: detected {sum(r['detected'] for r in ok)}/{len(ok)} (compile-fail {sum(r['compile'] for r in grp)})")
    det: dict[str, int] = {}
    for r in rows:
        for d in {n["detector"] for n in r.get("new", [])}:
            det[d] = det.get(d, 0) + 1
    print("mutants per detector:", dict(sorted(det.items(), key=lambda kv: -kv[1])))
    for r in rows:
        print(r["id"], r["system"], r["kind"], r["status"], "DET" if r["detected"] else "-", "anchor" if r["anchor_hit"] else "", "|",
              r["target"], "|", sorted({n["detector"] for n in r.get("new", [])}))


if __name__ == "__main__":
    main()
