"""New held-out bug set for harness v6.1: 12 faults drawn at random (2026-12-22), after v6.1 was frozen.

The faults are not chosen by hand. They are drawn with a fixed seed from the mutants of the two mutation studies
(scripts/mutation_coverage.py, samples 20261219 and 20261220) that both test suites catch by a wrong result, at places no
earlier task uses: 6 in code and 6 in assets, at most 2 per game system. Only the bug reports are written by hand, from
what the fault does in the game (symptom only, no file or object names).

    python scripts/redrunner_v61_heldout_tasks.py build [--out tasks/redrunner-heldout-v61]
    python scripts/redrunner_v61_heldout_tasks.py hash

The hidden tests that fail on each fault are those the mutation study recorded; the unchanged game passes all of them.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import redrunner_tasks as rt  # noqa: E402
from frognano.unity import yaml_edits as ye  # noqa: E402
from redrunner_v5_heldout_tasks import tree_digest  # noqa: E402

C, B = rt.SCRIPTS, rt.BLOCKS
OUT = rt.REPO / "tasks" / "redrunner-heldout-v61"


def field(file_id: str, name: str, value: str) -> rt.Edit:
    return lambda p, t: ye.set_field(p, t, ye.doc_by_id(t, file_id), name, value)


def task(mutant: str, name: str, family: str, level: str, report: str, fault: rt.FileEdit) -> rt.Task:
    drawn = json.loads((Path(__file__).parent / "redrunner_v61_drawn.json").read_text("utf-8"))
    return rt.Task(
        f"rr-v61-{name}", "heldout-v61", family, level, report, [fault],
        drawn[mutant]["hidden"], [], alt_note=f"mutant {mutant} of sample {drawn[mutant]['sample']}",
        near_note="drawn mutant: no hand-made near miss",
    )


def tasks() -> list[rt.Task]:
    return [
        task("c039", "c-ground", "C1", "medium",
             "The runner can jump again while it is still in the air.",
             (C + "Utilities/GroundCheck.cs", rt.text("bool grounded2 = hit2 != null && hit2", "bool grounded2 = hit2 != null || hit2", "GroundCheck.Update"))),
        task("c139", "c-choose", "C1", "medium",
             "When a run starts there is no level: no ground appears and the runner just falls.",
             (C + "TerrainGeneration/TerrainGenerator.cs", rt.text("ChooseFrom ( Block[] blocks )\n\t\t{\n\t\t\tif ( blocks.Length <= 0 )", "ChooseFrom ( Block[] blocks )\n\t\t{\n\t\t\tif ( blocks.Length > 0 )", "TerrainGenerator.ChooseFrom"))),
        task("c121", "c-skeleton", "C3", "medium",
             "After the runner has died and the game is restarted, its body parts stay loose instead of going back to normal.",
             (C + "Skeleton/Skeleton.cs", rt.text("\t\t\t\tm_IsActive = active;\n", "", "Skeleton.SetActive"))),
        task("c087", "c-saw-kill", "C3", "easy",
             "Saws no longer kill the runner on contact.",
             (C + "Enemies/Saw.cs", rt.text("\t\t\ttarget.Die (true);\n", "", "Saw.Kill"))),
        task("c076", "c-resume", "C1", "easy",
             "The game stays frozen after a run starts: nothing moves.",
             (C + "GameManager.cs", rt.text("m_GameRunning = true;\n            Time.timeScale = 1f;", "m_GameRunning = true;\n            Time.timeScale = 0f;", "GameManager.ResumeGame"))),
        task("c079", "c-end-stop", "C3", "easy",
             "When the runner dies, the end screen opens but the game keeps running behind it.",
             (C + "GameManager.cs", rt.text("m_GameStarted = false;\n            StopGame();\n", "m_GameStarted = false;\n", "GameManager.EndGame"))),
        task("a233", "a-water9", "A4", "hard",
             "One of the water hazards in the level blocks does not kill the runner on contact.",
             (B + "Middle_9.prefab", field(DRAWN("a233"), "m_Enabled", "0"))),
        task("a214", "a-coin3", "A4", "hard",
             "One of the coins in the level blocks cannot be collected when the runner touches it.",
             (B + "Middle_3.prefab", field(DRAWN("a214"), "m_UseOnTriggerEnter2D", "0"))),
        task("a210", "a-coin13", "A4", "hard",
             "One of the coins in the level blocks cannot be collected: the runner bumps into it.",
             (B + "Middle_13.prefab", field(DRAWN("a210"), "m_IsTrigger", "0"))),
        task("a240", "a-saw7", "A4", "hard",
             "One of the saws that belong in the level blocks is not there when the block appears.",
             (B + "Middle_7.prefab", field(DRAWN("a240"), "m_IsActive", "0"))),
        task("a305", "a-block10", "A2", "medium",
             "One of the level blocks never comes up, however long the run is.",
             (B + "Middle_10.prefab", field(DRAWN("a305"), "m_Probability", "0"))),
        task("a251", "a-start-ground", "A4", "medium",
             "A piece of ground is missing at the very start of the level and the runner falls through.",
             (B + "Start.prefab", field(DRAWN("a251"), "m_IsActive", "0"))),
    ]


def DRAWN(mutant: str) -> str:
    drawn = json.loads((Path(__file__).parent / "redrunner_v61_drawn.json").read_text("utf-8"))
    return drawn[mutant]["file_id"]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=("build", "hash"))
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args()
    out = Path(args.out)
    if args.command == "build":
        out.mkdir(parents=True, exist_ok=True)
        rows = [rt.build_task(t, out) for t in tasks()]
        rt.write(out / "README.md", rt.readme(rows).replace("redrunner_tasks.py build", "redrunner_v61_heldout_tasks.py build"))
        print(f"{len(rows)} tasks built in {out}")
        return
    hashes = {d.name: tree_digest(d) for d in sorted(out.iterdir()) if (d / "task.toml").is_file()}
    hashes["_all"] = hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()
    (out / "HASHES.json").write_text(json.dumps(hashes, indent=1) + "\n", encoding="utf-8")
    print(hashes["_all"])


if __name__ == "__main__":
    main()
