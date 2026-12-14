"""Per-episode table of the exam: outcome, failure taxonomy, localization, costs, notes.

Writes episodes.json and task-matrix.md next to this script. Run with PYTHONPATH set to the
BTD-v2 worktree (frognano.harness.leaf_unity.report does the per-episode analysis).
"""
from __future__ import annotations

import json
from pathlib import Path

from frognano.harness.leaf_unity.report import load_experiment_episodes

HERE = Path(__file__).parent
EX = Path("C:/Users/dungbt06/unity-harness/ex")
REPO = Path("C:/Users/dungbt06/unity-harness/unity-Harness-v2")
CELLS = {
    ("Qwen", "A2"): ("q-a2/rescue", "redrunner"),
    ("Qwen", "A1"): ("q-a1/baseline", "redrunner"),
    ("Qwen", "A0"): ("q-a0", "redrunner"),
    ("Frog", "A2"): ("f-a2/rescue", "redrunner"),
    ("Frog", "A1"): ("f-a1/baseline", "redrunner"),
    ("Qwen", "HA2"): ("q-ha2/rescue", "redrunner-heldout"),
    ("Qwen", "HA1"): ("q-ha1/baseline", "redrunner-heldout"),
    ("Frog", "HA2"): ("f-ha2/rescue", "redrunner-heldout"),
    ("Frog", "HA1"): ("f-ha1/baseline", "redrunner-heldout"),
}
CAPS = ("value_notes", "fixation_notes", "tool_repairs", "read_outlines", "test_reminders", "edit_reindent")


def notes_of(traj_path: Path) -> dict:
    if not traj_path.is_file():
        return {}
    t = json.loads(traj_path.read_text(encoding="utf-8"))
    le = t.get("leaf_extension") or {}
    out = {}
    for c in CAPS:
        v = le.get(c)
        if isinstance(v, dict):
            out[c] = sum(x for x in v.values() if isinstance(x, (int, float)))
        elif isinstance(v, list):
            out[c] = len(v)
        elif v is not None:
            out[c] = int(v)
    out["unity_tool_calls"] = le.get("unity_tool_calls")
    out["thinking_cutoffs"] = len(le.get("thinking_cutoffs") or [])
    out["n_steps"] = t.get("n_steps")
    out["context_tokens"] = t.get("context_tokens")
    return out


def main() -> None:
    rows = []
    for (model, arm), (sub, tasks) in CELLS.items():
        root = EX / sub
        eps, _ = load_experiment_episodes(
            root, tasks_dir=REPO / "tasks" / tasks, base_project=REPO / "games" / "redrunner"
        )
        for e in eps:
            traj = root / e["model"] / e["condition"] / "trajectories" / e["task"] / f"trajectory_seed-{e['seed']}.json"
            if not traj.is_file():
                hits = list(root.glob(f"*/*/trajectories/{e['task']}/trajectory_seed-{e['seed']}.json"))
                traj = hits[0] if hits else traj
            rows.append({
                "model": model, "arm": arm, "task": e["task"], "family": e["family"], "kind": e["kind"],
                "difficulty": e["difficulty"], "status": e["status"], "attempt": e["attempt"],
                "exit": e["exit_reason"], "reward": e["reward"], "clean": e["clean_success"],
                "regressions": e["regressions"], "taxonomy": e["failure_taxonomy"],
                "agent_loc": e["agent_localization"], "harness_loc": e["harness_localization"],
                "costs": e["costs"], "notes": notes_of(traj), "trajectory": str(traj),
            })
    (HERE / "episodes.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    # task matrix
    cols = [("Qwen", "A2"), ("Qwen", "A1"), ("Qwen", "A0"), ("Frog", "A2"), ("Frog", "A1")]
    by = {(r["model"], r["arm"], r["task"]): r for r in rows}
    tasks = sorted({r["task"] for r in rows if r["arm"] in ("A2", "A1", "A0")})
    lines = ["| Task | Nhóm | Loại | Độ khó | " + " | ".join(f"{m} {a}" for m, a in cols) + " |",
             "|---|---|---|---|" + "---|" * len(cols)]
    for t in tasks:
        any_r = next(r for r in rows if r["task"] == t)
        cells = []
        for m, a in cols:
            r = by.get((m, a, t))
            if r is None:
                cells.append("")
            elif r["reward"] >= 1:
                cells.append("✔" + ("" if r["clean"] else "ʳ"))
            else:
                cells.append("✘ " + (r["exit"] or "")[:10])
        lines.append(f"| {t.replace('rr-test-', '')} | {any_r['family']} | {any_r['kind']} | {any_r['difficulty']} | " + " | ".join(cells) + " |")
    (HERE / "task-matrix.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"{len(rows)} episodes")


if __name__ == "__main__":
    main()
