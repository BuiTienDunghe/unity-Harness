"""The 8 multi-place practice faults (docs/harness-v8-plan.md, section 4). Open: used while v8 is written.
Trial runs use the five of TRIAL; all eight run, with the hidden exam set, once v8 beats v7 on those five.

Each entry of `places` is one place that has to be repaired. The exam set must not reuse these pairs.
"""

from __future__ import annotations

import redrunner_tasks as rt
from multi_place_tasks import MultiTask

RR = rt.SCRIPTS
CORE = "Assets/Scripts/Core/"
code = rt.text


def asset(old: str, new: str) -> rt.Edit:
    return rt.text(old, new, kind="asset")


TASKS = [
    # --- closed: nothing changes until every place is repaired ---------------------------------
    MultiTask(
        "mp-dev-01", "redrunner", "closed",
        "After the runner dies the world stands still and nothing else happens: no end screen comes up.",
        [
            [(RR + "GameManager.cs", code("            UIManager.Singleton.OpenScreen(endScreen);\n", "", "GameManager.DeathCrt"))],
            [(RR + "UI/UIScreen/EndScreen.cs", code("            base.UpdateScreenStatus(open);\n", "", "EndScreen.UpdateScreenStatus"))],
        ],
    ),
    MultiTask(
        "mp-dev-02", "redrunner", "closed",
        "Spikes are harmless: the runner can drop right onto them, and the run simply goes on.",
        [
            [(rt.BLOCKS + "Middle.prefab", rt.collider_field("Enemies/Spike", 0, "m_IsTrigger", "1"))],
            [(RR + "Enemies/Spike.cs", code("\t\t\ttarget.Die (true);\n", "", "Spike.Kill"))],
        ],
    ),
    MultiTask(
        "mp-dev-03", "coin-arena", "closed",
        "Enemies reach the player and stand on top of them, but the player's health never goes down.",
        [
            [(CORE + "CombatRules.cs", code("return Math.Max(1, attack - armor);", "return Math.Max(0, armor - attack);", "CombatRules.ComputeDamage"))],
            [(CORE + "GameSimulation.cs", code("                    Player.Health.TakeDamage(CombatRules.ComputeDamage(enemy.Attack, Player.Armor));\n", "", "GameSimulation.EnemiesAct"))],
        ],
    ),
    MultiTask(
        "mp-dev-04", "coin-arena", "closed",
        "An enemy that touches the player hits on every tick instead of once per second, so the player dies almost at once.",
        [
            [("Assets/Prefabs/Enemy.prefab", asset("  attackCooldown: 1\n", "  attackCooldown: 0\n"))],
            [(CORE + "GameSimulation.cs", code("                    enemy.CooldownRemaining = enemy.Cooldown;\n", "", "GameSimulation.EnemiesAct"))],
            [(CORE + "CombatRules.cs", code("return attackerAlive && cooldownRemaining <= 0f;", "return attackerAlive;", "CombatRules.CanAttack"))],
        ],
    ),
    # --- cascade: the first repair uncovers the second fault -------------------------------------
    MultiTask(
        "mp-dev-05", "redrunner", "cascade",
        "The game is broken from the first second: errors appear when it starts, and the score stays at zero.",
        [
            [(rt.PLAY, rt.field_of("GameManager", 0, "m_MainCharacter", "{fileID: 0}"))],
            [(RR + "GameManager.cs", code("m_MainCharacter.transform.position.x > m_Score)", "m_MainCharacter.transform.position.x < m_Score)", "GameManager.Update"))],
        ],
    ),
    MultiTask(
        # Meant as a cascade; measured 2026-12-26: either repair alone turns Restart_AfterLongRunIsClean green.
        # Restart_RestoresRun needs both.
        "mp-dev-06", "redrunner", "independent",
        "Pressing restart after a game over does not give a proper new run.",
        [
            [(RR + "Characters/RedCharacter.cs", code("            IsDead.Value = false;\n\t\t\tm_ClosingEye = false;", "\t\t\tm_ClosingEye = false;", "RedCharacter.Reset"))],
            [(RR + "TerrainGeneration/TerrainGenerator.cs", code("\t\t\tm_GeneratedStartBlocksCount = 0;\n", "", "TerrainGenerator.Reset"))],
        ],
    ),
    # --- inverse: one correct repair alone makes it worse -----------------------------------------
    MultiTask(
        "mp-dev-07", "coin-arena", "inverse",
        "A very big hit gives the player more health than the maximum instead of killing them.",
        [
            [(CORE + "CombatRules.cs", code("return Math.Max(1, attack - armor);", "return Math.Min(-1, armor - attack);", "CombatRules.ComputeDamage"))],
            [(CORE + "HealthModel.cs", code(
                "            if (amount <= 0)\n            {\n                return;\n            }\n\n            Current = Math.Max(0, Current - amount);",
                "            if (amount == 0)\n            {\n                return;\n            }\n\n            Current = Math.Max(0, Current + amount);",
                "HealthModel.TakeDamage"))],
        ],
    ),
    # --- independent: the control group -----------------------------------------------------------
    MultiTask(
        "mp-dev-08", "redrunner", "independent",
        "Two things are wrong: the runner never gets faster during a run, and one of the coins cannot be picked up.",
        [
            [(RR + "Characters/RedCharacter.cs", code("Mathf.SmoothDamp ( m_Speed.x, m_MaxRunSpeed,", "Mathf.SmoothDamp ( m_Speed.x, m_RunSpeed,", "RedCharacter.Update"))],
            [(rt.BLOCKS + "Middle_3.prefab", rt.field_of("Collectables/Coin", 0, "m_UseOnTriggerEnter2D", "0"))],
        ],
    ),
]

# The trial runs: one closed (code + asset), one closed at three places, one cascade, one inverse, one independent.
TRIAL = ("mp-dev-02", "mp-dev-04", "mp-dev-05", "mp-dev-07", "mp-dev-08")
