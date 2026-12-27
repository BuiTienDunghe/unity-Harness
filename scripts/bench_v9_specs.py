"""Specifications for all 30 anti-overfit benchmark tasks in tasks/bench-v9-30/.

Suites:
  - single-1   (15 tasks: b9-s1-01 .. b9-s1-15): 12 single-fault (8 RedRunner + 4 Coin Arena)
                                                  + 3 mini feature-dev (1 RedRunner + 2 Coin Arena)
  - multi-2-3  (10 tasks: b9-m23-01 .. b9-m23-10): 5 RedRunner + 5 Coin Arena coupled 2-3 place faults
  - stress-10  ( 5 tasks: b9-x10-01 .. b9-x10-05): 2 Coin Arena + 3 RedRunner 10-fault stress scenarios

Every prompt is strictly symptom-only (no filenames, class names, method names, or field names;
feature tasks describe behavioral requirements cleanly without leaking solution patches).
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import redrunner_tasks as rt  # noqa: E402

RR = rt.SCRIPTS
CORE = "Assets/Scripts/Core/"
code = rt.text


def asset(old: str, new: str) -> rt.Edit:
    return rt.text(old, new, kind="asset")


@dataclass
class BenchV9Task:
    id: str
    suite: str  # single-1 | multi-2-3 | stress-10
    game: str  # redrunner | coin-arena
    task_kind: str  # repair | feature
    shape: str  # single | feature | closed | cascade | inverse | independent | mixed
    report: str  # symptom-only prompt (no file/class/field leaks)
    places: list[list[rt.FileEdit]]  # for repair: faults injected; for feature: reference solution edits!
    expected_hidden_targets: list[str]
    fault_to_targets: dict[str, list[str]] = field(default_factory=dict)
    feature_test_pack: str | None = None  # "toggle_pause" | "heal" | "bounds" | None
    notes: str = ""

    @property
    def fault_count(self) -> int:
        return len(self.places)


# ===========================================================================
# SUITE A — single-1 (15 tasks: 12 single-fault + 3 mini feature-dev)
# ===========================================================================

SINGLE_1_TASKS: list[BenchV9Task] = [
    BenchV9Task(
        id="b9-s1-01",
        suite="single-1",
        game="redrunner",
        task_kind="repair",
        shape="single",
        report=(
            "As the runner moves to the right during a run, the camera stays pinned on the left side "
            "and never follows the runner horizontally."
        ),
        places=[[
            (RR + "Utilities/CameraController.cs", code(
                "\t\t\t\tcameraPosition.x = targetPosition.x;\n",
                "\t\t\t\tcameraPosition.x = m_MinX;\n",
                "CameraController.Follow",
            )),
        ]],
        expected_hidden_targets=["Camera_FollowsAndBroadcastsDelta"],
    ),
    BenchV9Task(
        id="b9-s1-02",
        suite="single-1",
        game="redrunner",
        task_kind="repair",
        shape="single",
        report=(
            "Picking up coins increases the player's coin count internally, but the coin counter shown "
            "on the on-screen display stays frozen and never updates."
        ),
        places=[[
            (RR + "UI/UICoinText.cs", code(
                "            GameManager.Singleton.m_Coin.AddEventAndFire(UpdateCoinsText, this);\n",
                "",
                "UICoinText.Start",
            )),
        ]],
        expected_hidden_targets=["HudCoinText_FormatsMultipleCoinUpdates"],
    ),
    BenchV9Task(
        id="b9-s1-03",
        suite="single-1",
        game="redrunner",
        task_kind="repair",
        shape="single",
        report=(
            "After finishing a long run and then dying early on the next run, the best-distance readout "
            "on the screen drops down to the latest run's shorter distance instead of keeping the best record."
        ),
        places=[[
            (RR + "UI/UIHighScoreText.cs", code(
                "\t\t\ttext = highScore.ToLength ();\n",
                "\t\t\ttext = lastScore.ToLength ();\n",
                "UIHighScoreText.GameManager_OnScoreChanged",
            )),
        ]],
        expected_hidden_targets=["HudHighScoreText_PreservesPeakAcrossRuns"],
    ),
    BenchV9Task(
        id="b9-s1-04",
        suite="single-1",
        game="redrunner",
        task_kind="repair",
        shape="single",
        report=(
            "When a menu or gameplay screen is open, its buttons cannot be interacted with because "
            "the screen's interactable state is inverted."
        ),
        places=[[
            (RR + "UI/UIScreen/UIScreen.cs", code(
                "            m_CanvasGroup.interactable = open;\n",
                "            m_CanvasGroup.interactable = !open;\n",
                "UIScreen.UpdateScreenStatus",
            )),
        ]],
        expected_hidden_targets=["Screen_ClosedAndOpenedCanvasGroupMatch"],
    ),
    BenchV9Task(
        id="b9-s1-05",
        suite="single-1",
        game="redrunner",
        task_kind="repair",
        shape="single",
        report=(
            "Clicking the pause button opens the pause overlay, but the game never actually pauses "
            "and time keeps running in the background."
        ),
        places=[[
            (RR + "UI/UIScreen/InGameScreen.cs", code(
                "                GameManager.Singleton.StopGame();\n",
                "",
                "InGameScreen.Start",
            )),
        ]],
        expected_hidden_targets=["PauseAndResume_PreserveScoreAndStopMotion"],
    ),
    BenchV9Task(
        id="b9-s1-06",
        suite="single-1",
        game="redrunner",
        task_kind="repair",
        shape="single",
        report=(
            "Sound effects such as coin pickups, water splashes, and button clicks stay silent because "
            "the audio player clears the sound clip instead of assigning it before playing."
        ),
        places=[[
            (RR + "AudioManager.cs", code(
                "\t\t\taudio.clip = clip;\n",
                "\t\t\taudio.clip = null;\n",
                "AudioManager.PlaySoundOn",
            )),
        ]],
        expected_hidden_targets=["AudioManager_AssignsDistinctEffectClips"],
    ),
    BenchV9Task(
        id="b9-s1-07",
        suite="single-1",
        game="redrunner",
        task_kind="repair",
        shape="single",
        report=(
            "The eyes on spiked mace hazards never look toward the runner when the runner gets close."
        ),
        places=[[
            (RR + "Enemies/Eye.cs", code(
                'LayerMask.GetMask ( "Characters" )',
                'LayerMask.GetMask ( "Ground" )',
                "Eye.Update",
            )),
        ]],
        expected_hidden_targets=["EnemyEye_MovesPupilTowardRunnerDirection"],
    ),
    BenchV9Task(
        id="b9-s1-08",
        suite="single-1",
        game="redrunner",
        task_kind="repair",
        shape="single",
        report=(
            "One of the spiked mace hazards in a terrain block is missing/inactive and cannot harm "
            "the runner on contact."
        ),
        places=[[
            (rt.BLOCKS + "Middle_15.prefab", rt.set_active("Enemies/Mace", 0, False)),
        ]],
        expected_hidden_targets=['BlockHazards_KillOnContact("Middle_15")'],
    ),
    BenchV9Task(
        id="b9-s1-09",
        suite="single-1",
        game="coin-arena",
        task_kind="repair",
        shape="single",
        report=(
            "The player's loaded melee attack reach is much shorter than designed, so enemies standing "
            "at normal melee range cannot be hit."
        ),
        places=[[
            ("Assets/Scripts/AssetConfigLoader.cs", code(
                "                PlayerAttackRange = player.AttackRange,\n",
                "                PlayerAttackRange = player.Radius,\n",
                "AssetConfigLoader.Build",
            )),
        ]],
        expected_hidden_targets=["LoaderMapsAllPlayerAndEnemyFields"],
    ),
    BenchV9Task(
        id="b9-s1-10",
        suite="single-1",
        game="coin-arena",
        task_kind="repair",
        shape="single",
        report=(
            "A single player attack swing damages every nearby enemy at once instead of hitting only "
            "one enemy per strike."
        ),
        places=[[
            (CORE + "GameSimulation.cs", code(
                "                    Log.Add($\"tick {Tick}: Player hit {enemy.Name} (hp {enemy.Health.Current})\");\n"
                "                    break;\n",
                "                    Log.Add($\"tick {Tick}: Player hit {enemy.Name} (hp {enemy.Health.Current})\");\n",
                "GameSimulation.PlayerAttack",
            )),
        ]],
        expected_hidden_targets=["PlayerAttackSingleTargetAndCooldownEnforced"],
    ),
    BenchV9Task(
        id="b9-s1-11",
        suite="single-1",
        game="coin-arena",
        task_kind="repair",
        shape="single",
        report=(
            "Enemies spawn in the arena but stand completely still and never move toward the player."
        ),
        places=[[
            ("Assets/Prefabs/Enemy.prefab", asset(
                "  speed: 2\n",
                "  speed: 0\n",
            )),
        ]],
        expected_hidden_targets=["EnemyMovesTowardPlayerAlongBothAxes", "LoaderMapsAllPlayerAndEnemyFields"],
    ),
    BenchV9Task(
        id="b9-s1-12",
        suite="single-1",
        game="coin-arena",
        task_kind="repair",
        shape="single",
        report=(
            "When the player walks over a coin in the live scene, the score increases internally, "
            "but the coin object remains visible in the scene instead of disappearing."
        ),
        places=[[
            ("Assets/Scripts/GameManager.cs", code(
                "                coinViews[i].SetActive(Simulation.Coins[i].Active);\n",
                "",
                "GameManager.SyncViews",
            )),
        ]],
        expected_hidden_targets=["PlayMode_SyncViewsUpdatesPlayerCoinsAndDeadEnemies"],
    ),
    # --- 3 Mini Feature-Development tasks (FeatureBench / SWE-Game style) ---
    BenchV9Task(
        id="b9-s1-13",
        suite="single-1",
        game="redrunner",
        task_kind="feature",
        shape="feature",
        report=(
            "Add a single-call pause toggle operation on the main game controller: add a public "
            "parameterless TogglePause() method that pauses an active run (stopping gameplay and "
            "opening the pause screen) and resumes when called again (reopening the in-game screen "
            "and resuming gameplay while preserving score and coins). If a run has not started yet "
            "or the runner is dead, calling TogglePause() must do nothing. Keep all existing game "
            "behavior unchanged."
        ),
        places=[[
            (RR + "GameManager.cs", code(
                "        public void EndGame()\n",
                "        public void TogglePause()\n"
                "        {\n"
                "            if (!m_GameStarted || (m_MainCharacter != null && m_MainCharacter.IsDead.Value))\n"
                "            {\n"
                "                return;\n"
                "            }\n"
                "            if (m_GameRunning)\n"
                "            {\n"
                "                var pauseScreen = UIManager.Singleton.UISCREENS.Find(el => el.ScreenInfo == UIScreenInfo.PAUSE_SCREEN);\n"
                "                if (pauseScreen != null) UIManager.Singleton.OpenScreen(pauseScreen);\n"
                "                StopGame();\n"
                "            }\n"
                "            else\n"
                "            {\n"
                "                var inGameScreen = UIManager.Singleton.UISCREENS.Find(el => el.ScreenInfo == UIScreenInfo.IN_GAME_SCREEN);\n"
                "                if (inGameScreen != null) UIManager.Singleton.OpenScreen(inGameScreen);\n"
                "                ResumeGame();\n"
                "            }\n"
                "        }\n\n"
                "        public void EndGame()\n",
                "GameManager.TogglePause",
            )),
        ]],
        expected_hidden_targets=["HiddenFeature_TogglePause_PreservesStateAndIgnoresUnstarted"],
        feature_test_pack="toggle_pause",
    ),
    BenchV9Task(
        id="b9-s1-14",
        suite="single-1",
        game="coin-arena",
        task_kind="feature",
        shape="feature",
        report=(
            "Add healing on enemy defeat: add a public Heal(int amount) method to the health model "
            "(ignoring non-positive amounts, doing nothing when already dead, and clamping health at "
            "maximum), add a public int KillHealAmount field defaulting to 0 on the simulation "
            "configuration, and heal the player by KillHealAmount whenever the player's attack "
            "defeats an enemy. All existing behavior must stay unchanged when KillHealAmount is 0."
        ),
        places=[[
            (CORE + "HealthModel.cs", code(
                "            Current = Math.Max(0, Current - amount);\n        }\n",
                "            Current = Math.Max(0, Current - amount);\n        }\n\n"
                "        public void Heal(int amount)\n"
                "        {\n"
                "            if (amount <= 0 || IsDead)\n"
                "            {\n"
                "                return;\n"
                "            }\n\n"
                "            Current = Math.Min(Max, Current + amount);\n"
                "        }\n",
                "HealthModel.Heal",
            )),
            (CORE + "GameConfig.cs", code(
                "        public int TargetScore = 3;\n",
                "        public int TargetScore = 3;\n"
                "        public int KillHealAmount = 0;\n",
                "GameConfig.KillHealAmount",
            )),
            (CORE + "GameSimulation.cs", code(
                "                    enemy.Health.TakeDamage(CombatRules.ComputeDamage(Player.Attack, enemy.Armor));\n"
                "                    Player.CooldownRemaining = Player.Cooldown;\n",
                "                    enemy.Health.TakeDamage(CombatRules.ComputeDamage(Player.Attack, enemy.Armor));\n"
                "                    if (enemy.Health.IsDead && Config.KillHealAmount > 0)\n"
                "                    {\n"
                "                        Player.Health.Heal(Config.KillHealAmount);\n"
                "                    }\n"
                "                    Player.CooldownRemaining = Player.Cooldown;\n",
                "GameSimulation.PlayerAttack",
            )),
        ]],
        expected_hidden_targets=["HiddenFeature_HealEdgeCasesAndNonLethalNoHeal"],
        feature_test_pack="heal",
    ),
    BenchV9Task(
        id="b9-s1-15",
        suite="single-1",
        game="coin-arena",
        task_kind="feature",
        shape="feature",
        report=(
            "Add optional arena boundary clamping: add a public float ArenaHalfExtent field "
            "defaulting to 0f on the simulation configuration. When ArenaHalfExtent is greater than "
            "zero, clamp both the player's and every moving enemy's X and Y coordinates into "
            "[-ArenaHalfExtent, +ArenaHalfExtent] after movement on each tick. When ArenaHalfExtent "
            "is 0 or negative, keep the arena unbounded as before."
        ),
        places=[[
            (CORE + "GameConfig.cs", code(
                "        public int TargetScore = 3;\n",
                "        public int TargetScore = 3;\n"
                "        public float ArenaHalfExtent = 0f;\n",
                "GameConfig.ArenaHalfExtent",
            )),
            (CORE + "GameSimulation.cs", code(
                "        private void TickCooldowns()\n",
                "        private Vec2 ClampToArena(Vec2 pos)\n"
                "        {\n"
                "            if (Config.ArenaHalfExtent <= 0f)\n"
                "            {\n"
                "                return pos;\n"
                "            }\n"
                "            float limit = Config.ArenaHalfExtent;\n"
                "            float x = pos.X < -limit ? -limit : (pos.X > limit ? limit : pos.X);\n"
                "            float y = pos.Y < -limit ? -limit : (pos.Y > limit ? limit : pos.Y);\n"
                "            return new Vec2(x, y);\n"
                "        }\n\n"
                "        private void TickCooldowns()\n",
                "GameSimulation.ClampToArena",
            )),
            (CORE + "GameSimulation.cs", code(
                "            Player.Position = Player.Position + moveInput.Normalized * (Player.Speed * Dt);\n",
                "            Player.Position = ClampToArena(Player.Position + moveInput.Normalized * (Player.Speed * Dt));\n",
                "GameSimulation.ClampToArena",
            )),
            (CORE + "GameSimulation.cs", code(
                "                        enemy.Position = enemy.Position + toPlayer.Normalized * (enemy.Speed * Dt);\n",
                "                        enemy.Position = ClampToArena(enemy.Position + toPlayer.Normalized * (enemy.Speed * Dt));\n",
                "GameSimulation.ClampToArena",
            )),
        ]],
        expected_hidden_targets=["HiddenFeature_BothPlayerAndEnemiesClampedOnBothAxes"],
        feature_test_pack="bounds",
    ),
]


# ===========================================================================
# SUITE B — multi-2-3 (10 tasks: 5 RedRunner + 5 Coin Arena, 2-3 coupled places)
# ===========================================================================

MULTI_2_3_TASKS: list[BenchV9Task] = [
    BenchV9Task(
        id="b9-m23-01",
        suite="multi-2-3",
        game="redrunner",
        task_kind="repair",
        shape="closed",
        report=(
            "Collecting coins never changes the coin counter on the display; it stays stuck showing "
            "zero throughout the entire run."
        ),
        places=[
            [(RR + "UI/UICoinText.cs", code(
                "            GameManager.Singleton.m_Coin.AddEventAndFire(UpdateCoinsText, this);\n",
                "",
                "UICoinText.Start",
            ))],
            [(RR + "UI/UICoinText.cs", code(
                "            text = string.Format(m_CoinTextFormat, newCoinValue);\n",
                '            text = "x 0";\n',
                "UICoinText.UpdateCoinsText",
            ))],
        ],
        expected_hidden_targets=["HudCoinText_FormatsMultipleCoinUpdates"],
    ),
    BenchV9Task(
        id="b9-m23-02",
        suite="multi-2-3",
        game="redrunner",
        task_kind="repair",
        shape="closed",
        report=(
            "During a run the camera stays locked at a fixed horizontal position and refuses to "
            "follow the runner forward across the level."
        ),
        places=[
            [(RR + "Utilities/CameraController.cs", code(
                "\t\t\t\tcameraPosition.x = targetPosition.x;\n",
                "\t\t\t\tcameraPosition.x = m_MinX;\n",
                "CameraController.Follow",
            ))],
            [(rt.PLAY, rt.field_of("Utilities/CameraController", 0, "m_MinX", "9999"))],
        ],
        expected_hidden_targets=["Camera_FollowsAndBroadcastsDelta"],
    ),
    BenchV9Task(
        id="b9-m23-03",
        suite="multi-2-3",
        game="redrunner",
        task_kind="repair",
        shape="closed",
        report=(
            "The runner stands on flat ground but can never jump, as if the game never detects "
            "that the runner is touching the floor."
        ),
        places=[
            [(RR + "Utilities/GroundCheck.cs", code(
                "\t\t\tRaycastHit2D hit1 = Physics2D.Raycast (left, new Vector2 (0f, -1f), m_RayDistance, LayerMask.GetMask (GROUND_LAYER_NAME));\n"
                "\t\t\tDebug.DrawRay (left, new Vector2 (0f, -m_RayDistance));\n"
                "\t\t\tbool grounded1 = hit1 != null && hit1.collider != null && hit1.collider.CompareTag (GROUND_TAG);\n"
                "\t\t\n"
                "\t\t\tRaycastHit2D hit2 = Physics2D.Raycast (center, new Vector2 (0f, -1f), m_RayDistance, LayerMask.GetMask (GROUND_LAYER_NAME));\n"
                "\t\t\tDebug.DrawRay (center, new Vector2 (0f, -m_RayDistance));\n"
                "\t\t\tbool grounded2 = hit2 != null && hit2.collider != null && hit2.collider.CompareTag (GROUND_TAG);\n"
                "\t\t\n"
                "\t\t\tRaycastHit2D hit3 = Physics2D.Raycast (right, new Vector2 (0f, -1f), m_RayDistance, LayerMask.GetMask (GROUND_LAYER_NAME));\n",
                "\t\t\tRaycastHit2D hit1 = Physics2D.Raycast (left, new Vector2 (0f, 1f), m_RayDistance, LayerMask.GetMask (GROUND_LAYER_NAME));\n"
                "\t\t\tDebug.DrawRay (left, new Vector2 (0f, -m_RayDistance));\n"
                "\t\t\tbool grounded1 = hit1 != null && hit1.collider != null && hit1.collider.CompareTag (GROUND_TAG);\n"
                "\t\t\n"
                "\t\t\tRaycastHit2D hit2 = Physics2D.Raycast (center, new Vector2 (0f, 1f), m_RayDistance, LayerMask.GetMask (GROUND_LAYER_NAME));\n"
                "\t\t\tDebug.DrawRay (center, new Vector2 (0f, -m_RayDistance));\n"
                "\t\t\tbool grounded2 = hit2 != null && hit2.collider != null && hit2.collider.CompareTag (GROUND_TAG);\n"
                "\t\t\n"
                "\t\t\tRaycastHit2D hit3 = Physics2D.Raycast (right, new Vector2 (0f, 1f), m_RayDistance, LayerMask.GetMask (GROUND_LAYER_NAME));\n",
                "GroundCheck.Update",
            ))],
            [(rt.RUNNER_PREFAB, rt.field_of("Utilities/GroundCheck", 0, "m_RayDistance", "0.01"))],
        ],
        expected_hidden_targets=["Jump_ReachesDesignHeight"],
    ),
    BenchV9Task(
        id="b9-m23-04",
        suite="multi-2-3",
        game="redrunner",
        task_kind="repair",
        shape="cascade",
        report=(
            "The pause menu workflow is broken: open screens do not block clicks properly, pausing "
            "does not stop gameplay, and resuming does not restart gameplay."
        ),
        places=[
            [(RR + "UI/UIScreen/UIScreen.cs", code(
                "            m_CanvasGroup.blocksRaycasts = open;\n",
                "            m_CanvasGroup.blocksRaycasts = false;\n",
                "UIScreen.UpdateScreenStatus",
            ))],
            [(RR + "UI/UIScreen/InGameScreen.cs", code(
                "                GameManager.Singleton.StopGame();\n",
                "",
                "InGameScreen.Start",
            ))],
            [(RR + "UI/UIScreen/PauseScreen.cs", code(
                "                GameManager.Singleton.StartGame();\n",
                "",
                "PauseScreen.Start",
            ))],
        ],
        expected_hidden_targets=[
            "Screen_ClosedAndOpenedCanvasGroupMatch",
            "PauseAndResume_PreserveScoreAndStopMotion",
        ],
    ),
    BenchV9Task(
        id="b9-m23-05",
        suite="multi-2-3",
        game="redrunner",
        task_kind="repair",
        shape="cascade",
        report=(
            "Falling into water hazards does not kill the runner, and water splash audio does not "
            "assign its sound effect."
        ),
        places=[
            [(rt.BLOCKS + "Middle_4.prefab", rt.collider_field("Enemies/Water", 0, "m_IsTrigger", "0"))],
            [(RR + "Enemies/Water.cs", code(
                "\t\t\ttarget.Die ();\n",
                "",
                "Water.Kill",
            ))],
            [(RR + "AudioManager.cs", code(
                "\t\t\tPlaySoundOn (m_DieAudioSource, m_WaterSplashSound);\n",
                "",
                "AudioManager.PlayWaterSplashSound",
            ))],
        ],
        expected_hidden_targets=[
            'BlockHazards_KillOnContact("Start")',
            'BlockHazards_KillOnContact("Middle_4")',
            "AudioManager_AssignsDistinctEffectClips",
        ],
    ),
    BenchV9Task(
        id="b9-m23-06",
        suite="multi-2-3",
        game="coin-arena",
        task_kind="repair",
        shape="closed",
        report=(
            "The player can press attack right next to an enemy, but enemies never take any damage "
            "from the player's attacks."
        ),
        places=[
            [("Assets/Prefabs/Player.prefab", asset(
                "  attackRange: 1.5\n",
                "  attackRange: 0\n",
            ))],
            [(CORE + "GameSimulation.cs", code(
                "                    enemy.Health.TakeDamage(CombatRules.ComputeDamage(Player.Attack, enemy.Armor));\n",
                "",
                "GameSimulation.PlayerAttack",
            ))],
        ],
        expected_hidden_targets=[
            "PlayerAttackKillsEnemy",
            "PlayerAttackSingleTargetAndCooldownEnforced",
            "LoaderMapsAllPlayerAndEnemyFields",
        ],
    ),
    BenchV9Task(
        id="b9-m23-07",
        suite="multi-2-3",
        game="coin-arena",
        task_kind="repair",
        shape="closed",
        report=(
            "Enemies stand frozen in place and never chase the player across the arena."
        ),
        places=[
            [("Assets/Scripts/AssetConfigLoader.cs", code(
                "                EnemySpeed = enemy.Speed,\n",
                "                EnemySpeed = 0f,\n",
                "AssetConfigLoader.Build",
            ))],
            [("Assets/Prefabs/Enemy.prefab", asset(
                "  speed: 2\n",
                "  speed: 0\n",
            ))],
        ],
        expected_hidden_targets=[
            "EnemyMovesTowardPlayerAlongBothAxes",
            "LoaderMapsAllPlayerAndEnemyFields",
        ],
    ),
    BenchV9Task(
        id="b9-m23-08",
        suite="multi-2-3",
        game="coin-arena",
        task_kind="repair",
        shape="inverse",
        report=(
            "Unit direction vectors point in the exact opposite direction of the input vector, and "
            "fixing only that breaks both player steering and enemy pursuit."
        ),
        places=[
            [(CORE + "Vec2.cs", code(
                "                return len < 1e-6f ? Zero : new Vec2(X / len, Y / len);\n",
                "                return len < 1e-6f ? Zero : new Vec2(-X / len, -Y / len);\n",
                "Vec2.Normalized",
            ))],
            [(CORE + "Vec2.cs", code(
                "        public static Vec2 operator *(Vec2 a, float s) => new Vec2(a.X * s, a.Y * s);\n",
                "        public static Vec2 operator *(Vec2 a, float s) => new Vec2(-a.X * s, -a.Y * s);\n",
                "Vec2.Multiply",
            ))],
        ],
        expected_hidden_targets=[
            "Vec2DistanceIsSymmetricAndExact",
        ],
    ),
    BenchV9Task(
        id="b9-m23-09",
        suite="multi-2-3",
        game="coin-arena",
        task_kind="repair",
        shape="cascade",
        report=(
            "The live arena scene does not match design settings: the score needed to win is wrong "
            "and the player object's on-screen position does not follow movement updates."
        ),
        places=[
            [("Assets/Scenes/Main.unity", asset(
                "  targetScore: 3\n",
                "  targetScore: 9\n",
            ))],
            [("Assets/Scripts/AssetConfigLoader.cs", code(
                "                TargetScore = gm.TargetScore,\n",
                "                TargetScore = 99,\n",
                "AssetConfigLoader.Build",
            ))],
            [("Assets/Scripts/GameManager.cs", code(
                "            Player.transform.position = ToVector3(Simulation.Player.Position);\n",
                "",
                "GameManager.SyncViews",
            ))],
        ],
        expected_hidden_targets=[
            "LoaderMapsAllPlayerAndEnemyFields",
            "PlayMode_SyncViewsUpdatesPlayerCoinsAndDeadEnemies",
        ],
    ),
    BenchV9Task(
        id="b9-m23-10",
        suite="multi-2-3",
        game="coin-arena",
        task_kind="repair",
        shape="cascade",
        report=(
            "Combat timing and defeat state are broken: player attack cooldown is mismanaged and "
            "a live player is immediately treated as having lost."
        ),
        places=[
            [(CORE + "GameSimulation.cs", code(
                "                    Player.CooldownRemaining = Player.Cooldown;\n",
                "",
                "GameSimulation.PlayerAttack",
            ))],
            [(CORE + "GameSimulation.cs", code(
                "            if (Player.CooldownRemaining > 0f)\n"
                "            {\n"
                "                Player.CooldownRemaining -= Dt;\n"
                "            }\n",
                "",
                "GameSimulation.TickCooldowns",
            ))],
            [(CORE + "WinRules.cs", code(
                "        public static bool IsLost(HealthModel player) => player.IsDead;\n",
                "        public static bool IsLost(HealthModel player) => !player.IsDead;\n",
                "WinRules.IsLost",
            ))],
        ],
        expected_hidden_targets=[
            "PlayerAttackSingleTargetAndCooldownEnforced",
            "PlayerLosesWhenKilled",
            "ReachingTargetWinsAndNotBefore",
        ],
    ),
]


# ===========================================================================
# SUITE C — stress-10 (5 tasks: 2 Coin Arena + 3 RedRunner, 10 faults each)
# ===========================================================================

STRESS_10_TASKS: list[BenchV9Task] = [
    BenchV9Task(
        id="b9-x10-01",
        suite="stress-10",
        game="coin-arena",
        task_kind="repair",
        shape="independent",
        report=(
            "Ten separate issues are present in this arena build:\n"
            "1. The player moves much slower than the designed speed.\n"
            "2. The player's attack reach is far too short.\n"
            "3. Enemies do not chase the player at the configured speed.\n"
            "4. The scene requires the wrong target score to win.\n"
            "5. The player starts with unexpected extra armor reducing enemy hits.\n"
            "6. Coins sitting right on the contact boundary are not picked up.\n"
            "7. One player swing hits multiple enemies instead of one.\n"
            "8. After attacking once, the player's attack cooldown never ticks down.\n"
            "9. Distances between arena positions are reported at 1.5x their true length.\n"
            "10. Collected coins remain visible in the live scene."
        ),
        places=[
            [("Assets/Prefabs/Player.prefab", asset("  speed: 5\n", "  speed: 2\n"))],
            [("Assets/Prefabs/Player.prefab", asset("  attackRange: 1.5\n", "  attackRange: 0.1\n"))],
            [("Assets/Prefabs/Enemy.prefab", asset("  speed: 2\n", "  speed: 0\n"))],
            [("Assets/Scenes/Main.unity", asset("  targetScore: 3\n", "  targetScore: 7\n"))],
            [("Assets/Scripts/AssetConfigLoader.cs", code(
                "                PlayerArmor = playerHealth.Armor,\n",
                "                PlayerArmor = 2,\n",
                "AssetConfigLoader.Build",
            ))],
            [(CORE + "CollisionRules.cs", code(
                "return Vec2.Distance(a, b) <= radiusA + radiusB;",
                "return Vec2.Distance(a, b) < radiusA + radiusB;",
                "CollisionRules.Overlaps",
            ))],
            [(CORE + "GameSimulation.cs", code(
                "                    Log.Add($\"tick {Tick}: Player hit {enemy.Name} (hp {enemy.Health.Current})\");\n"
                "                    break;\n",
                "                    Log.Add($\"tick {Tick}: Player hit {enemy.Name} (hp {enemy.Health.Current})\");\n",
                "GameSimulation.PlayerAttack",
            ))],
            [(CORE + "GameSimulation.cs", code(
                "            if (Player.CooldownRemaining > 0f)\n"
                "            {\n"
                "                Player.CooldownRemaining -= Dt;\n"
                "            }\n",
                "",
                "GameSimulation.TickCooldowns",
            ))],
            [(CORE + "Vec2.cs", code(
                "        public static float Distance(Vec2 a, Vec2 b) => (a - b).Length;\n",
                "        public static float Distance(Vec2 a, Vec2 b) => (a - b).Length * 1.5f;\n",
                "Vec2.Distance",
            ))],
            [("Assets/Scripts/GameManager.cs", code(
                "                coinViews[i].SetActive(Simulation.Coins[i].Active);\n",
                "",
                "GameManager.SyncViews",
            ))],
        ],
        expected_hidden_targets=[
            "LoaderMapsAllPlayerAndEnemyFields",
            "PlayerMovesAtConfiguredSpeed",
            "PlayerDiagonalMovementIsNormalized",
            "PlayerAttackKillsEnemy",
            "PlayerAttackSingleTargetAndCooldownEnforced",
            "EnemyMovesTowardPlayerAlongBothAxes",
            "Vec2DistanceIsSymmetricAndExact",
            "CoinOnContactBoundaryIsCollected",
            "PlayMode_SyncViewsUpdatesPlayerCoinsAndDeadEnemies",
        ],
        fault_to_targets={
            "f01_player_speed": ["PlayerMovesAtConfiguredSpeed", "LoaderMapsAllPlayerAndEnemyFields"],
            "f02_player_range": ["PlayerAttackKillsEnemy", "LoaderMapsAllPlayerAndEnemyFields"],
            "f03_enemy_speed": ["EnemyMovesTowardPlayerAlongBothAxes", "LoaderMapsAllPlayerAndEnemyFields"],
            "f04_target_score": ["LoaderMapsAllPlayerAndEnemyFields"],
            "f05_player_armor": ["LoaderMapsAllPlayerAndEnemyFields"],
            "f06_boundary_overlap": ["CoinOnContactBoundaryIsCollected"],
            "f07_single_target": ["PlayerAttackSingleTargetAndCooldownEnforced"],
            "f08_player_cooldown": ["PlayerAttackSingleTargetAndCooldownEnforced"],
            "f09_vec2_distance": ["Vec2DistanceIsSymmetricAndExact"],
            "f10_coin_view_sync": ["PlayMode_SyncViewsUpdatesPlayerCoinsAndDeadEnemies"],
        },
    ),
    BenchV9Task(
        id="b9-x10-02",
        suite="stress-10",
        game="coin-arena",
        task_kind="repair",
        shape="mixed",
        report=(
            "Multiple gameplay, configuration, and scene-sync defects affect this arena build: "
            "coins give zero points, direction normalization and vector scaling are both inverted, "
            "enemy attack damage, player attack cooldown, and loaded max-health values are off, "
            "reaching the exact target score does not win, and live scene views fail to update "
            "player position or hide defeated enemies."
        ),
        places=[
            # Coupled pair 1 (closed): coin value in loader + prefab
            [("Assets/Scripts/AssetConfigLoader.cs", code(
                "                CoinValue = gm.CoinPrefab.Value,\n",
                "                CoinValue = 0,\n",
                "AssetConfigLoader.Build",
            ))],
            [("Assets/Prefabs/Coin.prefab", asset("  value: 1\n", "  value: 0\n"))],
            # Coupled pair 2 (inverse): Vec2.Normalized + Vec2.Multiply
            [(CORE + "Vec2.cs", code(
                "                return len < 1e-6f ? Zero : new Vec2(X / len, Y / len);\n",
                "                return len < 1e-6f ? Zero : new Vec2(-X / len, -Y / len);\n",
                "Vec2.Normalized",
            ))],
            [(CORE + "Vec2.cs", code(
                "        public static Vec2 operator *(Vec2 a, float s) => new Vec2(a.X * s, a.Y * s);\n",
                "        public static Vec2 operator *(Vec2 a, float s) => new Vec2(-a.X * s, -a.Y * s);\n",
                "Vec2.Multiply",
            ))],
            # 6 independent faults
            [("Assets/Prefabs/Enemy.prefab", asset("  attack: 5\n", "  attack: 1\n"))],
            [("Assets/Prefabs/Player.prefab", asset("  attackCooldown: 0.5\n", "  attackCooldown: 5\n"))],
            [("Assets/Scripts/GameManager.cs", code(
                "            Player.transform.position = ToVector3(Simulation.Player.Position);\n",
                "",
                "GameManager.SyncViews",
            ))],
            [("Assets/Scripts/GameManager.cs", code(
                "                enemyViews[i].SetActive(!Simulation.Enemies[i].Health.IsDead);\n",
                "",
                "GameManager.SyncViews",
            ))],
            [(CORE + "WinRules.cs", code(
                "        public static bool IsWon(int score, int targetScore) => score >= targetScore;\n",
                "        public static bool IsWon(int score, int targetScore) => score > targetScore;\n",
                "WinRules.IsWon",
            ))],
            [("Assets/Scripts/Health.cs", code(
                "        public int MaxHp => maxHp;\n",
                "        public int MaxHp => maxHp / 2;\n",
                "Health.MaxHp",
            ))],
        ],
        expected_hidden_targets=[
            "ConfigMatchesDesignSpec",
            "TwoCoinsGiveTwoPoints",
            "Vec2DistanceIsSymmetricAndExact",
            "LoaderMapsAllPlayerAndEnemyFields",
            "ReachingTargetWinsAndNotBefore",
            "PlayMode_SyncViewsUpdatesPlayerCoinsAndDeadEnemies",
        ],
        fault_to_targets={
            "f01_loader_coin_value": ["ConfigMatchesDesignSpec", "TwoCoinsGiveTwoPoints"],
            "f02_prefab_coin_value": ["ConfigMatchesDesignSpec", "TwoCoinsGiveTwoPoints"],
            "f03_vec2_normalized": ["Vec2DistanceIsSymmetricAndExact"],
            "f04_vec2_multiply": ["PlayerDiagonalMovementIsNormalized", "PlayerMovesAtConfiguredSpeed"],
            "f05_enemy_attack_prefab": ["ConfigMatchesDesignSpec"],
            "f06_player_cooldown_prefab": ["LoaderMapsAllPlayerAndEnemyFields", "PlayerAttackSingleTargetAndCooldownEnforced"],
            "f07_player_view_sync": ["PlayMode_SyncViewsUpdatesPlayerCoinsAndDeadEnemies"],
            "f08_enemy_view_sync": ["PlayMode_SyncViewsUpdatesPlayerCoinsAndDeadEnemies"],
            "f09_win_boundary": ["ReachingTargetWinsAndNotBefore"],
            "f10_health_maxhp_prop": ["ConfigMatchesDesignSpec", "LoaderMapsAllPlayerAndEnemyFields"],
        },
    ),
    BenchV9Task(
        id="b9-x10-03",
        suite="stress-10",
        game="redrunner",
        task_kind="repair",
        shape="independent",
        report=(
            "Ten separate UI, camera, audio, and visual-tracking bugs are present in this build:\n"
            "1. The camera never follows the runner horizontally.\n"
            "2. The coin counter on the display stays frozen when coins are collected.\n"
            "3. The high-score display drops to the latest run's score instead of keeping the best.\n"
            "4. The live distance text forgets to reset its new-record flag on game reset.\n"
            "5. Open screens invert their interactable state so buttons cannot be clicked.\n"
            "6. Pressing Pause opens the menu without stopping the game.\n"
            "7. Pressing Resume closes the pause menu without resuming gameplay.\n"
            "8. The sound toggle button displays the muted and unmuted icons backwards.\n"
            "9. Audio playback clears sound clips instead of assigning them.\n"
            "10. Mace enemy eyes fail to detect and track the nearby runner."
        ),
        places=[
            [(RR + "Utilities/CameraController.cs", code(
                "\t\t\t\tcameraPosition.x = targetPosition.x;\n",
                "\t\t\t\tcameraPosition.x = m_MinX;\n",
                "CameraController.Follow",
            ))],
            [(RR + "UI/UICoinText.cs", code(
                "            GameManager.Singleton.m_Coin.AddEventAndFire(UpdateCoinsText, this);\n",
                "",
                "UICoinText.Start",
            ))],
            [(RR + "UI/UIHighScoreText.cs", code(
                "\t\t\ttext = highScore.ToLength ();\n",
                "\t\t\ttext = lastScore.ToLength ();\n",
                "UIHighScoreText.GameManager_OnScoreChanged",
            ))],
            [(RR + "UI/UIScoreText.cs", code(
                "\t\t\tm_Collected = false;\n",
                "\t\t\tm_Collected = true;\n",
                "UIScoreText.GameManager_OnReset",
            ))],
            [(RR + "UI/UIScreen/UIScreen.cs", code(
                "            m_CanvasGroup.interactable = open;\n",
                "            m_CanvasGroup.interactable = !open;\n",
                "UIScreen.UpdateScreenStatus",
            ))],
            [(RR + "UI/UIScreen/InGameScreen.cs", code(
                "                GameManager.Singleton.StopGame();\n",
                "",
                "InGameScreen.Start",
            ))],
            [(RR + "UI/UIScreen/PauseScreen.cs", code(
                "                GameManager.Singleton.StartGame();\n",
                "",
                "PauseScreen.Start",
            ))],
            [(RR + "UI/UISoundButton.cs", code(
                "\t\t\timage.sprite = active ? m_DefaultSprite : m_DisabledSoundSprite;\n",
                "\t\t\timage.sprite = active ? m_DisabledSoundSprite : m_DefaultSprite;\n",
                "UISoundButton.GameManager_OnAudioEnabled",
            ))],
            [(RR + "AudioManager.cs", code(
                "\t\t\taudio.clip = clip;\n",
                "\t\t\taudio.clip = null;\n",
                "AudioManager.PlaySoundOn",
            ))],
            [(RR + "Enemies/Eye.cs", code(
                'LayerMask.GetMask ( "Characters" )',
                'LayerMask.GetMask ( "Ground" )',
                "Eye.Update",
            ))],
        ],
        expected_hidden_targets=[
            "Camera_FollowsAndBroadcastsDelta",
            "HudCoinText_FormatsMultipleCoinUpdates",
            "HudHighScoreText_PreservesPeakAcrossRuns",
            "HudScoreText_ResetsCollectedFlagOnReset",
            "Screen_ClosedAndOpenedCanvasGroupMatch",
            "PauseAndResume_PreserveScoreAndStopMotion",
            "SoundToggle_UpdatesVolumeAndSpriteState",
            "AudioManager_AssignsDistinctEffectClips",
            "EnemyEye_MovesPupilTowardRunnerDirection",
        ],
        fault_to_targets={
            "f01_camera": ["Camera_FollowsAndBroadcastsDelta"],
            "f02_coin_hud": ["HudCoinText_FormatsMultipleCoinUpdates"],
            "f03_highscore_hud": ["HudHighScoreText_PreservesPeakAcrossRuns"],
            "f04_score_reset": ["HudScoreText_ResetsCollectedFlagOnReset"],
            "f05_screen_interactable": ["Screen_ClosedAndOpenedCanvasGroupMatch"],
            "f06_pause_stop": ["PauseAndResume_PreserveScoreAndStopMotion"],
            "f07_resume_start": ["PauseAndResume_PreserveScoreAndStopMotion"],
            "f08_sound_sprite": ["SoundToggle_UpdatesVolumeAndSpriteState"],
            "f09_audio_clip": ["AudioManager_AssignsDistinctEffectClips"],
            "f10_eye_layer": ["EnemyEye_MovesPupilTowardRunnerDirection"],
        },
    ),
    BenchV9Task(
        id="b9-x10-04",
        suite="stress-10",
        game="redrunner",
        task_kind="repair",
        shape="independent",
        report=(
            "Ten independent code and asset bugs affect this build (across physics, hazards, "
            "collectables, HUD, audio, camera, and terrain):\n"
            "1. The runner cannot jump from flat ground because ground detection fails.\n"
            "2. Water hazards do not kill the runner on contact.\n"
            "3. Background layers fail to zero their horizontal offsets on reset.\n"
            "4. The on-screen distance score stays stuck at 0m.\n"
            "5. Coin pickup audio never assigns its sound clip.\n"
            "6. A mace hazard in one middle block is inactive.\n"
            "7. A coin in an early middle block cannot be collected on trigger contact.\n"
            "8. A spike hazard in another middle block is inactive.\n"
            "9. The main camera minimum horizontal clamp in the scene blocks camera movement.\n"
            "10. The water splash audio clip reference is missing in the scene."
        ),
        places=[
            # 5 Code faults (disjoint from mf-rr-10 & exam-v7)
            [(RR + "Utilities/GroundCheck.cs", code(
                "\t\t\tbool grounded = grounded1 || grounded2 || grounded3;\n",
                "\t\t\tbool grounded = false;\n",
                "GroundCheck.Update",
            ))],
            [(RR + "Enemies/Water.cs", code(
                "\t\t\ttarget.Die ();\n",
                "",
                "Water.Kill",
            ))],
            [(RR + "TerrainGeneration/BackgroundLayer.cs", code(
                "\t\t\tCurrentX = 0f;\n",
                "\t\t\tCurrentX = 10f;\n",
                "BackgroundLayer.Reset",
            ))],
            [(RR + "UI/UIScoreText.cs", code(
                "\t\t\ttext = newScore.ToLength ();\n",
                '\t\t\ttext = "0m";\n',
                "UIScoreText.GameManager_OnScoreChanged",
            ))],
            [(RR + "AudioManager.cs", code(
                "\t\t\tPlaySoundOn (m_CoinAudioSource, m_CoinSound);\n",
                "",
                "AudioManager.PlayCoinSound",
            ))],
            # 5 Asset faults (disjoint from mf-rr-10 & exam-v7)
            [(rt.BLOCKS + "Middle_15.prefab", rt.set_active("Enemies/Mace", 0, False))],
            [(rt.BLOCKS + "Middle_1.prefab", rt.field_of("Collectables/Coin", 0, "m_UseOnTriggerEnter2D", "0"))],
            [(rt.BLOCKS + "Middle_4.prefab", rt.set_active("Enemies/Spike", 0, False))],
            [(rt.PLAY, rt.field_of("Utilities/CameraController", 0, "m_MinX", "9999"))],
            [(rt.PLAY, rt.field_of("AudioManager", 0, "m_WaterSplashSound", "{fileID: 0}"))],
        ],
        expected_hidden_targets=[
            "Jump_ReachesDesignHeight",
            'BlockHazards_KillOnContact("Start")',
            "TerrainSettings_AndBackgroundAdvance",
            "HudScoreText_ResetsCollectedFlagOnReset",
            "AudioManager_AssignsDistinctEffectClips",
            'BlockHazards_KillOnContact("Middle_15")',
            'BlockCoins_CollectedOnce("Middle_1")',
            'BlockHazards_KillOnContact("Middle_4")',
            "Camera_FollowsAndBroadcastsDelta",
        ],
        fault_to_targets={
            "f01_groundcheck": ["Jump_ReachesDesignHeight"],
            "f02_water_kill": ['BlockHazards_KillOnContact("Start")'],
            "f03_bg_reset": ["TerrainSettings_AndBackgroundAdvance"],
            "f04_score_hud": ["HudScoreText_ResetsCollectedFlagOnReset"],
            "f05_coin_audio": ["AudioManager_AssignsDistinctEffectClips"],
            "f06_middle15_mace": ['BlockHazards_KillOnContact("Middle_15")'],
            "f07_middle1_coin": ['BlockCoins_CollectedOnce("Middle_1")'],
            "f08_middle4_spike": ['BlockHazards_KillOnContact("Middle_4")'],
            "f09_camera_minx": ["Camera_FollowsAndBroadcastsDelta"],
            "f10_water_clip_ref": ["AudioManager_AssignsDistinctEffectClips"],
        },
    ),
    BenchV9Task(
        id="b9-x10-05",
        suite="stress-10",
        game="redrunner",
        task_kind="repair",
        shape="mixed",
        report=(
            "A release regression broke multiple systems across camera, UI, audio, enemies, and "
            "level prefabs: the camera will not follow the runner, the coin display stays stuck at "
            "zero, open screens fail to block clicks, resuming from pause fails to restart the run, "
            "the sound button icon stops responding to mute toggles, enemy eyes stop moving their "
            "pupils toward the runner, a mace in one block is inactive, and a saw in another block "
            "passes harmlessly through the runner."
        ),
        places=[
            # Coupled pair 1 (closed, C# + Scene): Camera follow + scene speed
            [(RR + "Utilities/CameraController.cs", code(
                "\t\t\t\tcameraPosition.x = targetPosition.x;\n",
                "\t\t\t\tcameraPosition.x = m_MinX;\n",
                "CameraController.Follow",
            ))],
            [(rt.PLAY, rt.field_of("Utilities/CameraController", 0, "m_Speed", "0"))],
            # Coupled pair 2 (closed, UI): UICoinText subscription + format
            [(RR + "UI/UICoinText.cs", code(
                "            GameManager.Singleton.m_Coin.AddEventAndFire(UpdateCoinsText, this);\n",
                "",
                "UICoinText.Start",
            ))],
            [(RR + "UI/UICoinText.cs", code(
                "            text = string.Format(m_CoinTextFormat, newCoinValue);\n",
                '            text = "x 0";\n',
                "UICoinText.UpdateCoinsText",
            ))],
            # 6 independent faults
            [(rt.BLOCKS + "Middle_15.prefab", rt.set_active("Enemies/Mace", 1, False))],
            [(rt.BLOCKS + "Middle_4.prefab", rt.collider_field("Enemies/Saw", 0, "m_IsTrigger", "1"))],
            [(RR + "UI/UIScreen/UIScreen.cs", code(
                "            m_CanvasGroup.blocksRaycasts = open;\n",
                "            m_CanvasGroup.blocksRaycasts = false;\n",
                "UIScreen.UpdateScreenStatus",
            ))],
            [(RR + "UI/UIScreen/PauseScreen.cs", code(
                "                GameManager.Singleton.StartGame();\n",
                "",
                "PauseScreen.Start",
            ))],
            [(RR + "UI/UISoundButton.cs", code(
                "\t\t\tGameManager.OnAudioEnabled += GameManager_OnAudioEnabled;\n",
                "",
                "UISoundButton.Awake",
            ))],
            [(RR + "Enemies/Eye.cs", code(
                "\t\t\t\tm_Pupil.position = Vector3.MoveTowards ( m_Pupil.position, m_PupilDestination, speed );\n",
                "\t\t\t\tm_Pupil.position = transform.position;\n",
                "Eye.SetupPupil",
            ))],
        ],
        expected_hidden_targets=[
            "Camera_FollowsAndBroadcastsDelta",
            "HudCoinText_FormatsMultipleCoinUpdates",
            'BlockHazards_KillOnContact("Middle_15")',
            'BlockHazards_KillOnContact("Middle_4")',
            "Screen_ClosedAndOpenedCanvasGroupMatch",
            "PauseAndResume_PreserveScoreAndStopMotion",
            "SoundToggle_UpdatesVolumeAndSpriteState",
            "EnemyEye_MovesPupilTowardRunnerDirection",
        ],
        fault_to_targets={
            "f01_camera_code": ["Camera_FollowsAndBroadcastsDelta"],
            "f02_camera_speed": ["Camera_FollowsAndBroadcastsDelta"],
            "f03_coin_sub": ["HudCoinText_FormatsMultipleCoinUpdates"],
            "f04_coin_fmt": ["HudCoinText_FormatsMultipleCoinUpdates"],
            "f05_middle15_mace1": ['BlockHazards_KillOnContact("Middle_15")'],
            "f06_middle4_saw0": ['BlockHazards_KillOnContact("Middle_4")'],
            "f07_screen_raycast": ["Screen_ClosedAndOpenedCanvasGroupMatch"],
            "f08_pause_resume": ["PauseAndResume_PreserveScoreAndStopMotion"],
            "f09_sound_sub": ["SoundToggle_UpdatesVolumeAndSpriteState"],
            "f10_eye_pupil": ["EnemyEye_MovesPupilTowardRunnerDirection"],
        },
    ),
]


ALL_TASKS: list[BenchV9Task] = SINGLE_1_TASKS + MULTI_2_3_TASKS + STRESS_10_TASKS
SUITES: dict[str, list[BenchV9Task]] = {
    "single-1": SINGLE_1_TASKS,
    "multi-2-3": MULTI_2_3_TASKS,
    "stress-10": STRESS_10_TASKS,
}
