"""Build two independent multi-fault tasks (one per game) under tasks/multi-fault-independent/.

- mf-rr-10 (RedRunner): 10 independent faults mapped 1-to-1 to 10 visible tests (5 code, 5 asset).
- mf-ca-7  (Coin Arena): 7 independent faults mapped 1-to-1 to all 7 behavioral visible tests (6 code, 1 prefab).

Keeps every original visible and hidden test untouched. Does not touch tasks/multi-place-dev/.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))

import multi_place_tasks as mp  # noqa: E402
import redrunner_tasks as rt  # noqa: E402

OUT = REPO / "tasks" / "multi-fault-independent"
CORE = "Assets/Scripts/Core/"

RR_SOURCES = [
    "rr-dev-a3-max-override",      # 1. Run_StartsAtRunSpeedAndAccelerates (Scenes/Play.unity)
    "rr-dev-a2-jump-prefab",       # 2. Jump_ReachesDesignHeight (Prefabs/RedRunner.prefab)
    "rr-dev-c1-air-jump",          # 3. Jump_OnlyFromGround (RedCharacter.cs)
    "rr-dev-c2-fall-threshold",    # 4. Fall_BelowLevelKills (RedCharacter.cs)
    "rr-test-c4-end-delay",        # 5. Death_OpensEndScreenAfterDelay (GameManager.cs)
    "rr-dev-c1-spike-normal",      # 6. Hazards_KillOnContact (Spike.cs)
    "rr-test-a4-start-coin-flag",  # 7. Coins_CollectedOnce (Prefabs/Blocks/Start.prefab)
    "rr-dev-a2-chest-narrow",      # 8. Chests_DropCoins (Prefabs/Blocks/Middle_6.prefab)
    "rr-test-a4-generation-list",  # 9. Terrain_UsesEveryMiddleBlock (Generation Settings.asset)
    "rr-test-c3-score-event",      # 10. Score_FollowsFurthestDistance (GameManager.cs)
]

RR_REPORT = (
    "Ten separate things are broken in this build:\n"
    "1. The runner never speeds up to full top speed during a run.\n"
    "2. Jumping does not reach the normal height.\n"
    "3. The runner can jump again while already in mid-air.\n"
    "4. Falling off the bottom of the level does not kill the runner.\n"
    "5. After death, the end screen opens much too early.\n"
    "6. Dropping onto spikes does not kill the runner.\n"
    "7. A coin on the starting block cannot be picked up.\n"
    "8. Opening a chest in one of the middle blocks drops too few coins.\n"
    "9. Terrain generation never spawns one of the middle block types.\n"
    "10. The distance score stops updating as the runner moves forward."
)

CA_FAULTS: list[tuple[str, rt.Edit]] = [
    # 1. CoinTouchedByPlayerAddsScore / TwoCoinsGiveTwoPoints
    (
        CORE + "ScoreModel.cs",
        rt.text("            Score += value;", "            Score += value * 2;", "ScoreModel.AddCoin"),
    ),
    # 2. FarCoinIsNotCollected / CoinOnContactBoundaryIsCollected
    (
        "Assets/Prefabs/Coin.prefab",
        rt.text("  radius: 0.3", "  radius: 8", kind="asset"),
    ),
    # 3. EnemyHitDealsDamage / ArmorReducesDamageButNeverBelowOne (off-by-one so DeadEnemy & Cooldown stay unmasked)
    (
        CORE + "CombatRules.cs",
        rt.text("            return Math.Max(1, attack - armor);", "            return Math.Max(1, attack - armor) + 1;", "CombatRules.ComputeDamage"),
    ),
    # 4. EnemyRespectsCooldown / EnemyCooldownLimitsHitRate
    (
        CORE + "GameSimulation.cs",
        rt.text("                    enemy.CooldownRemaining = enemy.Cooldown;\n", "", "GameSimulation.EnemiesAct"),
    ),
    # 5. HealthNeverNegative / HealthClampsAtZeroAndDies
    (
        CORE + "HealthModel.cs",
        rt.text("            Current = Math.Max(0, Current - amount);", "            Current = Current - amount;", "HealthModel.TakeDamage"),
    ),
    # 6. CollectingTargetCoinsWins / ReachingTargetWinsAndNotBefore
    (
        CORE + "GameSimulation.cs",
        rt.text(
            "            if (WinRules.IsWon(Score.Score, Config.TargetScore))\n"
            "            {\n"
            "                State = GameState.Won;\n"
            "            }\n"
            "            else if (WinRules.IsLost(Player.Health))",
            "            if (WinRules.IsLost(Player.Health))",
            "GameSimulation.Step",
        ),
    ),
    # 7. DeadEnemyCannotAttack / DeadCharactersCannotAttack
    (
        CORE + "CombatRules.cs",
        rt.text("            return attackerAlive && cooldownRemaining <= 0f;", "            return cooldownRemaining <= 0f;", "CombatRules.CanAttack"),
    ),
]

CA_TARGETS = [
    "TwoCoinsGiveTwoPoints",
    "CoinOnContactBoundaryIsCollected",
    "ArmorReducesDamageButNeverBelowOne",
    "EnemyCooldownLimitsHitRate",
    "HealthClampsAtZeroAndDies",
    "ReachingTargetWinsAndNotBefore",
    "DeadCharactersCannotAttack",
]

CA_REPORT = (
    "Seven separate things are broken in this build:\n"
    "1. Collecting a coin adds the wrong number of points to the score.\n"
    "2. Coins far away from the player are collected immediately.\n"
    "3. Enemy hits deal the wrong amount of damage.\n"
    "4. Enemies ignore their attack cooldown and hit on every tick.\n"
    "5. Taking heavy damage drops health below zero.\n"
    "6. Reaching the target coin score does not win the round.\n"
    "7. Dead enemies can still attack the player."
)


def build_redrunner() -> dict:
    by_id = {t.id: t for t in rt.TASKS}
    chosen = [by_id[tid] for tid in RR_SOURCES]
    faults = [edit for t in chosen for edit in t.faults]
    targets = list(dict.fromkeys(test for t in chosen for test in t.targets))
    keypoints = list(dict.fromkeys(kp for t in chosen for kp in t.keypoints))
    task = rt.Task(
        "mf-rr-10",
        "multi-fault-independent",
        "independent",
        "drawn",
        RR_REPORT,
        faults,
        targets,
        keypoints,
        alt_note="10 independent faults (1-to-1 with visible tests)",
        near_note="partial fixes leave remaining visible/hidden tests failing",
    )
    expected = rt.build_task(task, OUT)
    expected["shape"] = "independent"
    expected["source_tasks"] = RR_SOURCES
    rt.write(OUT / "mf-rr-10" / "tests" / "expected.json", json.dumps(expected, indent=1) + "\n")
    return expected


def build_coin_arena() -> dict:
    dest = OUT / "mf-ca-7"
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(mp.COIN_ARENA, dest, ignore=shutil.ignore_patterns("solution"))
    # Start from completely clean Coin Arena files
    for p in (mp.COIN_ARENA / "solution" / "files").rglob("*"):
        if p.is_file():
            rel = p.relative_to(mp.COIN_ARENA / "solution" / "files").as_posix()
            rt.write(dest / "workspace" / rel, mp.clean_file("coin-arena", rel))
    # Apply the 7 independent faults
    files = {rel: mp.clean_file("coin-arena", rel) for rel, _ in CA_FAULTS}
    locations = rt.apply_edits(files, CA_FAULTS)
    for rel, body in files.items():
        clean = mp.clean_file("coin-arena", rel)
        assert body != clean, f"fault had no effect on {rel}"
        rt.write(dest / "workspace" / rel, body)
        rt.write(dest / "solution" / "files" / rel, clean)
    rt.write(dest / "solution" / "solve.sh", (mp.COIN_ARENA / "solution" / "solve.sh").read_bytes())
    for name in ("instruction.md", "instruction-unity.md"):
        rest = mp._read(mp.COIN_ARENA / name).split("\n\n", 1)[1]
        rt.write(dest / name, f"Bug report: {CA_REPORT}\n\n{rest}")
    base_expected = json.loads((mp.COIN_ARENA / "tests" / "expected.json").read_text("utf-8"))
    expected = {
        "task": "mf-ca-7",
        "kind": "mixed",
        "difficulty": "drawn",
        "shape": "independent",
        "target_tests": CA_TARGETS,
        "fault_locations": [loc.to_dict() for loc in locations],
        "baseline_hidden_outcomes": base_expected["baseline_hidden_outcomes"],
        "report": CA_REPORT,
    }
    rt.write(dest / "tests" / "expected.json", json.dumps(expected, indent=1) + "\n")
    return expected


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    rr = build_redrunner()
    ca = build_coin_arena()
    readme = "\n".join(
        [
            "# Independent multi-fault tasks (1-to-1 with visible tests)",
            "",
            "Generated by `ops/gemini/build_multi_fault.py`. Original visible and hidden test suites are untouched.",
            "",
            "| Task | Game | Faults | Visible tests failing | Hidden target tests |",
            "|---|---|---:|---:|---:|",
            f"| `mf-rr-10` | redrunner | 10 (5 code, 5 asset) | 10 / 14 | {len(rr['target_tests'])} |",
            f"| `mf-ca-7` | coin-arena | 7 (6 code, 1 prefab) | 7 / 8 | {len(ca['target_tests'])} |",
            "",
        ]
    )
    rt.write(OUT / "README.md", readme)
    print(f"Built mf-rr-10 ({len(rr['fault_locations'])} faults, {len(rr['target_tests'])} hidden targets)")
    print(f"Built mf-ca-7  ({len(ca['fault_locations'])} faults, {len(ca['target_tests'])} hidden targets)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
