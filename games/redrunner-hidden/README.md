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
- `TestKit/RedRunnerKeypoints.cs`, with every scenario except two, and the helpers;
- `TestKit/Spec.cs`, with the design values, the contents of every block, the chest coin range
  and the middle block list;
- `Visible/`, with 14 coarse tests. Each one runs a whole feature over every block or seed, so
  its name says which feature broke but not which block (task set P3, 2026-12-05).

`Assets/Tests/Hidden/PlayMode/HiddenKeypointTests.cs` adds what agents must not see:

- 2 more scenarios: `RunFacesMoveDirection` and `HazardHarmlessWithoutContact`;
- `HiddenSpec`, with the hazard samples;
- one test case per block, seed or sample, so the grade names the exact block that fails.

The hidden assembly has 16 tests and 52 test cases. Only the hidden assembly is run by the
evaluator. Under condition F0 the agent sees only pass or fail of the visible tests, which
reveals the feature but not the block.

## Keypoints

| Hidden test | Keypoint ids | Rule | Visible test (P3) |
|---|---|---|---|
| `Run_StartsAtRunSpeedAndAccelerates` | `run_start_speed`, `run_accelerates`, `run_speed_cap` | a run starts at 4.5, speeds up, never exceeds 9 | same |
| `Run_FacesMoveDirection` | `steer_left`, `face_left`, `steer_right`, `face_right` | the character moves and faces the way it is steered | |
| `Jump_ReachesDesignHeight` | `jump_takeoff`, `jump_height`, `jump_lands` | a jump leaves the ground at once, rises 4.2–5.4, lands | same |
| `Jump_OnlyFromGround` | `no_air_jump` | Jump in the air does nothing | same |
| `Fall_BelowLevelKills` | `fall_death` | falling below y = 0 kills | same |
| `Death_OpensEndScreenAfterDelay` | `water_kills`, `end_screen`, `end_screen_delay`, `end_screen_stops_run` | the end screen opens 1.5 s (75 ± 5 frames) after death | same |
| `Restart_RestoresRun` | `restart_alive`, `restart_position`, `restart_terrain`, `restart_runs` | restart: alive, at the start, fresh terrain, can run | same |
| `Restart_AfterLongRunIsClean` | `restart_alive` (and no error log) | restarting after terrain with maces was removed raises no error | same |
| `BlockHazards_KillOnContact(block)` ×16 | `block_contents`, `hazard_collider`, `hazard_kills` | every saw, water, spike and mace of every block kills on contact | `Hazards_KillOnContact`, all blocks |
| `Hazard_HarmlessWithoutContact(sample)` ×4 | `hazard_needs_contact` | a block hazard whose sprite is 0.3 from the character does not kill | |
| `BlockCoins_CollectedOnce(block)` ×15 | `block_contents`, `coin_collect`, `coin_once` | every coin of every block adds exactly one, once | `Coins_CollectedOnce`, all blocks |
| `BlockChest_DropsCoins(block)` ×3 | `block_contents`, `chest_opens`, `chest_coin_count`, `chest_coin_spread` | the block chests drop 4–5 coins; over 6 seeds both 4 and 5 occur | `Chests_DropCoins`, all chests |
| `ChestCoins_CanBeCollected` | `chest_opens`, `chest_coin_collect` | coins dropped by a chest can be collected, one each | Middle_6 only |
| `Terrain_StaysAhead(seed)` ×3 | `terrain_ahead` | generated terrain reaches at least 60 ahead (measured minimum 94) | all three seeds |
| `Terrain_UsesEveryMiddleBlock` | `terrain_start`, `terrain_variety` | runs begin with Start; seeds 1–5 use all 16 middle blocks | same |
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
- **Hazards are held in place:** for a hazard that is not a spike, the character's gravity is 0
  while the contact is checked, so a trigger that only works when the character falls through it
  is not mistaken for a working hazard.
- **Coins are collected once:** after the first pickup the character leaves the coin and comes
  back, so a second collider or a missing "collected" guard is caught.
- **Block copies** are placed at (−3000, 50), where the generator builds nothing and a pushed
  character cannot fall below y = 0.
- **Hazards:** each one is tested on a fresh load. The character is placed where it touches no
  other hazard, so the death comes from this hazard only.
- **Windows have slack:** at least 2× the measured latency, or a tolerance on magnitudes.

## Checks done in P2 (2026-12-04, Unity 2022.3.62f3, batchmode)

These checks ran on the P2 suite, when the visible part had 8 tests. The P3 suite is checked in
the last section.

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

## Task set P3 (2026-12-05)

`scripts/redrunner_tasks.py` builds the 42 tasks in `tasks/redrunner` (12 dev, 30 test) from
this suite and grades them through the gate of `docs/task-test-references.md`. On the frozen
suite (`Assets/Tests` sha256 `795bb3d0…`, this folder `a2f49d75…`), all 42 tasks pass the gate.
The unmodified project passes 20 of 20 runs (1,040 of 1,040 hidden cases, 280 of 280 visible).

Known limits:

- A collider that a task removed can be re-added at any size and still pass: the touch points
  come from the collider under test.
- `Terrain_UsesEveryMiddleBlock` looks at the blocks alive at the end of the run. That covers
  every block generated, because `TerrainGenerator.Remove` in the game never removes a block.
