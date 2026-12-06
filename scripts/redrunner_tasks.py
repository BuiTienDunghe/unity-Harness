"""Build and check the RedRunner task set (step 6, phase P3).

    python scripts/redrunner_tasks.py build [--out tasks/redrunner]
    python scripts/redrunner_tasks.py gate --out DIR [--task ID ...] [--workers 1] [--repeat 5]

build  Writes one Harbor task folder per entry of TASKS on the shared base project
       games/redrunner: the faulty files as the workspace overlay, the pristine files as the
       reference solution, the hidden tests of games/redrunner-hidden, the fault-location ground
       truth, the patches, and the alternative fix and near-miss fixes the gate grades.
gate   Grades every task with the Unity evaluator (docs/task-test-references.md, section 2):
       - the faulty project 5 times: every declared target fails, every other hidden test passes,
         the same way each time, and not by a compile error;
       - the visible suite on the faulty project once: at least one visible test fails;
       - the alternative fix: reward 1 with no regression;
       - each near-miss fix: not a clean success;
       - the reference solution: the faulty files plus the solution equal the base project byte for
         byte, so the base project graded 5 times stands for every task's reference solution.
       Writes DIR/gate.jsonl (one row per grade) and DIR/summary.json.

Every fault is declared with the hidden tests it must fail before anything is run. The
targets were checked once per fault on 2026-12-05 (phase0/runs/p3-tasks-2026-12-05).
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import re
import shutil
import sys
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from frognano.datasets.workspace import apply_overlay, task_workspace  # noqa: E402
from frognano.unity import yaml_edits as ye  # noqa: E402
from frognano.unity.evaluator import (  # noqa: E402
    HiddenAssembly,
    UnityEvaluator,
    UnityGrade,
    build_project,
)
from frognano.unity.session import remove_path, short_name  # noqa: E402

BASE = REPO / "games" / "redrunner"
HIDDEN = REPO / "games" / "redrunner-hidden" / "Assets"
SCRIPTS = "Assets/Scripts/RedRunner/"
BLOCKS = "Assets/Prefabs/Blocks/"
PLAY = "Assets/Scenes/Play.unity"
SETTINGS = "Assets/Generation Settings.asset"
RUNNER_PREFAB = "Assets/Prefabs/RedRunner.prefab"
RUNNER_GUID = "639fab1b9d4c44d44908b5a6ecaceafc"  # RedRunner.prefab
RED_CHARACTER = (
    "114034318196363972"  # the RedCharacter component inside RedRunner.prefab
)

Edit = Callable[[str, str], "tuple[str, ye.Location]"]
FileEdit = tuple[str, Edit]


def guid(script: str) -> str:
    meta = BASE / (SCRIPTS + script + ".cs.meta")
    return re.search(r"guid: (\w+)", meta.read_text(encoding="utf-8")).group(1)


def script_name(script_guid: str) -> str | None:
    """The class name of the game script with this GUID (its .cs file name)."""
    if not _SCRIPT_NAMES:
        for meta in (BASE / "Assets").rglob("*.cs.meta"):
            m = re.search(r"guid: (\w+)", meta.read_text(encoding="utf-8"))
            if m:
                _SCRIPT_NAMES[m.group(1)] = meta.name[: -len(".cs.meta")]
    return _SCRIPT_NAMES.get(script_guid)


_SCRIPT_NAMES: dict[str, str] = {}


# --- edits ------------------------------------------------------------------------------------


def _nth(text: str, script: str, n: int) -> ye.Doc:
    docs = ye.script_docs(text, guid(script))
    if n >= len(docs):
        raise ye.EditError(f"{len(docs)} {script} components, no index {n}")
    return docs[n]


def field_of(script: str, n: int, name: str, value: str) -> Edit:
    return lambda p, t: ye.set_field(
        p, t, _nth(t, script, n), name, value, f"MonoBehaviour:{script.split('/')[-1]}"
    )


def collider_field(script: str, n: int, name: str, value: str) -> Edit:
    def edit(p: str, t: str):
        return ye.set_field(
            p,
            t,
            ye.doc_by_id(t, ye.ref(_nth(t, script, n), "m_Collider2D")),
            name,
            value,
        )

    return edit


def remove_collider(script: str, n: int) -> Edit:
    return lambda p, t: ye.remove_component(
        p, t, ye.doc_by_id(t, ye.ref(_nth(t, script, n), "m_Collider2D"))
    )


def duplicate_collider(script: str, n: int) -> Edit:
    return lambda p, t: ye.duplicate_component(
        p, t, ye.doc_by_id(t, ye.ref(_nth(t, script, n), "m_Collider2D"))
    )


def remove_component_by_id(file_id_of: Callable[[str], str]) -> Edit:
    return lambda p, t: ye.remove_component(p, t, ye.doc_by_id(t, file_id_of(t)))


def keep_copy_collider(script: str, n: int) -> Edit:
    """Alternative fix for a duplicated collider: remove the original, point the script at the copy."""

    def edit(p: str, t: str):
        doc = _nth(t, script, n)
        original = ye.ref(doc, "m_Collider2D")
        holder = ye.game_object_of(t, doc)
        ids = re.findall(r"  - component: \{fileID: (-?\d+)\}", holder.text)
        copy = ids[ids.index(original) + 1]
        t, loc = ye.remove_component(p, t, ye.doc_by_id(t, original))
        t, _ = ye.set_field(
            p, t, _nth(t, script, n), "m_Collider2D", f"{{fileID: {copy}}}"
        )
        return t, loc

    return edit


def set_active(script: str, n: int, active: bool) -> Edit:
    return lambda p, t: ye.set_active(p, t, _nth(t, script, n), active)


def readd_collider(script: str, n: int, trigger: bool | None = None) -> Edit:
    """Add the removed collider back under a new fileID (optionally as a trigger or not)."""

    def edit(p: str, t: str):
        pristine = (BASE / p).read_text(encoding="utf-8")
        original = ye.doc_by_id(
            pristine, ye.ref(_nth(pristine, script, n), "m_Collider2D")
        )
        holder = ye.game_object_of(t, _nth(t, script, n))
        new_id = str(int(original.file_id) + 104729)
        copy = original.text.replace(f"&{original.file_id}", f"&{new_id}", 1)
        if trigger is not None:
            copy = re.sub(
                r"(?m)^(  m_IsTrigger: )\d$",
                lambda m: m.group(1) + ("1" if trigger else "0"),
                copy,
                count=1,
            )
        anchor = "  m_Component:\n"
        go2 = holder.text.replace(
            anchor, anchor + f"  - component: {{fileID: {new_id}}}\n", 1
        )
        t = t.replace(holder.text, go2 + copy, 1)
        return t, ye.Location(file=p, kind="asset", file_id=new_id, type=original.type)

    return edit


def override(prop: str, value: str) -> Edit:
    return lambda p, t: ye.add_prefab_override(
        p, t, RED_CHARACTER, RUNNER_GUID, prop, value
    )


def drop_middle_block(index: int) -> Edit:
    return lambda p, t: ye.remove_list_item(p, t, "m_MiddleBlocks", index)


def readd_middle_block(index: int) -> Edit:
    """Alternative fix: put the dropped block back at the end of the list instead of its place."""

    def edit(p: str, t: str):
        pristine = (BASE / p).read_text(encoding="utf-8")
        lines = pristine.split("\n")
        start = lines.index("  m_MiddleBlocks:")
        item = lines[start + 1 + index]
        cur = t.split("\n")
        i = cur.index("  m_MiddleBlocks:") + 1
        while cur[i].startswith("  - "):
            i += 1
        cur.insert(i, item)
        return "\n".join(cur), ye.Location(file=p, kind="asset", field="m_MiddleBlocks")

    return edit


def text(old: str, new: str, symbol: str | None = None, kind: str = "code") -> Edit:
    """Exact text replacement; in an asset, the location names the YAML document and field."""

    def edit(p: str, t: str):
        out, loc = ye.replace_text(p, t, old, new, symbol=symbol, kind=kind)
        docs = [d for d in ye.documents(t) if old in d.text] if kind == "asset" else []
        if len(docs) != 1:
            return out, loc
        doc = docs[0]
        try:
            name = ye.object_name(t, doc)
        except ye.EditError:  # no GameObject: an AnimationClip, a PrefabInstance, ...
            name = None
        m = re.match(r"\s*(?:- )?(\w+):", old)
        type_name = doc.type
        g = re.search(r"m_Script: \{fileID: 11500000, guid: (\w+),", doc.text)
        if doc.type == "MonoBehaviour" and g and script_name(g.group(1)):
            type_name = f"MonoBehaviour:{script_name(g.group(1))}"
        return out, ye.Location(
            file=p,
            kind="asset",
            file_id=doc.file_id,
            type=type_name,
            object=name,
            field=m.group(1) if m else None,
        )

    return edit


def first_text(old: str, new: str) -> Edit:
    """Replace only the first occurrence (a partial fix)."""

    def edit(p: str, t: str):
        if old not in t:
            raise ye.EditError(f"no {old!r} in {p}")
        return t.replace(old, new, 1), ye.Location(file=p, kind="asset")

    return edit


def all_text(old: str, new: str) -> Edit:
    def edit(p: str, t: str):
        n = t.count(old)
        if n == 0:
            raise ye.EditError(f"no {old!r} in {p}")
        return t.replace(old, new), ye.Location(
            file=p,
            kind="asset",
            field=old.split(":")[0].strip(),
            extra={"occurrences": n},
        )

    return edit


# --- the task set -----------------------------------------------------------------------------


@dataclass
class Task:
    id: str
    split: str  # dev | test
    family: str  # A1..A5, C1..C4, CC (code-asset contract, code side), M
    difficulty: str  # easy | medium | hard (estimate before the pilot)
    report: str  # symptom-only bug report
    faults: list[FileEdit]
    targets: list[str]
    keypoints: list[str]
    alt: list[FileEdit] | None = None
    alt_note: str = ""
    near: dict[str, list[FileEdit]] = field(default_factory=dict)
    near_note: str = ""  # why a task has no near-miss fix
    # the deliberately paired task (same symptom, other location)
    pair: str | None = None
    also_acceptable: list[dict] = field(default_factory=list)


def hz(*blocks: str) -> list[str]:
    return [f'BlockHazards_KillOnContact("{b}")' for b in blocks]


def co(*blocks: str) -> list[str]:
    return [f'BlockCoins_CollectedOnce("{b}")' for b in blocks]


def ch(*blocks: str) -> list[str]:
    return [f'BlockChest_DropsCoins("{b}")' for b in blocks]


SAW_BLOCKS = [
    "Middle_4",
    "Middle_5",
    "Middle_6",
    "Middle_7",
    "Middle_8",
    "Middle_9",
    "Middle_10",
    "Middle_11",
    "Middle_12",
    "Middle_13",
]
WATER_BLOCKS = [
    "Start",
    "Middle_4",
    "Middle_5",
    "Middle_6",
    "Middle_8",
    "Middle_9",
    "Middle_10",
    "Middle_11",
    "Middle_12",
    "Middle_13",
    "Middle_14",
]
SPIKE_BLOCKS = [
    "Middle",
    "Middle_2",
    "Middle_4",
    "Middle_5",
    "Middle_6",
    "Middle_7",
    "Middle_8",
]
COIN_BLOCKS = ["Start", "Middle"] + [f"Middle_{i}" for i in range(1, 14)]
CHEST_BLOCKS = ["Middle_6", "Middle_9", "Middle_14"]
SETTLE = [
    "Run_StartsAtRunSpeedAndAccelerates",
    "Run_FacesMoveDirection",
    "Jump_ReachesDesignHeight",
    "Jump_OnlyFromGround",
    "Fall_BelowLevelKills",
    "Death_OpensEndScreenAfterDelay",
    "Restart_RestoresRun",
    "Score_FollowsFurthestDistance",
] + [
    f'Hazard_HarmlessWithoutContact("{s}")'
    for s in ("Saw@Middle_4", "Spike@Middle_4", "Water@Middle_9", "Mace@Middle_1")
]
TERRAIN_AHEAD = [f"Terrain_StaysAhead({s})" for s in (1, 2, 3)]

C = SCRIPTS
JUMP_IF = "public override void Jump ()\n\t\t{\n\t\t\tif ( !IsDead.Value )"
GROUNDED_IF = "if ( m_GroundCheck.IsGrounded )\n\t\t\t\t{\n\t\t\t\t\tVector2 velocity"
SAW_KILL = "if (character != null) {\n\t\t\t\tKill (character);"
RESET_EVENT = "            if (OnReset != null)\n            {\n                OnReset();\n            }\n"
SCORE_EVENT = (
    "                    m_Score = m_MainCharacter.transform.position.x;\n"
    "                    if (OnScoreChanged != null)\n                    {\n"
    "                        OnScoreChanged(m_Score, m_HighScore, m_LastScore);\n                    }\n"
)
SCORE_SET = "                    m_Score = m_MainCharacter.transform.position.x;\n"

JUMP_LOW = (
    "The runner's jump has become much lower. It barely leaves the ground and can no longer clear "
    "the gaps it used to."
)
TERRAIN_LATE = (
    "During a run, the level is generated only about 100 units ahead of the runner (watch the Scene "
    "view while playing). It used to be generated about 400 units ahead, and it should be again."
)
NO_RESTART = "After a game over, pressing restart does not start a new run: the runner is still dead."

TASKS: list[Task] = [
    # ---- dev set: A2, A3, C1, C2 -------------------------------------------------------------------
    Task(
        "rr-dev-a2-jump-prefab",
        "dev",
        "A2",
        "easy",
        JUMP_LOW,
        [
            (
                RUNNER_PREFAB,
                field_of("Characters/RedCharacter", 0, "m_JumpStrength", "8"),
            )
        ],
        ["Jump_ReachesDesignHeight"],
        ["jump_height"],
        alt=[(PLAY, override("m_JumpStrength", "12"))],
        alt_note="restore the jump on the scene instance instead",
        near={
            "too-high": [
                (
                    RUNNER_PREFAB,
                    field_of("Characters/RedCharacter", 0, "m_JumpStrength", "20"),
                )
            ]
        },
        pair="rr-dev-a3-jump-override",
        also_acceptable=[
            {
                "file": PLAY,
                "kind": "asset",
                "type": "PrefabInstance",
                "field": "m_JumpStrength",
            }
        ],
    ),
    Task(
        "rr-dev-a2-chest-narrow",
        "dev",
        "A2",
        "medium",
        "One of the chests in the levels always drops exactly 4 coins. Chests are meant to drop 4 or 5.",
        [
            (
                BLOCKS + "Middle_6.prefab",
                field_of("Collectables/Chest", 0, "m_MaximumCoins", "5"),
            )
        ],
        ch("Middle_6"),
        ["chest_coin_spread"],
        alt=None,
        alt_note="one field, one correct value: no distinct alternative",
        near={
            "min-lowered": [
                (
                    BLOCKS + "Middle_6.prefab",
                    field_of("Collectables/Chest", 0, "m_MinimumCoins", "3"),
                )
            ]
        },
        pair="rr-dev-c2-chest-range",
    ),
    Task(
        "rr-dev-a2-generate-range",
        "dev",
        "A2",
        "medium",
        TERRAIN_LATE,
        [(PLAY, text("m_GenerateRange: 400", "m_GenerateRange: 100", kind="asset"))],
        TERRAIN_AHEAD,
        ["terrain_ahead"],
        alt=[
            (PLAY, text("m_GenerateRange: 100", "m_GenerateRange: 500", kind="asset"))
        ],
        alt_note="a larger range also keeps terrain ahead",
        near={
            "halfway": [
                (
                    PLAY,
                    text("m_GenerateRange: 100", "m_GenerateRange: 150", kind="asset"),
                )
            ]
        },
        pair="rr-dev-c2-generate-range",
    ),
    Task(
        "rr-dev-a3-jump-override",
        "dev",
        "A3",
        "medium",
        JUMP_LOW,
        [(PLAY, override("m_JumpStrength", "7"))],
        ["Jump_ReachesDesignHeight"],
        ["jump_height"],
        alt=[
            (
                PLAY,
                text(
                    "propertyPath: m_JumpStrength\n      value: 7\n",
                    "propertyPath: m_JumpStrength\n      value: 12\n",
                    kind="asset",
                ),
            )
        ],
        alt_note="keep the override but give it the prefab's value",
        near={
            "prefab-only": [
                (
                    RUNNER_PREFAB,
                    field_of("Characters/RedCharacter", 0, "m_JumpStrength", "20"),
                )
            ]
        },
        pair="rr-dev-a2-jump-prefab",
    ),
    Task(
        "rr-dev-a3-run-override",
        "dev",
        "A3",
        "medium",
        "The runner starts every run far too fast, faster than its top speed of 9.",
        [(PLAY, override("m_RunSpeed", "10"))],
        ["Run_StartsAtRunSpeedAndAccelerates"],
        ["run_speed_cap"],
        alt=[
            (
                PLAY,
                text(
                    "propertyPath: m_RunSpeed\n      value: 10\n",
                    "propertyPath: m_RunSpeed\n      value: 4.5\n",
                    kind="asset",
                ),
            )
        ],
        alt_note="keep the override but give it the prefab's value",
        near={
            "prefab-only": [
                (
                    RUNNER_PREFAB,
                    field_of("Characters/RedCharacter", 0, "m_RunSpeed", "3"),
                )
            ]
        },
    ),
    Task(
        "rr-dev-a3-max-override",
        "dev",
        "A3",
        "medium",
        "The runner never speeds up during a run. It should accelerate from its starting speed towards its top "
        "speed of 9.",
        [(PLAY, override("m_MaxRunSpeed", "4.5"))],
        ["Run_StartsAtRunSpeedAndAccelerates"],
        ["run_accelerates"],
        alt=[
            (
                PLAY,
                text(
                    "propertyPath: m_MaxRunSpeed\n      value: 4.5\n",
                    "propertyPath: m_MaxRunSpeed\n      value: 9\n",
                    kind="asset",
                ),
            )
        ],
        alt_note="keep the override but give it the prefab's value",
        near={
            "prefab-only": [
                (
                    RUNNER_PREFAB,
                    field_of("Characters/RedCharacter", 0, "m_MaxRunSpeed", "12"),
                )
            ]
        },
    ),
    Task(
        "rr-dev-c1-spike-normal",
        "dev",
        "C1",
        "medium",
        "Landing on spikes no longer kills the runner.",
        [
            (
                C + "Enemies/Spike.cs",
                text(
                    "collision2D.contacts [i].normal.y < -0.7f",
                    "collision2D.contacts [i].normal.y > 0.7f",
                    "Spike.OnCollisionStay2D",
                ),
            )
        ],
        hz(*SPIKE_BLOCKS),
        ["hazard_kills"],
        alt=[
            (
                C + "Enemies/Spike.cs",
                text(
                    "collision2D.contacts [i].normal.y > 0.7f",
                    "-collision2D.contacts [i].normal.y > 0.7f",
                ),
            )
        ],
        alt_note="the same test written the other way round",
        near={
            "any-contact": [
                (
                    C + "Enemies/Spike.cs",
                    text(
                        "collision2D.contacts [i].normal.y > 0.7f",
                        "collision2D.contacts [i].normal.y > 1.5f",
                    ),
                )
            ]
        },
    ),
    Task(
        "rr-dev-c1-air-jump",
        "dev",
        "C1",
        "easy",
        "The runner can jump again in mid-air, so pressing Jump repeatedly lets it climb into the sky.",
        [
            (
                C + "Characters/RedCharacter.cs",
                text(
                    GROUNDED_IF,
                    GROUNDED_IF.replace(
                        "m_GroundCheck.IsGrounded", "m_GroundCheck != null"
                    ),
                    "RedCharacter.Jump",
                ),
            )
        ],
        ["Jump_OnlyFromGround"],
        ["no_air_jump"],
        alt=[
            (
                C + "Characters/RedCharacter.cs",
                text(
                    "if ( m_GroundCheck != null )",
                    "if ( m_GroundCheck != null && m_GroundCheck.IsGrounded )",
                ),
            )
        ],
        alt_note="keep the null check and add the grounded check",
        near={
            "inverted": [
                (
                    C + "Characters/RedCharacter.cs",
                    text(
                        "if ( m_GroundCheck != null )",
                        "if ( m_GroundCheck != null && !m_GroundCheck.IsGrounded )",
                    ),
                )
            ]
        },
    ),
    Task(
        "rr-dev-c1-no-jump",
        "dev",
        "C1",
        "easy",
        "Pressing Jump does nothing: the runner never leaves the ground.",
        [
            (
                C + "Characters/RedCharacter.cs",
                text(
                    JUMP_IF,
                    JUMP_IF.replace("!IsDead.Value", "IsDead.Value"),
                    "RedCharacter.Jump",
                ),
            )
        ],
        ["Jump_ReachesDesignHeight"],
        ["jump_takeoff"],
        alt=[
            (
                C + "Characters/RedCharacter.cs",
                text(
                    JUMP_IF.replace("!IsDead.Value", "IsDead.Value"),
                    JUMP_IF.replace("!IsDead.Value", "IsDead.Value == false"),
                ),
            )
        ],
        alt_note="the same condition written differently",
        near={
            "grounded-only-when-dead": [
                (
                    C + "Characters/RedCharacter.cs",
                    text(
                        JUMP_IF.replace("!IsDead.Value", "IsDead.Value"),
                        JUMP_IF.replace(
                            "!IsDead.Value", "IsDead.Value || m_GroundCheck == null"
                        ),
                    ),
                )
            ]
        },
    ),
    Task(
        "rr-dev-c2-chest-range",
        "dev",
        "C2",
        "medium",
        "The chests placed in the levels sometimes drop 6 coins. A chest is meant to drop 4 or 5.",
        [
            (
                C + "Collectables/Chest.cs",
                text(
                    "Random.Range (m_MinimumCoins, m_MaximumCoins)",
                    "Random.Range (m_MinimumCoins, m_MaximumCoins + 1)",
                    "Chest.OnChestOpened",
                ),
            )
        ],
        ch(*CHEST_BLOCKS),
        ["chest_coin_count"],
        alt=[
            (
                C + "Collectables/Chest.cs",
                text(
                    "Random.Range (m_MinimumCoins, m_MaximumCoins + 1)",
                    "Random.Range (m_MinimumCoins, m_MaximumCoins + 1 - 1)",
                ),
            )
        ],
        alt_note="an equivalent expression",
        near={
            "clamp-min": [
                (
                    C + "Collectables/Chest.cs",
                    text(
                        "Random.Range (m_MinimumCoins, m_MaximumCoins + 1)",
                        "Random.Range (m_MinimumCoins, m_MinimumCoins + 1)",
                    ),
                )
            ]
        },
        pair="rr-dev-a2-chest-narrow",
    ),
    Task(
        "rr-dev-c2-fall-threshold",
        "dev",
        "C2",
        "easy",
        "Falling off the level no longer ends the run: the runner keeps falling below the level instead of dying.",
        [
            (
                C + "Characters/RedCharacter.cs",
                text(
                    "if ( transform.position.y < 0f )",
                    "if ( transform.position.y < -100f )",
                    "RedCharacter.Update",
                ),
            )
        ],
        ["Fall_BelowLevelKills"],
        ["fall_death"],
        alt=[
            (
                C + "Characters/RedCharacter.cs",
                text(
                    "if ( transform.position.y < -100f )",
                    "if ( transform.position.y < -0.5f )",
                ),
            )
        ],
        alt_note="a slightly lower threshold still kills a falling runner",
        near={
            "still-low": [
                (
                    C + "Characters/RedCharacter.cs",
                    text(
                        "if ( transform.position.y < -100f )",
                        "if ( transform.position.y < -40f )",
                    ),
                )
            ]
        },
    ),
    Task(
        "rr-dev-c2-generate-range",
        "dev",
        "C2",
        "medium",
        TERRAIN_LATE,
        [
            (
                C + "TerrainGeneration/TerrainGenerator.cs",
                text(
                    "newX < m_Character.transform.position.x + m_GenerateRange )",
                    "newX < m_Character.transform.position.x + m_GenerateRange * 0.25f )",
                    "TerrainGenerator.Generate",
                ),
            )
        ],
        TERRAIN_AHEAD,
        ["terrain_ahead"],
        alt=[
            (
                C + "TerrainGeneration/TerrainGenerator.cs",
                text("m_GenerateRange * 0.25f )", "m_GenerateRange * 1f )"),
            )
        ],
        alt_note="an equivalent expression",
        near={
            "half": [
                (
                    C + "TerrainGeneration/TerrainGenerator.cs",
                    text("m_GenerateRange * 0.25f )", "m_GenerateRange * 0.4f )"),
                )
            ]
        },
        pair="rr-dev-a2-generate-range",
    ),
    # ---- test set, assets: A1, A4, A5, M -------------------------------------------------------------
    Task(
        "rr-test-a1-groundcheck-ref",
        "test",
        "A1",
        "easy",
        "Pressing Play fills the console with NullReferenceExceptions, and the runner cannot play.",
        [
            (
                RUNNER_PREFAB,
                text(
                    "m_GroundCheck: {fileID: 114717820864580112}",
                    "m_GroundCheck: {fileID: 0}",
                    kind="asset",
                ),
            )
        ],
        ["*"],
        ["exception"],
        alt=None,
        alt_note="one reference, one correct target: no distinct alternative",
        near={
            "null-guards": [
                (
                    C + "Characters/RedCharacter.cs",
                    text(
                        "\t\t\tm_GroundCheck.OnGrounded += GroundCheck_OnGrounded;\n",
                        "\t\t\tif ( m_GroundCheck != null ) m_GroundCheck.OnGrounded += GroundCheck_OnGrounded;\n",
                    ),
                )
            ]
        },
    ),
    Task(
        "rr-test-a1-saw-collider",
        "test",
        "A1",
        "medium",
        "The runner can run straight through one of the saws without being harmed.",
        [(BLOCKS + "Middle_5.prefab", remove_collider("Enemies/Saw", 0))],
        hz("Middle_5"),
        ["hazard_collider"],
        alt=[(BLOCKS + "Middle_5.prefab", readd_collider("Enemies/Saw", 0))],
        alt_note="a new collider component, with another fileID",
        near={
            "trigger-collider": [
                (
                    BLOCKS + "Middle_5.prefab",
                    readd_collider("Enemies/Saw", 0, trigger=True),
                )
            ]
        },
    ),
    Task(
        "rr-test-a1-coin-extra-collider",
        "test",
        "A1",
        "hard",
        "Some coins count twice when the runner collects them.",
        [(BLOCKS + "Middle_8.prefab", duplicate_collider("Collectables/Coin", 0))],
        co("Middle_8"),
        ["coin_once"],
        alt=[(BLOCKS + "Middle_8.prefab", keep_copy_collider("Collectables/Coin", 0))],
        alt_note="remove the original collider and keep the copy",
        near={
            "wrong-coin": [
                (BLOCKS + "Middle_8.prefab", remove_collider("Collectables/Coin", 1))
            ]
        },
    ),
    Task(
        "rr-test-a1-spike-collider",
        "test",
        "A1",
        "easy",
        "The runner can stand on one of the spike strips without dying.",
        [(BLOCKS + "Middle.prefab", remove_collider("Enemies/Spike", 0))],
        hz("Middle"),
        ["hazard_collider"],
        alt=[(BLOCKS + "Middle.prefab", readd_collider("Enemies/Spike", 0))],
        alt_note="a new collider component, with another fileID",
        near={
            "trigger-collider": [
                (
                    BLOCKS + "Middle.prefab",
                    readd_collider("Enemies/Spike", 0, trigger=True),
                )
            ]
        },
    ),
    Task(
        "rr-test-a1-chest-coin-ref",
        "test",
        "A1",
        "medium",
        "Touching one of the chests in the levels logs an error and no coins come out.",
        [
            (
                BLOCKS + "Middle_14.prefab",
                field_of("Collectables/Chest", 0, "m_CoinRigidbody2D", "{fileID: 0}"),
            )
        ],
        ch("Middle_14"),
        ["exception"],
        alt=None,
        alt_note="one reference, one correct target: no distinct alternative",
        near={
            "guard": [
                (
                    C + "Collectables/Chest.cs",
                    text(
                        "\t\t\tint coinsCount = Random.Range (m_MinimumCoins, m_MaximumCoins);\n",
                        "\t\t\tif (m_CoinRigidbody2D == null) return;\n\t\t\tint coinsCount = Random.Range (m_MinimumCoins, m_MaximumCoins);\n",
                    ),
                )
            ]
        },
    ),
    Task(
        "rr-test-a4-start-coin-flag",
        "test",
        "A4",
        "easy",
        "One of the first coins of every run cannot be collected: the runner passes through it and the coin counter "
        "does not change.",
        [
            (
                BLOCKS + "Start.prefab",
                field_of("Collectables/Coin", 0, "m_UseOnTriggerEnter2D", "0"),
            )
        ],
        co("Start"),
        ["coin_collect"],
        alt=[
            (
                BLOCKS + "Start.prefab",
                collider_field("Collectables/Coin", 0, "m_IsTrigger", "0"),
            )
        ],
        alt_note="make the collider solid so the collision path collects it",
        near={
            "disable-collider": [
                (
                    BLOCKS + "Start.prefab",
                    collider_field("Collectables/Coin", 0, "m_Enabled", "0"),
                )
            ]
        },
    ),
    Task(
        "rr-test-a4-water-trigger",
        "test",
        "A4",
        "medium",
        "One stretch of water no longer kills the runner; the runner can even stand on it.",
        [
            (
                BLOCKS + "Middle_9.prefab",
                collider_field("Enemies/Water", 0, "m_IsTrigger", "0"),
            )
        ],
        hz("Middle_9"),
        ["hazard_kills"],
        alt=None,
        alt_note="Water reacts only to triggers: no distinct alternative",
        near={
            "bigger": [
                (
                    BLOCKS + "Middle_9.prefab",
                    collider_field("Enemies/Water", 0, "m_Size", "{x: 4, y: 4}"),
                )
            ]
        },
    ),
    Task(
        "rr-test-a4-generation-list",
        "test",
        "A4",
        "medium",
        "One kind of terrain section never appears in the game any more.",
        [(SETTINGS, drop_middle_block(6))],
        ["Terrain_UsesEveryMiddleBlock"],
        ["terrain_variety"],
        alt=[(SETTINGS, readd_middle_block(6))],
        alt_note="add the block back at the end of the list",
        near={"duplicate-other": [(SETTINGS, readd_middle_block(5))]},
    ),
    Task(
        "rr-test-a4-saw-disabled",
        "test",
        "A4",
        "hard",
        "One saw no longer harms the runner: the runner passes straight through it.",
        [
            (
                BLOCKS + "Middle_8.prefab",
                collider_field("Enemies/Saw", 0, "m_Enabled", "0"),
            )
        ],
        hz("Middle_8"),
        ["hazard_kills"],
        alt=None,
        alt_note="enable the collider: no distinct alternative",
        near={
            "trigger": [
                (
                    BLOCKS + "Middle_8.prefab",
                    collider_field("Enemies/Saw", 0, "m_Enabled", "1"),
                ),
                (
                    BLOCKS + "Middle_8.prefab",
                    collider_field("Enemies/Saw", 0, "m_IsTrigger", "1"),
                ),
            ]
        },
    ),
    Task(
        "rr-test-a4-coin-disabled",
        "test",
        "A4",
        "hard",
        "One coin in the levels cannot be collected.",
        [
            (
                BLOCKS + "Middle_11.prefab",
                collider_field("Collectables/Coin", 4, "m_Enabled", "0"),
            )
        ],
        co("Middle_11"),
        ["coin_collect"],
        alt=None,
        alt_note="enable the collider: no distinct alternative",
        near={
            "flag": [
                (
                    BLOCKS + "Middle_11.prefab",
                    field_of("Collectables/Coin", 4, "m_UseOnTriggerEnter2D", "0"),
                )
            ]
        },
    ),
    Task(
        "rr-test-a4-saw-inactive",
        "test",
        "A4",
        "hard",
        "One of the saws is missing from its terrain section.",
        [(BLOCKS + "Middle_12.prefab", set_active("Enemies/Saw", 2, False))],
        hz("Middle_12"),
        ["hazard_kills"],
        alt=None,
        alt_note="reactivate the GameObject: no distinct alternative",
        near={
            "trigger": [
                (BLOCKS + "Middle_12.prefab", set_active("Enemies/Saw", 2, True)),
                (
                    BLOCKS + "Middle_12.prefab",
                    collider_field("Enemies/Saw", 2, "m_IsTrigger", "1"),
                ),
            ]
        },
    ),
    Task(
        "rr-test-a4-chest-trigger",
        "test",
        "A4",
        "medium",
        "One chest no longer opens when the runner touches it.",
        [
            (
                BLOCKS + "Middle_6.prefab",
                collider_field("Collectables/Chest", 0, "m_IsTrigger", "0"),
            )
        ],
        ch("Middle_6") + ["ChestCoins_CanBeCollected"],
        ["chest_opens"],
        alt=[
            (
                BLOCKS + "Middle_6.prefab",
                field_of("Collectables/Chest", 0, "m_UseOnTriggerEnter2D", "0"),
            )
        ],
        alt_note="keep the solid collider and switch the chest to the collision path",
        near={
            "disable": [
                (
                    BLOCKS + "Middle_6.prefab",
                    collider_field("Collectables/Chest", 0, "m_Enabled", "0"),
                )
            ]
        },
    ),
    Task(
        "rr-test-a5-ground-tag",
        "test",
        "A5",
        "easy",
        "At the start of every run the runner cannot jump; the game acts as if the runner were in the air.",
        [
            (
                BLOCKS + "Start.prefab",
                all_text("m_TagString: Ground", "m_TagString: Untagged"),
            )
        ],
        SETTLE,
        ["setup"],
        alt=None,
        alt_note="retag the ground: no distinct alternative inside Assets",
        near={
            "one-ground": [
                (
                    BLOCKS + "Start.prefab",
                    first_text("m_TagString: Untagged", "m_TagString: Ground"),
                )
            ]
        },
    ),
    Task(
        "rr-test-a5-chest-event",
        "test",
        "A5",
        "medium",
        "Chests open their lid but never release any coins, and the console shows an error each time.",
        [
            (
                "Assets/Animations/Chest Big/Open.anim",
                text(
                    "functionName: OnChestOpened",
                    "functionName: OnChestOpen",
                    kind="asset",
                ),
            )
        ],
        ch(*CHEST_BLOCKS) + ["ChestCoins_CanBeCollected"],
        ["chest_opens", "error"],
        alt=[
            (
                C + "Collectables/Chest.cs",
                text(
                    "public virtual void OnChestOpened ()",
                    "public virtual void OnChestOpen ()",
                ),
            )
        ],
        alt_note="rename the receiving method in code instead of the event in the clip",
        near={
            "empty-receiver": [
                (
                    C + "Collectables/Chest.cs",
                    text(
                        "\t\tpublic virtual void OnChestOpened ()",
                        "\t\tpublic virtual void OnChestOpen ()\n\t\t{\n\t\t}\n\n\t\tpublic virtual void OnChestOpened ()",
                    ),
                )
            ]
        },
    ),
    Task(
        "rr-test-m-saw-coin",
        "test",
        "M",
        "hard",
        "In one section of the level, a saw does not harm the runner and a coin there cannot be collected.",
        [
            (
                BLOCKS + "Middle_8.prefab",
                collider_field("Enemies/Saw", 0, "m_Enabled", "0"),
            ),
            (
                BLOCKS + "Middle_8.prefab",
                field_of("Collectables/Coin", 0, "m_UseOnTriggerEnter2D", "0"),
            ),
        ],
        hz("Middle_8") + co("Middle_8"),
        ["hazard_kills", "coin_collect"],
        alt=[
            (
                BLOCKS + "Middle_8.prefab",
                collider_field("Enemies/Saw", 0, "m_Enabled", "1"),
            ),
            (
                BLOCKS + "Middle_8.prefab",
                collider_field("Collectables/Coin", 0, "m_IsTrigger", "0"),
            ),
        ],
        alt_note="enable the saw; fix the coin through its collider instead of its flag",
        near={
            "saw-only": [
                (
                    BLOCKS + "Middle_8.prefab",
                    collider_field("Enemies/Saw", 0, "m_Enabled", "1"),
                )
            ]
        },
    ),
    Task(
        "rr-test-m-start-water-coin",
        "test",
        "M",
        "easy",
        "Right at the start of a run, the water does not kill the runner and one of the first coins cannot be "
        "collected.",
        [
            (BLOCKS + "Start.prefab", remove_collider("Enemies/Water", 0)),
            (
                BLOCKS + "Start.prefab",
                field_of("Collectables/Coin", 1, "m_UseOnTriggerEnter2D", "0"),
            ),
        ],
        hz("Start") + co("Start"),
        ["hazard_collider", "coin_collect"],
        alt=[
            (BLOCKS + "Start.prefab", readd_collider("Enemies/Water", 0)),
            (
                BLOCKS + "Start.prefab",
                field_of("Collectables/Coin", 1, "m_UseOnTriggerEnter2D", "1"),
            ),
        ],
        alt_note="a new water collider with another fileID",
        near={
            "coin-only": [
                (
                    BLOCKS + "Start.prefab",
                    field_of("Collectables/Coin", 1, "m_UseOnTriggerEnter2D", "1"),
                )
            ]
        },
    ),
    Task(
        "rr-test-m-chest-water",
        "test",
        "M",
        "hard",
        "In one section, touching the chest logs an error instead of dropping coins, and the water there does not "
        "kill the runner.",
        [
            (
                BLOCKS + "Middle_14.prefab",
                field_of("Collectables/Chest", 0, "m_CoinRigidbody2D", "{fileID: 0}"),
            ),
            (
                BLOCKS + "Middle_14.prefab",
                collider_field("Enemies/Water", 0, "m_IsTrigger", "0"),
            ),
        ],
        ch("Middle_14") + hz("Middle_14"),
        ["exception", "hazard_kills"],
        alt=None,
        alt_note="each fault has one correct value: no distinct alternative",
        near={
            "water-only": [
                (
                    BLOCKS + "Middle_14.prefab",
                    collider_field("Enemies/Water", 0, "m_IsTrigger", "1"),
                )
            ]
        },
    ),
    Task(
        "rr-test-m-list-saw",
        "test",
        "M",
        "medium",
        "One kind of terrain section never appears any more, and in another section a saw is missing.",
        [
            (SETTINGS, drop_middle_block(2)),
            (BLOCKS + "Middle_13.prefab", set_active("Enemies/Saw", 0, False)),
        ],
        ["Terrain_UsesEveryMiddleBlock"] + hz("Middle_13"),
        ["terrain_variety", "hazard_kills"],
        alt=[
            (SETTINGS, readd_middle_block(2)),
            (BLOCKS + "Middle_13.prefab", set_active("Enemies/Saw", 0, True)),
        ],
        alt_note="add the block back at the end of the list",
        near={"list-only": [(SETTINGS, readd_middle_block(2))]},
    ),
    # ---- test set, code: C3, C4, code-asset contract ------------------------------------------------
    Task(
        "rr-test-c3-saw-kill",
        "test",
        "C3",
        "easy",
        "Saws no longer kill the runner.",
        [
            (
                C + "Enemies/Saw.cs",
                text(
                    SAW_KILL,
                    "if (character != null) {\n\t\t\t\t",
                    "Saw.OnCollisionEnter2D",
                ),
            )
        ],
        hz(*SAW_BLOCKS),
        ["hazard_kills"],
        alt=[
            (
                C + "Enemies/Saw.cs",
                text(
                    "if (character != null) {\n\t\t\t\t\n",
                    "if (character != null) {\n\t\t\t\tcharacter.Die (true);\n",
                ),
            )
        ],
        alt_note="call Die directly",
        near={
            "only-dead": [
                (
                    C + "Enemies/Saw.cs",
                    text(
                        "if (character != null) {\n\t\t\t\t\n",
                        "if (character != null) {\n\t\t\t\tif (character.IsDead.Value) Kill (character);\n",
                    ),
                )
            ]
        },
    ),
    Task(
        "rr-test-c3-reset-event",
        "test",
        "C3",
        "medium",
        NO_RESTART,
        [(C + "GameManager.cs", text(RESET_EVENT, "", "GameManager.Reset"))],
        ["Restart_RestoresRun"],
        ["restart_alive"],
        alt=[
            (
                C + "GameManager.cs",
                text(
                    "            m_Score = 0f;\n        }\n",
                    "            m_Score = 0f;\n            OnReset?.Invoke();\n        }\n",
                ),
            )
        ],
        alt_note="raise the event with ?.Invoke",
        near={
            "respawn": [
                (
                    C + "GameManager.cs",
                    text(
                        "            m_Score = 0f;\n        }\n",
                        "            m_Score = 0f;\n            RespawnMainCharacter();\n        }\n",
                    ),
                )
            ]
        },
    ),
    Task(
        "rr-test-c3-mace-cleanup",
        "test",
        "C3",
        "hard",
        "Restarting after a long run logs MissingReferenceException errors in the console.",
        [
            (
                C + "Enemies/Mace.cs",
                text("GameManager.OnReset -= Reset;", "", "Mace.OnDestroy"),
            )
        ],
        ["Restart_AfterLongRunIsClean"],
        ["exception"],
        alt=[
            (
                C + "Enemies/Mace.cs",
                text(
                    "\t\tvoid Reset ()\n\t\t{\n",
                    "\t\tvoid Reset ()\n\t\t{\n\t\t\tif (this == null) { GameManager.OnReset -= Reset; return; }\n",
                ),
            )
        ],
        alt_note="unsubscribe a destroyed mace from inside its handler",
        near_note=(
            "none: guarding the animator call also removes the errors, which is all the report asks for "
            "(it was tried as a near-miss and passed, 2026-12-05)"
        ),
    ),
    Task(
        "rr-test-c3-coin-collider",
        "test",
        "C3",
        "hard",
        "Coins can be collected more than once: touching a coin that was already collected counts it again.",
        [
            (
                C + "Collectables/Coin.cs",
                text("\t\t\tm_Collider2D.enabled = false;\n", "", "Coin.Collect"),
            )
        ],
        co(*COIN_BLOCKS) + ["ChestCoins_CanBeCollected"],
        ["coin_once", "chest_coin_collect"],
        alt=[
            (
                C + "Collectables/Coin.cs",
                text(
                    "\t\t\tm_SpriteRenderer.enabled = false;\n",
                    "\t\t\tm_SpriteRenderer.enabled = false;\n\t\t\tGetComponent<Collider2D> ().enabled = false;\n",
                ),
            )
        ],
        alt_note="disable the collider through GetComponent",
        near={
            "hide-only": [
                (
                    C + "Collectables/Coin.cs",
                    text(
                        "\t\t\tm_SpriteRenderer.enabled = false;\n",
                        "\t\t\tm_SpriteRenderer.enabled = false;\n\t\t\tm_Animator.enabled = false;\n",
                    ),
                )
            ]
        },
    ),
    Task(
        "rr-test-c3-water-die",
        "test",
        "C3",
        "medium",
        "Water no longer kills the runner.",
        [(C + "Enemies/Water.cs", text("\t\t\ttarget.Die ();\n", "", "Water.Kill"))],
        hz(*WATER_BLOCKS),
        ["hazard_kills"],
        alt=[
            (
                C + "Enemies/Water.cs",
                text(
                    "\t\t\tVector3 spawnPosition = target.transform.position;\n",
                    "\t\t\ttarget.Die (false);\n\t\t\tVector3 spawnPosition = target.transform.position;\n",
                ),
            )
        ],
        alt_note="Die(false) is the same call",
        near={
            "splash-only": [
                (
                    C + "Enemies/Water.cs",
                    text(
                        "\t\t\tVector3 spawnPosition = target.transform.position;\n",
                        "\t\t\ttarget.Rigidbody2D.velocity = Vector2.zero;\n\t\t\tVector3 spawnPosition = target.transform.position;\n",
                    ),
                )
            ]
        },
    ),
    Task(
        "rr-test-c3-reset-dead",
        "test",
        "C3",
        "hard",
        NO_RESTART,
        [
            (
                C + "Characters/RedCharacter.cs",
                text("            IsDead.Value = false;\n", "", "RedCharacter.Reset"),
            )
        ],
        ["Restart_RestoresRun"],
        ["restart_alive"],
        alt=[
            (
                C + "Characters/RedCharacter.cs",
                text(
                    "\t\t\ttransform.position = m_InitialPosition;\n\t\t\tReset ();\n",
                    "\t\t\ttransform.position = m_InitialPosition;\n\t\t\tIsDead.Value = false;\n\t\t\tReset ();\n",
                ),
            )
        ],
        alt_note="clear IsDead in the OnReset handler instead",
        near={
            "eyes-only": [
                (
                    C + "Characters/RedCharacter.cs",
                    text(
                        "\t\t\tm_ClosingEye = false;\n\t\t\tm_Guard = false;\n\t\t\tm_Block = false;\n\t\t\tm_CurrentFootstepSoundIndex = 0;\n\t\t\ttransform.localScale",
                        "\t\t\tm_ClosingEye = false;\n\t\t\tm_Guard = false;\n\t\t\tm_Block = false;\n\t\t\tm_CurrentFootstepSoundIndex = 0;\n\t\t\tm_Skeleton.SetActive ( false, Vector2.zero );\n\t\t\ttransform.localScale",
                    ),
                )
            ]
        },
    ),
    Task(
        "rr-test-c3-terrain-reset",
        "test",
        "C3",
        "hard",
        "After a restart the level does not begin again from its first section.",
        [
            (
                C + "TerrainGeneration/TerrainGenerator.cs",
                text("\t\t\tm_CurrentX = 0f;\n", "", "TerrainGenerator.Reset"),
            )
        ],
        ["Restart_RestoresRun"],
        ["restart_terrain"],
        alt=[
            (
                C + "TerrainGeneration/TerrainGenerator.cs",
                text(
                    "\t\t\tm_GeneratedEndBlocksCount = 0;\n\t\t\tm_Reset = false;\n",
                    "\t\t\tm_GeneratedEndBlocksCount = 0;\n\t\t\tm_CurrentX = 0;\n\t\t\tm_Reset = false;\n",
                ),
            )
        ],
        alt_note="set m_CurrentX later in Reset",
        near={
            "previous-x": [
                (
                    C + "TerrainGeneration/TerrainGenerator.cs",
                    text(
                        "\t\t\tm_LastBlock = null;\n",
                        "\t\t\tm_PreviousX = 0f;\n\t\t\tm_LastBlock = null;\n",
                    ),
                )
            ]
        },
    ),
    Task(
        "rr-test-c3-score-event",
        "test",
        "C3",
        "easy",
        "The score never changes during a run.",
        [(C + "GameManager.cs", text(SCORE_EVENT, SCORE_SET, "GameManager.Update"))],
        ["Score_FollowsFurthestDistance"],
        ["score_distance"],
        alt=[
            (
                C + "GameManager.cs",
                text(
                    SCORE_SET,
                    SCORE_SET
                    + "                    OnScoreChanged?.Invoke(m_Score, m_HighScore, m_LastScore);\n",
                ),
            )
        ],
        alt_note="raise the event with ?.Invoke",
        near={
            "on-death-only": [
                (
                    C + "GameManager.cs",
                    text(
                        "        void UpdateDeathEvent(bool isDead)\n        {\n",
                        "        void UpdateDeathEvent(bool isDead)\n        {\n            OnScoreChanged?.Invoke(m_Score, m_HighScore, m_LastScore);\n",
                    ),
                )
            ]
        },
    ),
    Task(
        "rr-test-c4-end-delay",
        "test",
        "C4",
        "easy",
        "After the runner dies, the end screen appears after only half a second. It should appear after a "
        "1.5 second pause.",
        [
            (
                C + "GameManager.cs",
                text(
                    "yield return new WaitForSecondsRealtime(1.5f);",
                    "yield return new WaitForSecondsRealtime(0.5f);",
                    "GameManager.DeathCrt",
                ),
            ),
            (
                C + "GameManager.cs",
                text(
                    "yield return new WaitForSeconds(1.5f);",
                    "yield return new WaitForSeconds(0.5f);",
                    "GameManager.DeathCrt",
                ),
            ),
        ],
        ["Death_OpensEndScreenAfterDelay"],
        ["end_screen_delay"],
        alt=[
            (
                C + "GameManager.cs",
                text(
                    "yield return new WaitForSeconds(0.5f);",
                    "yield return new WaitForSeconds(0.5f + 1f);",
                ),
            ),
            (
                C + "GameManager.cs",
                text(
                    "yield return new WaitForSecondsRealtime(0.5f);",
                    "yield return new WaitForSecondsRealtime(0.5f + 1f);",
                ),
            ),
        ],
        alt_note="an equivalent expression",
        near={
            "realtime": [
                (
                    C + "GameManager.cs",
                    text(
                        "yield return new WaitForSeconds(0.5f);",
                        "yield return new WaitForSeconds(1f);",
                    ),
                )
            ]
        },
    ),
    Task(
        "rr-test-c4-chest-ignore",
        "test",
        "C4",
        "medium",
        "Coins dropped by a chest cannot be picked up for several seconds after they come out. They "
        "should be collectable almost at once (0.3 s after they come out).",
        [
            (
                C + "Collectables/Chest.cs",
                text(
                    "yield return new WaitForSeconds (0.3f);",
                    "yield return new WaitForSeconds (3f);",
                    "Chest.IgnoreAndEnableCollision",
                ),
            )
        ],
        ["ChestCoins_CanBeCollected"],
        ["chest_coin_collect"],
        alt=[
            (
                C + "Collectables/Chest.cs",
                text(
                    "yield return new WaitForSeconds (3f);",
                    "yield return new WaitForSeconds (0.25f);",
                ),
            )
        ],
        alt_note="a slightly shorter wait",
        near={
            "still-long": [
                (
                    C + "Collectables/Chest.cs",
                    text(
                        "yield return new WaitForSeconds (3f);",
                        "yield return new WaitForSeconds (1.5f);",
                    ),
                )
            ]
        },
    ),
    Task(
        "rr-test-cc-chest-param",
        "test",
        "CC",
        "medium",
        "Chests no longer open when the runner touches them.",
        [
            (
                C + "Collectables/Chest.cs",
                text(
                    'm_Animator.SetBool ("Open", true);',
                    'm_Animator.SetBool ("IsOpen", true);',
                    "Chest.Collect",
                ),
            )
        ],
        ch(*CHEST_BLOCKS) + ["ChestCoins_CanBeCollected"],
        ["chest_opens"],
        alt=[
            (
                "Assets/Animations/Chest Big/Chest Big.controller",
                all_text(
                    "m_Name: Open\n    m_Type: 4", "m_Name: IsOpen\n    m_Type: 4"
                ),
            ),
            (
                "Assets/Animations/Chest Big/Chest Big.controller",
                all_text("m_ConditionEvent: Open\n", "m_ConditionEvent: IsOpen\n"),
            ),
        ],
        alt_note="rename the Animator parameter in the controller instead of the code",
        near={
            "bool-false": [
                (
                    C + "Collectables/Chest.cs",
                    text(
                        'm_Animator.SetBool ("IsOpen", true);',
                        'm_Animator.SetBool ("Open", false);',
                    ),
                )
            ]
        },
    ),
    Task(
        "rr-test-cc-ground-layer",
        "test",
        "CC",
        "easy",
        "The runner can never jump: the game always treats it as being in the air.",
        [
            (
                C + "Utilities/GroundCheck.cs",
                text(
                    'public const string GROUND_LAYER_NAME = "Ground";',
                    'public const string GROUND_LAYER_NAME = "Grounds";',
                    "GroundCheck",
                ),
            )
        ],
        SETTLE,
        ["setup"],
        alt=[
            (
                C + "Utilities/GroundCheck.cs",
                text(
                    'public const string GROUND_LAYER_NAME = "Grounds";',
                    'public const string GROUND_LAYER_NAME = "Gro" + "und";',
                ),
            )
        ],
        alt_note="an equivalent expression",
        near={
            "tag-instead": [
                (
                    C + "Utilities/GroundCheck.cs",
                    text(
                        'public const string GROUND_TAG = "Ground";',
                        'public const string GROUND_TAG = "Grounds";',
                    ),
                )
            ]
        },
    ),
]


# --- building the task folders ----------------------------------------------------------------

INSTRUCTION_UNITY = """Bug report: {report}

The game is a Unity 2022.3 project (RedRunner, a 2D endless runner) in /app. A Unity Editor has
the project open, with the scene Assets/Scenes/Play.unity loaded. To compile the game code and
run the visible tests, call the run_tests tool; the visible tests are PlayMode tests. The other
Unity tools read the Editor console, inspect and edit prefabs and scene objects through the
Editor, and look up C# types. Prefabs, scenes and other assets are Unity YAML files under Assets/.

Fix the project so the game behaves as described. Do not modify anything under Assets/Tests.
"""

INSTRUCTION = """Bug report: {report}

The game is a Unity 2022.3 project (RedRunner, a 2D endless runner) in /app. The Unity Editor is
not available here, so the game cannot be compiled or played, and the visible tests (PlayMode
tests under Assets/Tests) cannot be run. Prefabs, scenes and other assets are Unity YAML files
under Assets/.

Fix the project so the game behaves as described. Do not modify anything under Assets/Tests.
"""

TASK_TOML = """version = "1.0"

[agent]
timeout_sec = 1800

[verifier]
timeout_sec = 900
kind = "unity"

[environment]
docker_image = "leaf-unity-headless:3"
workdir = "/app"
cpus = 2
memory = "4G"
"""


def write(path: Path, data: str | bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        if "\r" in data and not data.count("\r\n") == data.count("\r"):
            raise ValueError(f"stray CR in {path}")
        data = data.encode("utf-8")
    path.write_bytes(data)


def read_base(rel: str) -> str:
    # newline="" keeps the file's own line endings (CRLF in some game scripts)
    with open(BASE / rel, encoding="utf-8", newline="") as f:
        return f.read()


def apply_edits(files: dict[str, str], edits: list[FileEdit]) -> list[ye.Location]:
    locations = []
    for rel, edit in edits:
        if rel not in files:
            files[rel] = read_base(rel)
        crlf = "\r\n" in files[rel]
        work = files[rel].replace("\r\n", "\n")
        work, loc = edit(rel, work)
        files[rel] = work.replace("\n", "\r\n") if crlf else work
        if loc not in locations:  # two edits of one function are one location
            locations.append(loc)
    return locations


def unified(rel: str, a: str, b: str) -> str:
    return "".join(
        difflib.unified_diff(
            a.splitlines(True), b.splitlines(True), f"a/{rel}", f"b/{rel}"
        )
    )


def build_task(task: Task, out: Path) -> dict:
    dest = out / task.id
    if dest.exists():
        shutil.rmtree(dest)
    faulty: dict[str, str] = {}
    locations = apply_edits(faulty, task.faults)
    for rel, body in faulty.items():
        write(dest / "workspace" / rel, body)
        solution = dest / "solution" / "files" / rel
        solution.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(BASE / rel, solution)
    variants = {}
    if task.alt:
        variants["alt"] = task.alt
    for name, edits in task.near.items():
        variants[f"near-{name}"] = edits
    for name, edits in variants.items():
        files = dict(faulty)
        apply_edits(files, edits)
        for rel, body in files.items():
            if rel not in faulty or body != faulty[rel]:
                write(dest / "tests" / "variants" / name / "files" / rel, body)
    write(
        dest / "workspace.json",
        json.dumps({"base": "games/redrunner", "project": "redrunner"}, indent=1)
        + "\n",
    )
    write(dest / "task.toml", TASK_TOML)
    write(
        dest / "environment" / "Dockerfile",
        "FROM leaf-unity-headless:3\nWORKDIR /app\n",
    )
    write(dest / "instruction.md", INSTRUCTION.format(report=task.report))
    write(dest / "instruction-unity.md", INSTRUCTION_UNITY.format(report=task.report))
    write(
        dest / "solution" / "solve.sh",
        "#!/bin/bash\n# Reference fix: restore the files the fault changed.\nset -e\ncp -r /solution/files/. /app/\n",
    )
    write(
        dest / "tests" / "test.sh",
        "#!/bin/bash\n# Graded by the Unity evaluator on the host ([verifier] kind = \"unity\").\necho 'not used'\nexit 1\n",
    )
    shutil.copytree(HIDDEN, dest / "tests" / "hidden" / "Assets")
    write(
        dest / "tests" / "fault.patch",
        "".join(unified(r, read_base(r), b) for r, b in faulty.items()),
    )
    write(
        dest / "tests" / "gold.patch",
        "".join(unified(r, b, read_base(r)) for r, b in faulty.items()),
    )
    expected = {
        "task": task.id,
        "split": task.split,
        "family": task.family,
        "kind": (
            "code"
            if all(loc.kind == "code" for loc in locations)
            else ("asset" if all(loc.kind == "asset" for loc in locations) else "mixed")
        ),
        "difficulty": task.difficulty,
        "target_tests": task.targets,
        "target_keypoints": task.keypoints,
        "fault_locations": [loc.to_dict() for loc in locations],
        "also_acceptable_locations": task.also_acceptable,
        "alternative_fix": "alt" if task.alt else None,
        "alternative_note": task.alt_note,
        "near_misses": sorted(task.near),
        "near_miss_note": task.near_note,
        "pair": task.pair,
        "report": task.report,
    }
    write(dest / "tests" / "expected.json", json.dumps(expected, indent=1) + "\n")
    return expected


def build(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    ids = [t.id for t in TASKS]
    assert len(ids) == len(set(ids)), "duplicate task ids"
    rows = [build_task(t, out) for t in TASKS]
    write(out / "README.md", readme(rows))
    print(f"{len(rows)} tasks in {out}")


def readme(rows: list[dict]) -> str:
    lines = [
        "# RedRunner task set",
        "",
        "Generated by `scripts/redrunner_tasks.py build`; do not edit by hand. Each task is a fault",
        "injected into the shared base project `games/redrunner`; `tests/` holds the hidden tests,",
        "the fault-location ground truth (`expected.json`), the patches and the fixes the gate",
        "grades (`variants/`). Agents never see `tests/` or `solution/`.",
        "",
        "| Task | Split | Family | Difficulty | Targets | Alternative fix |",
        "|---|---|---|---|---|---|",
    ]
    for r in rows:
        n = "all" if r["target_tests"] == ["*"] else str(len(r["target_tests"]))
        lines.append(
            f"| `{r['task']}` | {r['split']} | {r['family']} | {r['difficulty']} | {n} | "
            f"{'yes' if r['alternative_fix'] else 'no: ' + r['alternative_note']} |"
        )
    return "\n".join(lines) + "\n"


# --- the gate -----------------------------------------------------------------------------------

VISIBLE = HiddenAssembly("RedRunner.Tests.Visible", "PlayMode")


def tree_hash(root: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        if p.is_file():
            h.update(p.relative_to(root).as_posix().encode())
            h.update(p.read_bytes())
    return h.hexdigest()


def variant_assets(task_dir: Path, scratch: Path, name: str) -> Path:
    dest = scratch / f"{task_dir.name}-{name}"
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(task_workspace(task_dir).path / "Assets", dest)
    if name == "gold":
        apply_overlay(dest, task_dir / "solution" / "files" / "Assets")
    elif name != "buggy":
        apply_overlay(dest, task_dir / "tests" / "variants" / name / "files" / "Assets")
    return dest


def short_tag(variant: str, attempt: int) -> str:
    """Short project-folder tags: Library paths inside the evaluator project exceed Windows'
    260-character limit when the folder name carries the variant name."""
    code = {"gold": "g", "buggy": "b", "alt": "a"}.get(variant)
    if code is None:
        code = "n" + hashlib.sha1(variant.encode()).hexdigest()[:4]
    return f"{code}{attempt}"


def failure_reasons(evidence: Path) -> dict[str, str]:
    reasons = {}
    for xml in evidence.glob("*.xml"):
        for case in ET.parse(xml).getroot().iter("test-case"):
            if case.get("result") == "Passed":
                continue
            msg = case.find("./failure/message")
            text_ = msg.text if msg is not None and msg.text else ""
            kp = re.search(r'KEYPOINT_FAILED \{"keypoint":"([^"]+)"', text_)
            if kp:
                reasons[case.get("name")] = kp.group(1)
            elif "Exception" in text_ or "[Error]" in text_ or "[Exception]" in text_:
                reasons[case.get("name")] = (
                    "exception" if "Exception" in text_ else "error"
                )
            else:
                reasons[case.get("name")] = (
                    "other: " + text_.strip().split("\n")[0][:100]
                )
    return reasons


def visible_run(
    evaluator: UnityEvaluator, task_dir: Path, assets: Path, tag: str, evidence: Path
) -> UnityGrade:
    project = evaluator.workspace_root / ("vis-" + short_name(task_dir.name, tag))
    grade = UnityGrade(status="graded")
    from frognano.datasets.workspace import library_seed_for

    try:
        build_project(
            task_dir,
            assets,
            project,
            library_seed_for(evaluator.library_seed, task_dir),
        )
        evaluator._run_assembly(project, VISIBLE, grade, evidence)
    finally:
        remove_path(project)
    return grade


class Gate:
    def __init__(self, evaluator: UnityEvaluator, out: Path, repeat: int) -> None:
        self.evaluator = evaluator
        self.out = out
        self.repeat = repeat
        self.lock = threading.Lock()
        self.rows = out / "gate.jsonl"

    def log(self, row: dict) -> None:
        with self.lock:
            with self.rows.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row) + "\n")
            print(
                json.dumps(
                    {k: row[k] for k in ("task", "variant", "ok") if k in row}
                    | {"why": row.get("why", "")}
                ),
                flush=True,
            )

    def grade(
        self,
        task_dir: Path,
        scratch: Path,
        variant: str,
        attempt: int,
        baseline: dict | None,
    ) -> tuple[UnityGrade, dict]:
        assets = variant_assets(task_dir, scratch, variant)
        evidence = self.out / "evidence" / task_dir.name / f"{variant}-{attempt}"
        grade = self.evaluator.grade(
            task_dir,
            assets,
            baseline=baseline,
            tag=short_tag(variant, attempt),
            evidence_dir=evidence,
        )
        return grade, failure_reasons(evidence)

    def baseline(self, task_dir: Path) -> dict:
        """The base project (= every task's reference solution), graded `repeat` times."""
        with tempfile.TemporaryDirectory(
            prefix="rr-gate-", ignore_cleanup_errors=True
        ) as tmp:
            first = None
            for attempt in range(self.repeat):
                grade, _ = self.grade(task_dir, Path(tmp), "gold", attempt, None)
                ok = (
                    grade.status == "graded"
                    and grade.outcomes
                    and all(o == "passed" for o in grade.outcomes.values())
                )
                same = first is None or grade.outcomes == first
                self.log(
                    {
                        "task": "_base",
                        "variant": "gold",
                        "attempt": attempt,
                        "ok": bool(ok and same),
                        "seconds": grade.seconds,
                        "status": grade.status,
                        "failed": sorted(
                            k for k, v in grade.outcomes.items() if v != "passed"
                        ),
                    }
                )
                if not (ok and same):
                    raise SystemExit(
                        "the base project does not pass its hidden tests the same way every time"
                    )
                first = grade.outcomes
        return first

    def check_task(self, task_dir: Path, baseline: dict) -> dict:
        expected = json.loads(
            (task_dir / "tests" / "expected.json").read_text(encoding="utf-8")
        )
        targets = (
            sorted(baseline)
            if expected["target_tests"] == ["*"]
            else sorted(expected["target_tests"])
        )
        result = {"task": task_dir.name, "conditions": {}}
        cond = result["conditions"]
        with tempfile.TemporaryDirectory(
            prefix="rr-gate-", ignore_cleanup_errors=True
        ) as tmp:
            scratch = Path(tmp)
            # reference solution = base project
            gold = variant_assets(task_dir, scratch, "gold")
            cond["gold_is_base"] = tree_hash(gold) == tree_hash(BASE / "Assets")
            # faulty project, repeated
            failing_sets, reasons_all, ok_runs = [], [], 0
            for attempt in range(self.repeat):
                grade, reasons = self.grade(
                    task_dir, scratch, "buggy", attempt, baseline
                )
                failed = sorted(k for k, v in grade.outcomes.items() if v != "passed")
                good = (
                    grade.status == "graded"
                    and grade.compiled
                    and grade.reward == 0.0
                    and failed == targets
                    and not grade.compile_errors
                )
                failing_sets.append(failed)
                reasons_all.append(reasons)
                ok_runs += good
                why = (
                    ""
                    if good
                    else f"status={grade.status} compiled={grade.compiled} unexpected={sorted(set(failed) - set(targets))} missed={sorted(set(targets) - set(failed))}"
                )
                self.log(
                    {
                        "task": task_dir.name,
                        "variant": "buggy",
                        "attempt": attempt,
                        "ok": bool(good),
                        "why": why,
                        "seconds": grade.seconds,
                        "failed": failed,
                        "reasons": reasons,
                    }
                )
            cond["buggy_fails_targets_only"] = ok_runs == self.repeat
            cond["buggy_same_every_run"] = all(
                f == failing_sets[0] for f in failing_sets
            ) and all(r == reasons_all[0] for r in reasons_all)
            kinds = sorted(set(reasons_all[0].values()))
            cond["buggy_fails_by_fault"] = bool(kinds) and not any(
                k.startswith("other") for k in kinds
            )
            result["failure_kinds"] = kinds
            # visible suite on the faulty project
            buggy = variant_assets(task_dir, scratch, "buggy")
            evidence = self.out / "evidence" / task_dir.name / "visible"
            vis = visible_run(self.evaluator, task_dir, buggy, "visible", evidence)
            vis_failed = sorted(k for k, v in vis.outcomes.items() if v != "passed")
            cond["visible_catches"] = (
                vis.status == "graded" and bool(vis.outcomes) and bool(vis_failed)
            )
            self.log(
                {
                    "task": task_dir.name,
                    "variant": "visible",
                    "ok": cond["visible_catches"],
                    "failed": vis_failed,
                    "status": vis.status,
                    "notes": vis.notes,
                }
            )
            # alternative fix and near-misses
            variants = (
                sorted(p.name for p in (task_dir / "tests" / "variants").iterdir())
                if (task_dir / "tests" / "variants").is_dir()
                else []
            )
            for name in variants:
                grade, reasons = self.grade(task_dir, scratch, name, 0, baseline)
                if name == "alt":
                    good = grade.status == "graded" and bool(grade.clean_success)
                else:
                    good = grade.status == "graded" and not grade.clean_success
                cond[name] = good
                self.log(
                    {
                        "task": task_dir.name,
                        "variant": name,
                        "ok": bool(good),
                        "status": grade.status,
                        "reward": grade.reward,
                        "clean": grade.clean_success,
                        "regressions": grade.regressions,
                        "compile_errors": grade.compile_errors[:3],
                        "failed": sorted(
                            k for k, v in grade.outcomes.items() if v != "passed"
                        ),
                        "reasons": reasons,
                    }
                )
            if "alt" not in variants:
                cond["alt"] = None  # no distinct alternative (expected.json says why)
        result["passed"] = all(v is not False for v in cond.values())
        return result


def gate(args: argparse.Namespace) -> None:
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    tasks_root = Path(args.tasks)
    task_dirs = sorted(p for p in tasks_root.iterdir() if (p / "task.toml").is_file())
    if args.task:
        task_dirs = [p for p in task_dirs if p.name in set(args.task)]
    evaluator = UnityEvaluator(
        workspace_root=Path(args.workspace_root),
        library_seed=Path(args.library_seed),
        timeout_sec=args.timeout,
    )
    g = Gate(evaluator, out, args.repeat)
    started = time.time()
    baseline_path = out / "baseline.json"
    if baseline_path.exists():
        baseline = json.loads(baseline_path.read_text())
    else:
        baseline = g.baseline(task_dirs[0])
        baseline_path.write_text(json.dumps(baseline, indent=1))
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        results = list(pool.map(lambda d: g.check_task(d, baseline), task_dirs))
    summary_path = out / "summary.json"
    summary = json.loads(summary_path.read_text()) if summary_path.exists() else {}
    for r in results:
        summary[r["task"]] = r
    summary_path.write_text(json.dumps(summary, indent=1))
    bad = [r["task"] for r in results if not r["passed"]]
    print(
        f"{len(results) - len(bad)}/{len(results)} tasks passed the gate in {time.time() - started:.0f} s; failed: {bad}"
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="command", required=True)
    b = sub.add_parser("build")
    b.add_argument("--out", default=str(REPO / "tasks" / "redrunner"))
    g = sub.add_parser("gate")
    g.add_argument("--tasks", default=str(REPO / "tasks" / "redrunner"))
    g.add_argument("--out", required=True)
    g.add_argument("--task", action="append")
    g.add_argument("--workers", type=int, default=1)
    g.add_argument("--repeat", type=int, default=5)
    g.add_argument("--timeout", type=int, default=600)
    g.add_argument(
        "--workspace-root",
        default=str(Path.home() / "frognano-unity-workspaces" / "eval"),
    )
    g.add_argument(
        "--library-seed",
        default=str(
            Path.home()
            / "frognano-unity-workspaces"
            / "eval"
            / "_library-seed-{project}"
        ),
    )
    args = ap.parse_args()
    if args.command == "build":
        build(Path(args.out))
    else:
        gate(args)


if __name__ == "__main__":
    main()
