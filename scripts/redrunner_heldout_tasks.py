"""Held-out A2/A3 tasks (NEWPLAN, 2026-12-13).

The 30 test tasks have no scene-override fault (family A3), so a harness tuned
on the dev A2/A3 tasks could not show, on test, whether it generalises to that
fault class. These five tasks use objects and fields that neither dev nor test
uses (RedCharacter.m_RunSmoothTime, the runner's Rigidbody2D gravity, the
Middle_9 chest's minimum), built with the same generator and checked with the
same gate as tasks/redrunner. Ids are short (rr-ho-*): the gate's evaluator
copies Library/PackageCache into a folder named after the task, and longer ids
passed the Windows path limit. A sixth task (the death event's method set to
CloseScreen in a scene override) was dropped: its fault never failed the
hidden death test in the gate (0/10 runs).

They are graded once, in the final exam, after the harness is frozen. Until
then nothing runs on them: no agent, no localizer, no note replay.

    python scripts/redrunner_heldout_tasks.py build [--out tasks/redrunner-heldout]
    python scripts/redrunner_tasks.py gate --tasks tasks/redrunner-heldout --out DIR
    python scripts/redrunner_heldout_tasks.py hash [--out tasks/redrunner-heldout]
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

# The Rigidbody2D of the RedRunner object in RedRunner.prefab (m_GravityScale 1.5).
RUNNER_BODY = "50120193809232062"
ACCEL_SLOW = (
    "The runner barely speeds up during a run: it should accelerate from its starting speed "
    "towards its top speed of 9 within a couple of seconds."
)


def body_override(prop: str, value: str) -> rt.Edit:
    return lambda p, t: ye.add_prefab_override(p, t, RUNNER_BODY, rt.RUNNER_GUID, prop, value)


def body_field(name: str, value: str) -> rt.Edit:
    return lambda p, t: ye.set_field(p, t, ye.doc_by_id(t, RUNNER_BODY), name, value, "Rigidbody2D")


HELDOUT: list[rt.Task] = [
    rt.Task(
        "rr-ho-a3-smooth-ovr",
        "heldout",
        "A3",
        "medium",
        ACCEL_SLOW,
        [(rt.PLAY, rt.override("m_RunSmoothTime", "60"))],
        ["Run_StartsAtRunSpeedAndAccelerates"],
        ["run_accelerates"],
        alt=[
            (
                rt.PLAY,
                rt.text(
                    "propertyPath: m_RunSmoothTime\n      value: 60\n",
                    "propertyPath: m_RunSmoothTime\n      value: 5\n",
                    kind="asset",
                ),
            )
        ],
        alt_note="keep the override but give it the prefab's value",
        near={
            "prefab-only": [
                (rt.RUNNER_PREFAB, rt.field_of("Characters/RedCharacter", 0, "m_RunSmoothTime", "1"))
            ]
        },
        pair="rr-ho-a2-smooth-pfb",
    ),
    rt.Task(
        "rr-ho-a2-smooth-pfb",
        "heldout",
        "A2",
        "medium",
        ACCEL_SLOW,
        [(rt.RUNNER_PREFAB, rt.field_of("Characters/RedCharacter", 0, "m_RunSmoothTime", "60"))],
        ["Run_StartsAtRunSpeedAndAccelerates"],
        ["run_accelerates"],
        alt=[(rt.PLAY, rt.override("m_RunSmoothTime", "5"))],
        alt_note="restore the value on the scene instance instead",
        near={
            "still-slow": [
                (rt.RUNNER_PREFAB, rt.field_of("Characters/RedCharacter", 0, "m_RunSmoothTime", "40"))
            ]
        },
        pair="rr-ho-a3-smooth-ovr",
        also_acceptable=[
            {"file": rt.PLAY, "kind": "asset", "type": "PrefabInstance", "field": "m_RunSmoothTime"}
        ],
    ),
    rt.Task(
        "rr-ho-a3-gravity-ovr",
        "heldout",
        "A3",
        "medium",
        rt.JUMP_LOW,
        [(rt.PLAY, body_override("m_GravityScale", "4"))],
        ["Jump_ReachesDesignHeight"],
        ["jump_height"],
        alt=[
            (
                rt.PLAY,
                rt.text(
                    "propertyPath: m_GravityScale\n      value: 4\n",
                    "propertyPath: m_GravityScale\n      value: 1.5\n",
                    kind="asset",
                ),
            )
        ],
        alt_note="keep the override but give it the prefab's value",
        near={"prefab-only": [(rt.RUNNER_PREFAB, body_field("m_GravityScale", "1"))]},
        pair="rr-ho-a2-gravity-pfb",
    ),
    rt.Task(
        "rr-ho-a2-gravity-pfb",
        "heldout",
        "A2",
        "medium",
        rt.JUMP_LOW,
        [(rt.RUNNER_PREFAB, body_field("m_GravityScale", "4"))],
        ["Jump_ReachesDesignHeight"],
        ["jump_height"],
        alt=[(rt.PLAY, body_override("m_GravityScale", "1.5"))],
        alt_note="restore the gravity on the scene instance instead",
        near={"too-light": [(rt.RUNNER_PREFAB, body_field("m_GravityScale", "0.5"))]},
        pair="rr-ho-a3-gravity-ovr",
        also_acceptable=[
            {"file": rt.PLAY, "kind": "asset", "type": "PrefabInstance", "field": "m_GravityScale"}
        ],
    ),
    rt.Task(
        "rr-ho-a2-chest-min",
        "heldout",
        "A2",
        "medium",
        "One of the chests in the levels always drops exactly 5 coins. Chests are meant to drop 4 or 5.",
        [(rt.BLOCKS + "Middle_9.prefab", rt.field_of("Collectables/Chest", 0, "m_MinimumCoins", "5"))],
        rt.ch("Middle_9"),
        ["chest_coin_spread"],
        alt=None,
        alt_note="one field, one correct value: no distinct alternative",
        near={
            "max-raised": [
                (rt.BLOCKS + "Middle_9.prefab", rt.field_of("Collectables/Chest", 0, "m_MaximumCoins", "7"))
            ]
        },
    ),
]


def tree_digest(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(p for p in root.rglob("*") if p.is_file() and p.name != "HASHES.json"):
        digest.update(path.relative_to(root).as_posix().encode("utf-8") + b"\0")
        digest.update(path.read_bytes())
    return digest.hexdigest()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=("build", "hash"))
    ap.add_argument("--out", default=str(rt.REPO / "tasks" / "redrunner-heldout"))
    args = ap.parse_args()
    out = Path(args.out)
    if args.command == "build":
        out.mkdir(parents=True, exist_ok=True)
        rows = [rt.build_task(task, out) for task in HELDOUT]
        rt.write(out / "README.md", rt.readme(rows))
        print(f"{len(rows)} held-out tasks in {out}")
        return
    hashes = {d.name: tree_digest(d) for d in sorted(out.iterdir()) if (d / "task.toml").is_file()}
    hashes["_all"] = hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()
    (out / "HASHES.json").write_text(json.dumps(hashes, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(hashes, indent=1))


if __name__ == "__main__":
    main()
