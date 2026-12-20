"""Blind held-out benchmark for evaluating Harness V5 out-of-sample (15 tasks).

Combines:
  - 5 untouched A2/A3 scene-override tasks from `redrunner_heldout_tasks.py`
    (never evaluated on V4/V5).
  - 10 brand-new tasks (`rr-v5ho-*`) on blocks, objects, and code lines NEVER
    used in the 12 dev tasks or 30 original test tasks:
      * 4 Asset tasks (A1 missing Mace collider on Middle_1; A4 water trigger on
        Middle_10; A4 coin flag on Middle_7; A4 disabled spike collider on Middle_2)
      * 4 Code tasks (C1 inverted trigger check in Coin.cs; C3 missing Kill in
        Mace.cs; C1 constant run speed in RedCharacter.Move; C3 double coin increment
        in Coin.Collect)
      * 2 Multi-fault tasks (M on Middle_4 water+coin; M on Middle_7 saw+coin)

All 15 tasks are checked through the exact same Unity Verifier Gate as
`tasks/redrunner` (fault FAIL, gold PASS clean, near-miss FAIL) and frozen by
SHA-256 hash BEFORE any agent runs on them.

    python scripts/redrunner_v5_heldout_tasks.py build [--out tasks/redrunner-heldout-v5]
    python scripts/redrunner_tasks.py gate --tasks tasks/redrunner-heldout-v5 --out ../phase0/runs/v5-heldout-gate --repeat 1
    python scripts/redrunner_v5_heldout_tasks.py hash [--out tasks/redrunner-heldout-v5]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import redrunner_heldout_tasks as rht  # noqa: E402
import redrunner_tasks as rt  # noqa: E402

C = rt.SCRIPTS
MACE_BLOCKS = ["Middle_1", "Middle_11", "Middle_14", "Middle_15"]

NEW_V5_HELDOUT: list[rt.Task] = [
    # --- 4 NEW ASSET TASKS ON UNTOUCHED BLOCKS (Middle_1, Middle_2, Middle_7, Middle_10) ---
    rt.Task(
        "rr-v5ho-a1-mace-col",
        "heldout-v5",
        "A1",
        "hard",
        "One of the maces in the level blocks has nothing to collide with and fails to kill the runner.",
        [(rt.BLOCKS + "Middle_1.prefab", rt.remove_collider("Enemies/Mace", 0))],
        rt.hz("Middle_1"),
        ["hazard_collider"],
        alt=None,
        alt_note="restore Collider2D and m_Collider2D reference on Mace in Middle_1.prefab",
        near={
            "wrong-mace": [
                (rt.BLOCKS + "Middle_15.prefab", rt.collider_field("Enemies/Mace", 0, "m_IsTrigger", "1"))
            ]
        },
    ),
    rt.Task(
        "rr-v5ho-a4-water10",
        "heldout-v5",
        "A4",
        "hard",
        "One of the water hazards in the level blocks does not kill the runner on contact.",
        [(rt.BLOCKS + "Middle_10.prefab", rt.collider_field("Enemies/Water", 1, "m_IsTrigger", "0"))],
        rt.hz("Middle_10"),
        ["hazard_kills"],
        alt=None,
        alt_note="one collider trigger flag on Water in Middle_10.prefab",
        near={
            "other-water": [
                (rt.BLOCKS + "Middle_10.prefab", rt.collider_field("Enemies/Water", 0, "m_IsTrigger", "0"))
            ]
        },
    ),
    rt.Task(
        "rr-v5ho-a4-coin7",
        "heldout-v5",
        "A4",
        "hard",
        "One of the coins in the level blocks cannot be collected when the runner touches it.",
        [(rt.BLOCKS + "Middle_7.prefab", rt.field_of("Collectables/Coin", 2, "m_UseOnTriggerEnter2D", "0"))],
        rt.co("Middle_7"),
        ["coin_collect"],
        alt=[(rt.BLOCKS + "Middle_7.prefab", rt.collider_field("Collectables/Coin", 2, "m_IsTrigger", "0"))],
        alt_note="make the collider non-trigger so OnCollisionEnter2D fires",
        near={
            "disable-collider": [
                (rt.BLOCKS + "Middle_7.prefab", rt.collider_field("Collectables/Coin", 2, "m_Enabled", "0"))
            ]
        },
    ),
    rt.Task(
        "rr-v5ho-a4-spike2",
        "heldout-v5",
        "A4",
        "hard",
        "One of the spikes in the level blocks fails to kill the runner when landing on it.",
        [(rt.BLOCKS + "Middle_2.prefab", rt.collider_field("Enemies/Spike", 1, "m_Enabled", "0"))],
        rt.hz("Middle_2"),
        ["hazard_kills"],
        alt=None,
        alt_note="re-enable Collider2D on Spike in Middle_2.prefab",
        near={
            "set-trigger": [
                (rt.BLOCKS + "Middle_2.prefab", rt.collider_field("Enemies/Spike", 1, "m_IsTrigger", "1"))
            ]
        },
    ),
    # --- 4 NEW CODE TASKS ON UNUSED CODE LINES ---
    rt.Task(
        "rr-v5ho-c1-coin-trig",
        "heldout-v5",
        "C1",
        "easy",
        "Trigger coins throughout the level can no longer be collected when touched.",
        [
            (
                C + "Collectables/Coin.cs",
                rt.text(
                    "if (m_UseOnTriggerEnter2D && character != null)",
                    "if (!m_UseOnTriggerEnter2D && character != null)",
                    "Coin.OnTriggerEnter2D",
                ),
            )
        ],
        rt.co(*rt.COIN_BLOCKS) + ["ChestCoins_CanBeCollected"],
        ["coin_collect", "chest_coin_collect"],
        alt=None,
        alt_note="fix inverted boolean check in Coin.OnTriggerEnter2D",
        near={
            "invert-collision-too": [
                (
                    C + "Collectables/Coin.cs",
                    rt.text(
                        "Character character = collision2D.collider.GetComponent<Character> ();\n\t\t\tif (!m_UseOnTriggerEnter2D && character != null)",
                        "Character character = collision2D.collider.GetComponent<Character> ();\n\t\t\tif (m_UseOnTriggerEnter2D && character != null)",
                        "Coin.OnCollisionEnter2D",
                    ),
                )
            ]
        },
    ),
    rt.Task(
        "rr-v5ho-c3-mace-kill",
        "heldout-v5",
        "C3",
        "medium",
        "Maces no longer kill the runner on contact.",
        [
            (
                C + "Enemies/Mace.cs",
                rt.text(
                    "\t\t\t\tKill (character);\n",
                    "",
                    "Mace.OnCollisionEnter2D",
                ),
            )
        ],
        rt.hz(*MACE_BLOCKS),
        ["hazard_kills"],
        alt=[
            (
                C + "Enemies/Mace.cs",
                rt.text(
                    "\t\t\tif (character != null && !character.IsDead.Value) {\n",
                    "\t\t\tif (character != null && !character.IsDead.Value) {\n\t\t\t\tcharacter.Die (true);\n",
                ),
            )
        ],
        alt_note="call Die(true) directly on collision",
        near={
            "only-pressable": [
                (
                    C + "Enemies/Mace.cs",
                    rt.text(
                        "\t\t\t\t\tcharacter.transform.localScale = scale;\n\t\t\t\t}\n",
                        "\t\t\t\t\tcharacter.transform.localScale = scale;\n\t\t\t\t\tKill (character);\n\t\t\t\t}\n",
                    ),
                )
            ]
        },
    ),
    rt.Task(
        "rr-v5ho-c1-move-spd",
        "heldout-v5",
        "C1",
        "easy",
        "The runner starts at the expected run speed but never accelerates as the run continues.",
        [
            (
                C + "Characters/RedCharacter.cs",
                rt.text(
                    "\t\t\t\tfloat speed = m_CurrentRunSpeed;\n",
                    "\t\t\t\tfloat speed = m_RunSpeed;\n",
                    "RedCharacter.Move",
                ),
            )
        ],
        ["Run_StartsAtRunSpeedAndAccelerates"],
        ["run_accelerates"],
        alt=None,
        alt_note="use m_CurrentRunSpeed in RedCharacter.Move",
        near={
            "use-max-speed": [
                (
                    C + "Characters/RedCharacter.cs",
                    rt.text(
                        "\t\t\t\tfloat speed = m_RunSpeed;\n",
                        "\t\t\t\tfloat speed = m_MaxRunSpeed;\n",
                    ),
                )
            ]
        },
    ),
    rt.Task(
        "rr-v5ho-c3-coin-inc",
        "heldout-v5",
        "C3",
        "easy",
        "Collecting a single coin adds more than one to the coin counter.",
        [
            (
                C + "Collectables/Coin.cs",
                rt.text(
                    "GameManager.Singleton.m_Coin.Value++;",
                    "GameManager.Singleton.m_Coin.Value += 2;",
                    "Coin.Collect",
                ),
            )
        ],
        rt.co(*rt.COIN_BLOCKS) + ["ChestCoins_CanBeCollected"],
        ["coin_once", "chest_coin_collect"],
        alt=[
            (
                C + "Collectables/Coin.cs",
                rt.text(
                    "GameManager.Singleton.m_Coin.Value += 2;",
                    "GameManager.Singleton.m_Coin.Value += 1;",
                ),
            )
        ],
        alt_note="increment by 1 using += 1",
        near={
            "no-increment": [
                (
                    C + "Collectables/Coin.cs",
                    rt.text(
                        "GameManager.Singleton.m_Coin.Value += 2;",
                        "GameManager.Singleton.m_Coin.Value += 0;",
                    ),
                )
            ]
        },
    ),
    # --- 2 NEW MULTI-FAULT TASKS ON UNTOUCHED BLOCKS (Middle_4, Middle_7) ---
    rt.Task(
        "rr-v5ho-m-m4-wat-cn",
        "heldout-v5",
        "M",
        "hard",
        "In one of the level blocks, both a water hazard fails to kill the runner and a coin cannot be collected.",
        [
            (rt.BLOCKS + "Middle_4.prefab", rt.collider_field("Enemies/Water", 0, "m_IsTrigger", "0")),
            (rt.BLOCKS + "Middle_4.prefab", rt.field_of("Collectables/Coin", 3, "m_UseOnTriggerEnter2D", "0")),
        ],
        rt.hz("Middle_4") + rt.co("Middle_4"),
        ["hazard_kills", "coin_collect"],
        alt=None,
        alt_note="fix both Water trigger and Coin m_UseOnTriggerEnter2D in Middle_4.prefab",
        near={
            "only-water": [
                (rt.BLOCKS + "Middle_4.prefab", rt.collider_field("Enemies/Water", 0, "m_IsTrigger", "1"))
            ]
        },
    ),
    rt.Task(
        "rr-v5ho-m-m7-saw-cn",
        "heldout-v5",
        "M",
        "hard",
        "In one of the level blocks, a saw is inactive and fails to kill the runner, and a coin's collider is disabled.",
        [
            (rt.BLOCKS + "Middle_7.prefab", rt.set_active("Enemies/Saw", 1, False)),
            (rt.BLOCKS + "Middle_7.prefab", rt.collider_field("Collectables/Coin", 0, "m_Enabled", "0")),
        ],
        rt.hz("Middle_7") + rt.co("Middle_7"),
        ["hazard_kills", "coin_collect"],
        alt=None,
        alt_note="reactivate Saw and re-enable Coin collider in Middle_7.prefab",
        near={
            "only-saw": [
                (rt.BLOCKS + "Middle_7.prefab", rt.set_active("Enemies/Saw", 1, True))
            ]
        },
    ),
]

ALL_V5_HELDOUT: list[rt.Task] = list(rht.HELDOUT) + NEW_V5_HELDOUT


def tree_digest(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(p for p in root.rglob("*") if p.is_file() and p.name != "HASHES.json"):
        digest.update(path.relative_to(root).as_posix().encode("utf-8") + b"\0")
        digest.update(path.read_bytes())
    return digest.hexdigest()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=("build", "hash"))
    ap.add_argument("--out", default=str(rt.REPO / "tasks" / "redrunner-heldout-v5"))
    args = ap.parse_args()
    out = Path(args.out)
    if args.command == "build":
        out.mkdir(parents=True, exist_ok=True)
        rows = [rt.build_task(task, out) for task in ALL_V5_HELDOUT]
        rt.write(out / "README.md", rt.readme(rows))
        print(f"{len(rows)} blind held-out tasks built in {out}")
        return
    hashes = {d.name: tree_digest(d) for d in sorted(out.iterdir()) if (d / "task.toml").is_file()}
    hashes["_all"] = hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()
    (out / "HASHES.json").write_text(json.dumps(hashes, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(hashes, indent=1))


if __name__ == "__main__":
    main()
