# Exam set of v7: 78 faults

The sealed set on which original Leaf, A2, A2+ and v7 were compared once each (2026-12-23 to 2026-12-25). Results:
`docs/reports/v7-ket-qua-2026-12-25.md`.

**It is no longer unseen.** It was opened on 2026-12-25 and its faults have been read since, so a later version may only
report development numbers on it. The table and the `tests/` and `solution/` folders give the answers away; an agent under
test never sees them.

- `redrunner/`: 60 faults (40 code, 20 scene or prefab) in the base project `games/redrunner`.
- `coin-arena-headless/`: 18 code faults, each with its own full project.

## How it was made

The faults were drawn by script with a fixed seed (20261224) from single-place changes that no earlier set used. A fault was
kept when it compiles and at least one visible and one hidden test fail in two separate gradings. The bug reports were written
by a separate agent that had not seen the design of v7: symptoms only, no file, class or field name. Task names say nothing
about the fault. The reference fix of all 18 Coin Arena faults was also checked in the real Unity verifier.

## Hashes

`SEAL.txt` holds the hashes taken before the first run. For the repository one thing was changed: `workspace.json` of the 60
RedRunner tasks named the base project by an absolute path and now says `games/redrunner`. So the RedRunner hash of `SEAL.txt`
does not match this copy; the Coin Arena hash does. `HASHES.json` has the hash of every task as it is here. (`sealed_folder_sha256` covers a private folder of build records, not in the repository.)

## Running it

Point `FROGNANO_LOCAL_TASKS` at one of the two folders and list the tasks under `task_ids` in a copy of
`configs/v7-heldout.yaml`. For Coin Arena set `open_scene: Assets/Scenes/Main.unity`. Arms: `--conditions F4 --loop-arm rescue`
with `scripts/run_matrix.py`.

## The faults

`ror`: comparison operator, `aor`: arithmetic operator, `lor`: `&&` or `||`, `negate`: condition negated, `delete`: statement removed, `const`: number
changed, `bool`: true/false swapped; the others change one value in a scene or prefab.

| Task | Kind | Operator | Place | Target tests |
|---|---|---|---|---|
| `ex-rr-01` | asset | deactivate | `Middle_10.prefab > Saw 512 With Circle.m_IsActive` | 1 |
| `ex-rr-02` | code | aor | `TerrainGenerator.cs:216` | 1 |
| `ex-rr-03` | asset | trigger | `Middle_11.prefab > Saw with circle (6).m_IsTrigger` | 1 |
| `ex-rr-04` | code | const | `TerrainGenerator.cs:103` | 1 |
| `ex-rr-05` | code | ror | `PathFollower.cs:87` | 19 |
| `ex-rr-06` | asset | flip | `Middle_13.prefab > Coin (73).m_UseOnTriggerEnter2D` | 1 |
| `ex-rr-07` | code | delete | `TerrainGenerator.cs:106` | 1 |
| `ex-rr-08` | code | const | `TerrainGenerator.cs:82` | 52 |
| `ex-rr-09` | asset | deactivate | `Middle_5.prefab > Saw Semicircular Left.m_IsActive` | 1 |
| `ex-rr-10` | code | ror | `Mace.cs:54` | 1 |
| `ex-rr-11` | code | delete | `CoinRigidbody2D.cs:26` | 1 |
| `ex-rr-12` | code | delete | `Coin.cs:54` | 16 |
| `ex-rr-13` | code | negate | `Spike.cs:31` | 7 |
| `ex-rr-14` | code | delete | `TerrainGenerator.cs:144` | 5 |
| `ex-rr-15` | code | ror | `PathFollower.cs:62` | 51 |
| `ex-rr-16` | code | negate | `Property.cs:106` | 2 |
| `ex-rr-17` | code | ror | `GameManager.cs:98` | 52 |
| `ex-rr-18` | asset | trigger | `Middle_1.prefab > Coin (6).m_IsTrigger` | 1 |
| `ex-rr-19` | asset | disable | `Middle_9.prefab > Water (16).m_Enabled` | 1 |
| `ex-rr-20` | code | negate | `Chest.cs:151` | 4 |
| `ex-rr-21` | asset | trigger | `Middle_12.prefab > Saw 512 With Circle (1).m_IsTrigger` | 1 |
| `ex-rr-22` | asset | trigger | `Coin Rigidbody2D.prefab > Coin Rigidbody2D.m_IsTrigger` | 1 |
| `ex-rr-23` | code | delete | `TerrainGenerator.cs:125` | 17 |
| `ex-rr-24` | asset | disable | `Middle_6.prefab > Coin (26).m_Enabled` | 1 |
| `ex-rr-25` | code | ror | `Property.cs:108` | 2 |
| `ex-rr-26` | code | negate | `GameManager.cs:144` | 6 |
| `ex-rr-27` | asset | trigger | `Middle_10.prefab > Saw 512 With Circle.m_IsTrigger` | 1 |
| `ex-rr-28` | code | delete | `GameManager.cs:275` | 1 |
| `ex-rr-29` | code | delete | `PathFollower.cs:66` | 52 |
| `ex-rr-30` | code | ror | `UIManager.cs:52` | 52 |
| `ex-rr-31` | code | ror | `TerrainGenerator.cs:341` | 52 |
| `ex-rr-32` | asset | deactivate | `Middle_7.prefab > Coin (31).m_IsActive` | 1 |
| `ex-rr-33` | code | aor | `PathDefinition.cs:112` | 52 |
| `ex-rr-34` | code | negate | `UIManager.cs:57` | 52 |
| `ex-rr-35` | asset | deactivate | `Middle_8.prefab > Saw Semicircular (11).m_IsActive` | 1 |
| `ex-rr-36` | asset | flip | `Middle_6.prefab > Coin (23).m_UseOnTriggerEnter2D` | 1 |
| `ex-rr-37` | asset | flip | `Middle_11.prefab > Middle_11.m_Probability` | 2 |
| `ex-rr-38` | code | delete | `GameManager.cs:240` | 2 |
| `ex-rr-39` | code | delete | `GameManager.cs:270` | 47 |
| `ex-rr-40` | code | negate | `Spike.cs:27` | 7 |
| `ex-rr-41` | code | ror | `TerrainGenerator.cs:185` | 52 |
| `ex-rr-42` | code | bool | `UIManager.cs:155` | 1 |
| `ex-rr-43` | code | negate | `GameManager.cs:166` | 2 |
| `ex-rr-44` | asset | flip | `Middle_8.prefab > Coin (35).m_UseOnTriggerEnter2D` | 1 |
| `ex-rr-45` | code | ror | `TerrainGenerator.cs:233` | 52 |
| `ex-rr-46` | code | negate | `Saw.cs:36` | 52 |
| `ex-rr-47` | code | delete | `Chest.cs:181` | 1 |
| `ex-rr-48` | asset | flip | `Middle_5.prefab > Middle_5.m_Probability` | 1 |
| `ex-rr-49` | asset | disable | `Middle_9.prefab > Water (13).m_Enabled` | 1 |
| `ex-rr-50` | asset | trigger | `Middle_10.prefab > Coin (52).m_IsTrigger` | 1 |
| `ex-rr-51` | code | delete | `GameManager.cs:180` | 52 |
| `ex-rr-52` | code | ror | `GameManager.cs:172` | 2 |
| `ex-rr-53` | code | delete | `TerrainGenerator.cs:81` | 52 |
| `ex-rr-54` | code | delete | `Chest.cs:153` | 4 |
| `ex-rr-55` | code | delete | `GameManager.cs:178` | 2 |
| `ex-rr-56` | code | delete | `GameManager.cs:212` | 52 |
| `ex-rr-57` | asset | deactivate | `Middle_2.prefab > Coin (10).m_IsActive` | 1 |
| `ex-rr-58` | asset | scale | `Middle_8.prefab > Middle_8.m_Width` | 1 |
| `ex-rr-59` | code | delete | `UIManager.cs:62` | 52 |
| `ex-rr-60` | code | bool | `TerrainGenerator.cs:45` | 17 |
| `ex-ca-01` | code | negate | `HealthModel.cs:24` | 4 |
| `ex-ca-02` | code | negate | `ScoreModel.cs:11` | 3 |
| `ex-ca-03` | code | negate | `HealthModel.cs:13` | 9 |
| `ex-ca-04` | code | ror | `GameSimulation.cs:75` | 8 |
| `ex-ca-05` | code | ror | `GameSimulation.cs:60` | 8 |
| `ex-ca-06` | code | negate | `GameSimulation.cs:170` | 3 |
| `ex-ca-07` | code | delete | `GameSimulation.cs:105` | 2 |
| `ex-ca-08` | code | lor | `GameSimulation.cs:170` | 2 |
| `ex-ca-09` | code | aor | `Vec2.cs:23` | 7 |
| `ex-ca-10` | code | negate | `GameSimulation.cs:127` | 1 |
| `ex-ca-11` | code | bool | `GameSimulation.cs:24` | 3 |
| `ex-ca-12` | code | delete | `HealthModel.cs:19` | 5 |
| `ex-ca-13` | code | delete | `ScoreModel.cs:16` | 2 |
| `ex-ca-14` | code | ror | `GameSimulation.cs:89` | 7 |
| `ex-ca-15` | code | aor | `Vec2.cs:23` | 6 |
| `ex-ca-16` | code | negate | `GameSimulation.cs:122` | 3 |
| `ex-ca-17` | code | ror | `WinRules.cs:5` | 1 |
| `ex-ca-18` | code | ror | `HealthModel.cs:9` | 4 |
