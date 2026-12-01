"""Recompute edited locations, localization metrics and failure labels for finished episodes
by replaying the agent's edits from trajectory.jsonl on a fresh copy of the task. Use after a
fix to the measurement code; repair success is not touched.

  python scripts/recompute_localization.py runs/pilot-headless
"""
import json
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from harness.evaluator import edited_locations, localization_metrics  # noqa: E402
from harness.mutation import changed_symbol  # noqa: E402
from harness.runner import REPO  # noqa: E402
from harness.tasks import load_tasks, materialize  # noqa: E402
from harness.taxonomy import labels  # noqa: E402

tasks = {t.id: t for t in load_tasks(REPO / "tasks/pilot")}
changed = 0
for res_path in sorted(Path(sys.argv[1]).rglob("result.json")):
    r = json.loads(res_path.read_text(encoding="utf-8"))
    events = [json.loads(l) for l in (res_path.parent / "trajectory.jsonl").read_text(encoding="utf-8").splitlines()]
    tool_events = [e for e in events if e.get("type") == "tool"]
    tmp = Path(tempfile.mkdtemp())
    m = materialize(tasks[r["task"]], tmp / "ws")
    for e in tool_events:
        if not e.get("ok") or e["tool"] not in ("edit", "write"):
            continue
        a = e["args"]
        p = m.workspace / a["path"].replace("\\", "/").lstrip("./")
        before = p.read_text(encoding="utf-8") if p.exists() else ""
        after = before.replace(a["old"], a["new"], 1) if e["tool"] == "edit" else a["content"]
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(after, encoding="utf-8")
        if p.suffix == ".cs":
            for t in e.get("touched") or []:
                t["symbol"] = changed_symbol(before, after) if before != after else None
    shutil.rmtree(tmp, ignore_errors=True)
    preds = edited_locations(tool_events)
    loc = localization_metrics(preds, r["fault_locations"])
    new_labels = labels(r["kind"], r["fault_locations"], tool_events,
                        {"success": r["success"], "corrupted_assets": r["corrupted_assets"], "compile_errors": []},
                        loc, r["stop_reason"])
    if loc != r["localization"] or new_labels != r["failure_labels"]:
        changed += 1
    r.setdefault("localization_v1", r["localization"])
    r.update(edited_locations=preds, localization=loc, failure_labels=new_labels)
    res_path.write_text(json.dumps(r, indent=1, default=str), encoding="utf-8")
print(f"updated {changed} episodes")
