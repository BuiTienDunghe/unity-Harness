# RedRunner: base project for the RedRunner task set

This folder is the clean base Unity project for the RedRunner benchmark tasks (phase P1 of
`docs/task-set-v2-proposal.md`). It holds source only: no `Library/`, no tests, no IDE files.
Tasks, mutations and hidden tests come in later phases.

| | |
|---|---|
| Upstream | https://github.com/BayatGames/RedRunner, commit `4e067930c9b5edd6a23933e6639d02e10fe98aca` (2021-03-19, "Feature add for volume slider") |
| Exported from | local repository `C:\Users\dungbt06\unity-harness\redrunner`, branch `unity-2022.3`, commit `0aff730c770d7f5664e01658d4333da3fec33254` |
| Unity | 2022.3.62f3 |
| Game scene | `Assets/Scenes/Play.unity` (the only scene in Build Settings) |
| Size | 1508 files, 28.5 MiB (upstream: 1488 files, 116.1 MiB) |

The export is the set of files tracked at that commit, copied byte for byte (line endings as
stored), minus `Assets/Tests/` with `Assets/Tests.meta` (dev tests, see below) and
`Logs/Packages-Update.log` (an upstream log file). The upstream `README.md` is kept as
`README.upstream.md`; the upstream `LICENSE` (MIT) is unchanged.

`Assets/Tests/` was added afterwards in this repository (step 6, P2). It holds the keypoint
tests that agents see: `TestKit/` (fixture, keypoint scenarios, design values in `Spec.cs`) and
`Visible/` (8 tests). The hidden tests that use the same scenarios are in `games/redrunner-hidden`.

A batchmode open of this folder with a fresh `Library/` (`-batchmode -nographics -quit`) on
2026-12-04 compiled with 0 errors and 0 import errors (asset refresh 37 s, whole run 59 s) and
changed no file; the generated `Library/`, `Logs/` and `UserSettings/` were deleted afterwards.
Compiler warnings remain (obsolete APIs in `Assets/Editor/ApplySelectedPrefabs.cs`,
`CrossPlatformInput/Scripts/MobileControlRig.cs`, `SaveGameFree/Scripts/SaveGameWeb.cs`).

## What changed from upstream, and why

Earlier phase (porting):

| Commit | Change |
|---|---|
| `91df466` | Removed the unused Ads, Analytics, Purchasing, Package Manager UI and Collab packages. |
| `7b45ce0` | Opened in Unity 2022.3.62f3 (automatic upgrade, no hand edits). |
| `1d20720` | Force Text serialization; every asset re-serialized as YAML so agents and diffs can read it. |
| `8e32d2e` | PlayMode smoke test (`Assets/Tests`, not exported). |
| `cc9dbd8` | Editor-generated sprite atlas data and `SceneTemplateSettings.json`, committed so test runs leave the tree clean. |

Phase P1 (this export):

| Step | Commit | Change | Why |
|---|---|---|---|
| 1 Hygiene | `c1c42cd` | `UnityConnectSettings` `m_Enabled: 0` (the project's cloud-services switch); removed `com.unity.modules.unityanalytics` (nothing used it); Build Settings list `Assets/Scenes/Play.unity` instead of the missing `Gooose.unity`; `runInBackground: 1`; removed `Assets/SaveGameFree/Documentation` (5.3 MB of manuals). | Cloud services off for the project (a `Curl error 42: Callback aborted` line still appears at Editor shutdown; its source was not traced, and no log from before the change exists to compare); a real build scene; PlayMode test runs no longer dirty `ProjectSettings.asset`; smaller project. |
| 2 Licences, size | `e41c6ff` | All 34 audio clips replaced by silent clips of the same container and codec (0.05–0.21 s); Quicksand, Baloo and Unipix fonts replaced by OpenSans copies named `PLACEHOLDER_<OpenSans font>_for_<original>.ttf`; the two blur shaders replaced by minimal shaders of the same name that draw nothing. Every `.meta` (GUID, import settings) kept. | No licence ships for these assets (decision 4). `Sounds/Enemies/Water.wav` alone was 89 MB; audio went from 101.5 MB to 0.6 MB. The menu background is no longer blurred; nothing else is visible to gameplay. |
| 3 Assemblies | `fa70c20` | asmdefs: `RedRunner` (`Assets/Scripts`), `UnityStandardAssets.CrossPlatformInput`, `BayatGames.SaveGameFree` (`Assets/SaveGameFree/Scripts`; the SaveGameFree examples stay in Assembly-CSharp), Editor-only `RedRunner.Editor` and `UnityStandardAssets.CrossPlatformInput.Editor`. Three `Assembly-CSharp` type names in `Play.unity` now name `RedRunner`. | Test assemblies can reference game types directly. With the old type names, the two `UIManager.OpenWindow(UIWindow)` button calls no longer resolved (checked: 2 of 8 persistent calls unresolved before the rename, 0 after). |
| 4 Testability | `ea2fe2d` | Opt-in hooks in `Assets/Scripts/RedRunner/GameManager.cs`: `RealtimeWaits`, `SaveDirectory`, and an `OnDestroy` that clears the static events, the singleton and `timeScale`. See `TESTABILITY.md` for every changed line. | Decision 3: tests must start a run without real-time waits, keep save files out of the user's folder, and load the scene more than once per session. `RealtimeWaits` and `SaveDirectory` are opt-in (defaults keep the original behaviour); the `OnDestroy` reset is always on but only runs when the GameManager is destroyed. No gameplay rule or value changed. |
| 5 Determinism | `3035d31` | PlayMode scenario and save-redirect tests (`Assets/Tests`, not exported). | Checks the recipe in `TESTABILITY.md` (result below). |
|  | `0aff730` | `TESTABILITY.md`: states that the `OnDestroy` reset is always on, records the check. | Documentation only. |

## Licences

| Part | Location | Licence | Status |
|---|---|---|---|
| Game code, scenes, prefabs, animations, sprites, materials, settings | most of `Assets/`, `ProjectSettings/` | MIT, `LICENSE` (c) 2017 Bayat Games; the upstream README credits the graphics to Bayat Games' own "Free Platform Game Assets" | confirmed (repository licence) |
| OpenSans fonts | `Assets/Standard Assets/Fonts/OpenSans/` | Apache-2.0, `License!.txt` in that folder | confirmed |
| Audio, 32 `.wav`, 1 `.mp3`, 1 `.ogg` | `Assets/Sounds/` | none shipped | replaced: silent clips generated by script (same format, channels, sample rate; the Ogg file reuses only the original Vorbis codec headers, no audio) |
| Fonts Quicksand (9 files), Baloo, Unipix | `Assets/Fonts/Quicksand/`, `Assets/Fonts/baloo/`, `Assets/Standard Assets/Fonts/` | none shipped | replaced by copies of the OpenSans fonts (Apache-2.0). `Play.unity` uses the Baloo replacement; the Quicksand and Unipix replacements are referenced by no scene or prefab. |
| Shaders `Unlit/FrostedGlass`, `Unlit/UI_BGBlur` | `Assets/Shaders/` | none shipped | replaced by minimal placeholder shaders written for this project |
| CrossPlatformInput (Unity Standard Assets) | `Assets/Standard Assets/CrossPlatformInput/`, `Assets/Standard Assets/Editor/CrossPlatformInput/` | none shipped | not verified, kept: the character reads its input through it |
| SaveGameFree, incl. `Plugins/FullSerializer.dll`, examples, press kit, web scripts | `Assets/SaveGameFree/` | none shipped (by the same publisher, Bayat Games) | not verified, kept: `GameManager` saves through it |
| Unity packages | `Packages/manifest.json` | Unity package licences | resolved from the Unity registry, not vendored |

## Size

| State | Files | Size |
|---|---|---|
| Upstream `4e06793` | 1488 | 116.1 MiB |
| Before P1 (`cc9dbd8`, Force Text YAML) | 1514 | 128.5 MiB |
| After P1 (`0aff730`, whole repository incl. tests) | 1516 | 28.5 MiB |
| This folder | 1508 | 28.5 MiB |

The largest remaining files are YAML: block prefabs `Assets/Prefabs/Blocks/Middle_*.prefab`
(0.8–1.9 MB each) and `Assets/Scenes/Play.unity` (1.5 MB).

## Determinism check

A PlayMode scenario test (kept in the local repository, not here) follows the recipe in
`TESTABILITY.md`: `Random.InitState(24)` and `Time.timeScale = 1` right before loading `Play`,
`Time.captureDeltaTime = 0.02`, `RealtimeWaits = false`, `SaveDirectory` = a temporary folder,
Rigidbody2D interpolation off on the character, input through CrossPlatformInput's touch
backend (hold right, Jump every 95 frames), 3000 frames. Every 10 frames it records the
character's Rigidbody2D position and velocity, alive, grounded, score, coins, terrain and
background block counts and a hash of `Random.state`. In that run the character reaches x = 358.6,
collects 2 coins, the terrain grows from 2 to 5 blocks, it dies at frame 2643 and the game stops
at frame 2720.

Result: 20 separate batchmode Editor runs (`-runTests -testPlatform PlayMode`) gave 20
identical traces. In every run a second load of the scene in the same session gave the same
trace again, and seed 25 gave a different one (identical across the 20 runs). The sub-step phase
`Time.time - Time.fixedTime` differed in all 20 runs, which is why interpolation is turned off.
Each run took 11.5–12.4 s from Editor start to result (warm `Library/`), of which the test took
about 6.2 s inside Unity (2.3–2.7 s per 3000-frame scenario).

## Known issues inherited from upstream (unchanged)

- `Assets/Scenes/Creation.unity` is a level-layout scene without a `GameManager`; the earlier
  porting phase reported that in play mode `RedCharacter.Update` and `PathFollower.Update` throw
  `NullReferenceException` every frame (not re-run here).
- `TerrainGenerator.Remove` compares `block.x - m_CurrentX > m_DestroyRange`, which is never
  true because `m_CurrentX` is the end of the generated terrain, so blocks are never removed
  (read from the code, not changed).
- `Saw` rotates by a fixed angle per frame, not per second.
- The earlier porting phase reported 5 dangling object references inherited from upstream; they
  were not re-checked here.
- Entering Play mode outside tests still reads and writes
  `%USERPROFILE%\AppData\LocalLow\Bayat Games\Red Runner` (the save hook is opt-in). The
  Editor creates that (empty) folder whenever it opens the project, even without play mode.
