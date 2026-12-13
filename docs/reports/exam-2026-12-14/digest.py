"""Readable digests of exam trajectories, for failure analysis.

digests/<model>-<arm>-<task>.txt: per step the reasoning (head and tail), each tool call with
its arguments, and the observation (head), harness notes marked [harness]. Also the task's
fault (expected.json fault_locations, fault.patch) at the top.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).parent
REPO = Path("C:/Users/dungbt06/unity-harness/unity-Harness-v2")
import os
COMPACT = os.environ.get("COMPACT") == "1"
OUT = HERE / ("digests-compact" if COMPACT else "digests")
K = 0.5 if COMPACT else 1.0


def clip(text: str, n: int) -> str:
    text = str(text or "").replace("\r", "")
    return text if len(text) <= n else text[: n // 2] + f" …[{len(text) - n} chars]… " + text[-n // 2 :]


def digest(row: dict) -> str:
    task = row["task"]
    tdir = REPO / "tasks" / ("redrunner-heldout" if task.startswith("rr-ho-") else "redrunner") / task
    exp = json.loads((tdir / "tests" / "expected.json").read_text(encoding="utf-8"))
    head = [
        f"# {row['model']} {row['arm']} {task}  reward={row['reward']} exit={row['exit']} taxonomy={row['taxonomy']}",
        f"family={exp.get('family')} kind={exp.get('kind')} difficulty={exp.get('difficulty')}",
        f"targets={exp.get('target_tests')} keypoints={exp.get('target_keypoints')}",
        f"fault_locations={json.dumps(exp.get('fault_locations'), ensure_ascii=False)}",
        f"alternative={exp.get('alternative_note') or exp.get('alternative_fix')}",
        f"near_misses={exp.get('near_misses')} note={exp.get('near_miss_note')}",
        f"agent_localization={json.dumps(row['agent_loc'])}",
        f"notes={row['notes']}",
    ]
    fault = tdir / "tests" / "fault.patch"
    if fault.is_file():
        head += ["--- fault.patch (what was broken) ---", clip(fault.read_text(encoding="utf-8", errors="replace"), 2500)]
    instr = tdir / ("instruction-unity.md" if row["arm"] != "A0" else "instruction.md")
    if instr.is_file():
        head += ["--- instruction given to the agent ---", clip(instr.read_text(encoding="utf-8", errors="replace"), 1500)]
    traj = Path(row["trajectory"])
    if not traj.is_file():
        return "\n".join(head + ["(no trajectory)"])
    t = json.loads(traj.read_text(encoding="utf-8"))
    body = []
    for s in t.get("steps") or []:
        a = s.get("assistant") or {}
        body.append(f"\n## step {s.get('step')}")
        if a.get("reasoning_content"):
            body.append("think: " + clip(a["reasoning_content"], int(700 * K)))
        if a.get("content"):
            body.append("say: " + clip(a["content"], 300))
        for c in a.get("tool_calls") or []:
            f = c.get("function") or {}
            body.append(f"CALL {f.get('name')} {clip(f.get("arguments"), int(600 * K))}")
        for o in s.get("observations") or []:
            body.append(f"OBS[{o.get('tool')}] " + clip(o.get("observation"), int(900 * K)))
    grade = t.get("unity_grade") or {}
    tail = [f"\n## final: exit={t.get('exit_reason')} reward={grade.get('reward')} targets={json.dumps(grade.get('targets'))[:400]} regressions={grade.get('regressions')}"]
    return "\n".join(head + body + tail)


def main(argv: list[str]) -> None:
    rows = json.loads((HERE / "episodes.json").read_text(encoding="utf-8"))
    OUT.mkdir(exist_ok=True)
    want = set(argv)  # "Qwen:A2:rr-test-x" filters; empty = all failed A2/HA2 plus discordant pairs
    n = 0
    for r in rows:
        key = f"{r['model']}:{r['arm']}:{r['task']}"
        if want and key not in want:
            continue
        name = f"{r['model']}-{r['arm']}-{r['task'].replace('rr-test-', '').replace('rr-ho-', 'ho-')}.txt"
        (OUT / name).write_text(digest(r), encoding="utf-8")
        n += 1
    print(n, "digests in", OUT)


if __name__ == "__main__":
    main(sys.argv[1:])
