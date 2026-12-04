# RedRunner hidden tests

These are the hidden PlayMode tests of the RedRunner task set (step 6, phase P2). Agents never
see this folder. Keep it out of any public repository.

- The task builder (P3) copies `Assets/Tests/Hidden` into each task's
  `tests/hidden/Assets/Tests/Hidden`.
- The Unity evaluator (`frognano/unity/evaluator.py`) adds them to the project it grades.
- There is deliberately no `Assets/Tests.meta` here. The base project has one, and the evaluator
  copies this folder over the project.

## Split between visible and hidden

The base project (`games/redrunner/Assets/Tests`) is visible to agents. It holds:

- `TestKit/RedRunnerFixture.cs`, which loads the Play scene in a fixed state and restores
  everything it changed;
- `TestKit/RedRunnerKeypoints.cs`, with the 8 scenarios the visible tests run and the helpers;
- `TestKit/Spec.cs`, with only the general design values (character, Start block, end screen,
  terrain);
- `Visible/`, with 8 tests, each on one block or seed.

`Assets/Tests/Hidden/PlayMode/HiddenKeypointTests.cs` adds what agents must not see:

- 7 more scenarios;
- `HiddenSpec`, with the contents of every block, the chest coin range, the middle block list
  and the hazard samples;
- the full parameter lists.

The hidden assembly has 16 tests and 52 test cases. Only the hidden assembly is run by the
evaluator.

## Keypoints

| Hidden test | Keypoint ids | Rule | Visible test |
|---|---|---|---|
| `Run_StartsAtRunSpeedAndAccelerates` | `run_start_speed`, `run_accelerates`, `run_speed_cap` | a run starts at 4.5, speeds up, never exceeds 9 | same |
| `Run_FacesMoveDirection` | `steer_left`, `face_left`, `steer_right`, `face_right` | the character moves and faces the way it is steered | |
| `Jump_ReachesDesignHeight` | `jump_takeoff`, `jump_height`, `jump_lands` | a jump leaves the ground at once, rises 4.2–5.4, lands | same |
| `Jump_OnlyFromGround` | `no_air_jump` | Jump in the air does nothing | |
| `Fall_BelowLevelKills` | `fall_death` | falling below y = 0 kills | |
| `Death_OpensEndScreenAfterDelay` | `water_kills`, `end_screen`, `end_screen_delay`, `end_screen_stops_run` | the end screen opens 1.5 s (75 ± 5 frames) after death | same |
| `Restart_RestoresRun` | `restart_alive`, `restart_position`, `restart_terrain`, `restart_runs` | restart: alive, at the start, fresh terrain, can run | |
| `Restart_AfterLongRunIsClean` | `restart_alive` (and no error log) | restarting after terrain with maces was removed raises no error | |
| `BlockHazards_KillOnContact(block)` ×16 | `block_contents`, `hazard_collider`, `hazard_kills` | every saw, water, spike and mace of every block kills on contact | Middle_4 |
| `Hazard_HarmlessWithoutContact(sample)` ×4 | `hazard_needs_contact` | a block hazard whose sprite is 0.3 from the character does not kill | |
| `BlockCoins_CollectedOnce(block)` ×15 | `block_contents`, `coin_collect`, `coin_once` | every coin of every block adds exactly one, once | Middle_4 |
| `BlockChest_DropsCoins(block)` ×3 | `block_contents`, `chest_opens`, `chest_coin_count`, `chest_coin_spread` | the block chests drop 4–5 coins; over 6 seeds both 4 and 5 occur | Middle_9, seed 1 |
| `ChestCoins_CanBeCollected` | `chest_opens`, `chest_coin_collect` | coins dropped by a chest can be collected, one each | |
| `Terrain_StaysAhead(seed)` ×3 | `terrain_ahead` | generated terrain reaches at least 60 ahead (measured minimum 94) | seed 1 |
| `Terrain_UsesEveryMiddleBlock` | `terrain_start`, `terrain_variety` | runs begin with Start; seeds 1–5 use all 16 middle blocks | |
| `Score_FollowsFurthestDistance` | `score_distance`, `score_monotonic` | score = furthest x reached; it never goes down | same |

A `setup` keypoint means the scenario could not be set up, for example because the character did
not land on the Start block or a long run made no mace. It still counts as a failure caused by the
project under test.

The standalone prefabs in `Assets/Prefabs/Enemies` and `Assets/Prefabs/Collectables` are not used
by the game: blocks hold flattened copies and reference none of them. The exceptions are
`Coin Rigidbody2D.prefab`, which block chests drop, and `Spike Up.prefab`, which `Middle_4`
refers to. Every scenario therefore works on block copies or on the Play scene, never on an
unused prefab.

## How the scenarios are built

These choices follow `docs/task-test-references.md`, section 5:

- **What is observed:** only public or player-visible state, meaning positions and velocities,
  alive or dead, the coin counter, the score from `GameManager.OnScoreChanged`, open screens and
  existing objects.
- **How the game is driven:** only through CrossPlatformInput and by placing objects.
- **Expected values:** passed in by the tests (`Spec`, `HiddenSpec`), never read from the asset
  under test.
- **Block copies** are placed at (−3000, 50), where the generator builds nothing and a pushed
  character cannot fall below y = 0.
- **Hazards:** each one is tested on a fresh load. The character is placed where it touches no
  other hazard, so the death comes from this hazard only.
- **Windows have slack:** at least 2× the measured latency, or a tolerance on magnitudes.

## Checks done (2026-12-04, Unity 2022.3.62f3, batchmode)

- **Repeatability on the unmodified project:** the 52 hidden cases pass in 20 separate Editor
  runs out of 20 (1,040 of 1,040), about 20 s per run with a warm `Library/`. The 8 visible tests
  pass 20 out of 20 (160 of 160).
- **Physics stepping:** while the run lasts, every frame takes exactly one physics step (221 of
  221 frames).
- **Mutants:** 25 hand-made mutants cover the families A1–A5 and C1–C4. The hidden suite catches
  25 of 25 and the visible suite 13 of 25. Every hidden test catches at least one mutant aimed at
  it. Details are in `phase0/runs/p2-keypoints-2026-12-04`.
- **Through the Unity evaluator:** two check tasks were built on the shared base. For the asset
  fault, the reference solution got 1 and the untouched task 0.

  For the code fault, the first grade of the untouched task also gave 0, but for a wrong reason.
  Any change to a game `.cs` file against the Library seed left every component of that script
  "missing", and a one-line comment was enough to trigger it. The cause was the seed's
  `Library/Bee`. It was fixed on 2026-12-05: seeds are now copied without `Bee`. After the fix the
  untouched task fails exactly its 10 target tests and nothing else.
