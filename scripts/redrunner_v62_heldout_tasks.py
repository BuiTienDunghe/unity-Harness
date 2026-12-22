"""Held-out bug set for harness v6.2: 22 faults drawn at random (2026-12-22), before any run of v6.2.

The faults are drawn with a fixed seed (20261223) from the mutants of the two mutation studies (scripts/mutation_coverage.py)
that both test suites catch and that no earlier task uses: 6 code faults in methods no task ever used, 10 code faults at new
lines of used methods (at most 2 per method), 6 asset faults that raise an exception. Unlike the v6.1 set it is code-heavy,
because the earlier versions already repair almost every wrong asset value. Only the bug reports are written by hand, from
what the fault does in the game (symptom only, no file or object names). A condition negated as `!(a == b)` in the study is
written the way a person would write it (`a != b`); the behaviour is the same.

    python scripts/redrunner_v62_heldout_tasks.py build [--out tasks/redrunner-heldout-v62]
    python scripts/redrunner_v62_heldout_tasks.py hash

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

C = rt.SCRIPTS
OUT = rt.REPO / "tasks" / "redrunner-heldout-v62"
DRAWN = {
    (m["sample"][-2:], m["id"]): m
    for m in json.loads((Path(__file__).parent / "redrunner_v62_drawn.json").read_text("utf-8"))
}


def code(old: str, new: str, symbol: str) -> rt.Edit:
    return rt.text(old, new, symbol)


def field(mutant: tuple[str, str]) -> rt.Edit:
    m = DRAWN[mutant]
    return lambda p, t: ye.set_field(p, t, ye.doc_by_id(t, m["file_id"]), m["field"], m["value"])


def task(day: str, mutant: str, name: str, family: str, level: str, report: str, edit: rt.Edit | None = None) -> rt.Task:
    m = DRAWN[day, mutant]
    return rt.Task(
        f"rr-v62-{name}", "heldout-v62", family, level, report, [(m["file"], edit or field((day, mutant)))],
        [h.split("HiddenKeypointTests.")[-1] for h in m["hidden"]], [], alt_note=f"mutant {mutant} of sample {m['sample']}",
        near_note="drawn mutant: no hand-made near miss",
    )


TG, GM = "TerrainGenerator", "GameManager"


def tasks() -> list[rt.Task]:
    return [
        task("20", "c053", "c-coin-land", "C1", "medium",
             "Coins that jump out of a chest are collected by themselves as soon as they hit the ground.",
             code("if (!m_UseOnTriggerEnter2D && character != null) {\n\t\t\t\tCollect ();\n\t\t\t}\n\t\t}\n\n\t\tpublic override void Collect",
                  "if (!m_UseOnTriggerEnter2D || character != null) {\n\t\t\t\tCollect ();\n\t\t\t}\n\t\t}\n\n\t\tpublic override void Collect", "Coin.OnCollisionEnter2D")),
        task("19", "c172", "c-listener", "C1", "hard",
             "The runner dies, but the game does not react to it: the end screen never opens.",
             code("if (el.HasMb && el.Mb == null)", "if (el.HasMb && el.Mb != null)", "Property.ChangeValue")),
        task("20", "c149", "c-end-screen", "C3", "medium",
             "After the runner dies, the end screen does not show up.",
             code("            base.UpdateScreenStatus(open);\n", "", "EndScreen.UpdateScreenStatus")),
        task("19", "c135", "c-gen-awake", "C1", "medium",
             "There is no level when the game starts: no ground appears and the runner falls.",
             code("if ( m_Singleton != null )", "if ( m_Singleton == null )", f"{TG}.Awake")),
        task("20", "c136", "c-gen-create", "C1", "medium",
             "No level blocks are put into the game; the runner has nothing to stand on.",
             code("CreateBlock ( Block blockPrefab, Vector3 position )\n\t\t{\n\t\t\tif ( blockPrefab == null )",
                  "CreateBlock ( Block blockPrefab, Vector3 position )\n\t\t{\n\t\t\tif ( blockPrefab != null )", f"{TG}.CreateBlock")),
        task("20", "c081", "c-mace-kill", "C3", "easy",
             "A mace stops when it hits the runner, but the runner survives.",
             code("\t\t\ttarget.Die (true);\n", "", "Mace.Kill")),
        task("19", "c089", "c-spike-top", "C1", "medium",
             "Landing on spikes from above does not kill the runner.",
             code("if (isTop) {", "if (!isTop) {", "Spike.OnCollisionStay2D")),
        task("20", "c068", "c-end-run", "C3", "medium",
             "After the runner dies the end screen opens, but the run is not over: the game still counts as started.",
             code("            EndGame();\n            var endScreen", "            var endScreen", f"{GM}.DeathCrt")),
        task("19", "c131", "c-pick-cond", "C1", "medium",
             "The level keeps repeating the same pieces; many of the level blocks never come up.",
             code("if ( randomPoint < blocks [ i ].Probability )", "if ( randomPoint >= blocks [ i ].Probability )", f"{TG}.ChooseFrom")),
        task("19", "c123", "c-pick-step", "C3", "hard",
             "Some of the level blocks never come up, however long the run is.",
             code("\t\t\t\t\trandomPoint -= blocks [ i ].Probability;\n", "", f"{TG}.ChooseFrom")),
        task("20", "c076", "c-run-flag", "C1", "medium",
             "After pressing play the runner does not react: it does not run and does not jump.",
             code("m_GameRunning = true;\n            Time.timeScale = 1f;", "m_GameRunning = false;\n            Time.timeScale = 1f;", f"{GM}.ResumeGame")),
        task("20", "c051", "c-chest-extra", "C1", "medium",
             "A chest drops one coin more than it is set to.",
             code("for (int i = 0; i < coinsCount; i++) {", "for (int i = 0; i <= coinsCount; i++) {", "Chest.OnChestOpened")),
        task("19", "c137", "c-gen-start", "C3", "medium",
             "The first piece of the level is missing: the runner starts over an empty space and falls.",
             code("\t\t\t\t\tblock = ChooseFrom ( m_Settings.StartBlocks );\n", "", f"{TG}.Generate")),
        task("19", "c088", "c-saw-touch", "C1", "easy",
             "Running into a saw does nothing to the runner.",
             code("void OnCollisionEnter2D (Collision2D collision2D)\n\t\t{\n\t\t\tCharacter character = collision2D.collider.GetComponent<Character> ();\n\t\t\tif (character != null) {",
                  "void OnCollisionEnter2D (Collision2D collision2D)\n\t\t{\n\t\t\tCharacter character = collision2D.collider.GetComponent<Character> ();\n\t\t\tif (character == null) {", "Saw.OnCollisionEnter2D")),
        task("19", "c129", "c-gen-length", "C1", "medium",
             "The level is never built: the runner falls at the start of every run.",
             code("if ( m_CurrentX < m_Settings.LevelLength || m_Settings.LevelLength <= 0 )", "if ( m_CurrentX < m_Settings.LevelLength && m_Settings.LevelLength <= 0 )", f"{TG}.Generate")),
        task("19", "c095", "c-mace-touch", "C1", "medium",
             "Maces do not hurt the runner when they touch it.",
             code("if (character != null && !character.IsDead.Value) {", "if (character == null && !character.IsDead.Value) {", "Mace.OnCollisionEnter2D")),
        task("19", "a195", "a-runner-off", "A4", "medium", "The runner is not there when the game starts."),
        task("19", "a325", "a-end-id", "A2", "medium", "After the runner dies the game gets stuck: the end screen does not open."),
        task("19", "a179", "a-audio-off", "A4", "medium", "There is no sound in the game, and collecting things or dying causes errors."),
        task("20", "a191", "a-camera-off", "A4", "medium", "The game shows no picture, and errors appear when the runner dies."),
        task("19", "a326", "a-hud-id", "A2", "medium", "Restarting after a death does not work: the game does not get back to the running screen."),
        task("19", "a227", "a-manager-off", "A4", "medium", "The game does not start properly: score, coins and death do not work and there are errors."),
    ]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=("build", "hash"))
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args()
    out = Path(args.out)
    if args.command == "build":
        out.mkdir(parents=True, exist_ok=True)
        rows = [rt.build_task(t, out) for t in tasks()]
        rt.write(out / "README.md", rt.readme(rows).replace("redrunner_tasks.py build", "redrunner_v62_heldout_tasks.py build"))
        print(f"{len(rows)} tasks built in {out}")
        return
    hashes = {d.name: tree_digest(d) for d in sorted(out.iterdir()) if (d / "task.toml").is_file()}
    hashes["_all"] = hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()
    (out / "HASHES.json").write_text(json.dumps(hashes, indent=1) + "\n", encoding="utf-8")
    print(hashes["_all"])


if __name__ == "__main__":
    main()
