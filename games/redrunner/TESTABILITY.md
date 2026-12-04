# Testability changes to the game code

RedRunner is used as the base project of a benchmark task set whose hidden tests are PlayMode
tests. Three things in the original game made such tests depend on the machine, the wall clock
or earlier runs. This file lists every line of game code changed to address them. All changes
are in one file, `Assets/Scripts/RedRunner/GameManager.cs`, and were made in one commit.
`RealtimeWaits` and `SaveDirectory` are **opt-in**: with their default values the game waits,
reads and writes exactly as before. The `OnDestroy` reset is **always on**, but it runs only when
the live GameManager is destroyed (scene unload or quit), so nothing changes while the game is
played. No gameplay rule or value changed.

| Problem in the original | Hook |
|---|---|
| The start screen opens after 3 s of *real* time (`WaitForSecondsRealtime`), the end screen 1.5 s of real time after death. A test that fixes frame time still sees these happen after a varying number of frames. | `GameManager.RealtimeWaits` (default `true`) |
| `Awake` reads and `OnApplicationQuit` writes save files under `Application.persistentDataPath` (`%USERPROFILE%\AppData\LocalLow\Bayat Games\Red Runner` on Windows), so coins and scores leak between runs and into the user's real folder. | `GameManager.SaveDirectory` (default `null`) |
| The static events `OnReset`, `OnScoreChanged`, `OnAudioEnabled` are never unsubscribed, and `timeScale` (0 after a game over) outlives the scene. A second load of the Play scene in the same play session calls into destroyed objects (`MissingReferenceException` from `UIScoreText`). | `GameManager.OnDestroy` (always on) |

## Changed lines (`Assets/Scripts/RedRunner/GameManager.cs`, line numbers after the change)

| Lines | Change | Why |
|---|---|---|
| 28–36 | New fields `public static bool RealtimeWaits = true;` and `public static string SaveDirectory = null;` with comments. | Switches for the two hooks. Tests set them; the game never does. |
| 107, 109, 115, 117, 123, 125, 131, 133 | In `Awake`, the identifiers `"coin"`, `"audioEnabled"`, `"lastScore"`, `"highScore"` passed to `SaveGame.Exists` / `SaveGame.Load` become `SaveKey("coin")` and so on. | Reads go to `SaveDirectory` when it is set. |
| 166–169 | In `DeathCrt`, `yield return new WaitForSecondsRealtime(1.5f);` becomes `if (RealtimeWaits) <same> else yield return new WaitForSeconds(1.5f);`. | With the hook off, the end screen opens 1.5 s of *game* time after death: 75 frames at a 0.02 s frame time, the same on every machine. |
| 208–211 | In `Load`, `yield return new WaitForSecondsRealtime(3f);` becomes `if (RealtimeWaits) <same> else yield return null;`. | With the hook off, the start screen opens one frame after `GameManager.Start`. One frame (not zero) because `UIManager.Start` opens the loading screen and may run after `GameManager.Start`. |
| 221–223 | In `OnApplicationQuit`, the identifiers passed to `SaveGame.Save` become `SaveKey(...)`. | Writes go to `SaveDirectory` when it is set. |
| 226–230 | New method `static string SaveKey(string key)`: returns `key` when `SaveDirectory` is empty, otherwise `Path.Combine(SaveDirectory, key)`. | SaveGameFree treats a rooted identifier as a file path, so no change to SaveGameFree is needed. |
| 232–245 | New `void OnDestroy()`: when the destroyed object is the live singleton (`m_Singleton == this`), set `m_Singleton = null`, `OnReset = null`, `OnScoreChanged = null`, `OnAudioEnabled = null` and `Time.timeScale = 1f`. | Static state starts clean for the next load of the scene. Duplicates destroyed in `Awake` do not take this path, so they cannot wipe the live instance's events. |

The other singletons need no change: `UIManager`, `AudioManager` and `CameraController` either
overwrite their static field in `Awake` or test it with Unity's `== null`, which is true for a
destroyed object, and `TerrainGenerator` already clears its field in `OnDestroy`. The only other
static subscriber, `Mace`, unsubscribes in its own `OnDestroy`.

## What a test does itself (no game code needed)

- **Randomness:** call `Random.InitState(seed)` immediately before loading the scene. Terrain
  generation (`TerrainGenerator.Generate`) draws from `UnityEngine.Random` on every `Update`,
  even while `timeScale` is 0, so every frame before the run starts must be a fixed number of
  frames, never a wait in real time.
- **Frame time:** `Time.captureDeltaTime = 0.02f` (the project's fixed timestep), so each frame
  advances game time by 0.02 s and runs exactly one physics step. Reset it to 0 in the tear-down.
- **timeScale before loading:** set `Time.timeScale = 1f` before `SceneManager.LoadScene`. The
  frame that loads the scene still uses the previous value (0 after a game over), and the number
  of physics steps before `GameManager.Start` would differ. `GameManager.OnDestroy` resets
  `timeScale` too, but only after that frame's time step has been taken.
- **Interpolation:** the RedRunner root `Rigidbody2D` (and the ragdoll parts) use
  `Interpolate`, so `transform.position` depends on `Time.time - Time.fixedTime`, a phase left by
  the frames before the test fixed the frame time. Set `interpolation = None` on the scene
  instance's bodies (the prefab stays unchanged) and read `Rigidbody2D.position`.
- **Input:** `CrossPlatformInputManager.SwitchActiveInputMethod(ActiveInputMethod.Touch)`, then
  `SetAxis("Horizontal", 1f)`, `SetButtonDown("Jump")` / `SetButtonUp("Jump")`. The standalone
  backend throws when set from code. `GetButtonDown` is true on the frame after `SetButtonDown`,
  and a held button cannot be pressed again before `SetButtonUp`. Switch back to `Hardware` in
  the tear-down.
- **Saves:** set `GameManager.SaveDirectory` to a fresh temporary folder before loading the
  scene, delete it and set the field back to `null` in the tear-down. Unload the scene before
  play mode ends, otherwise `OnApplicationQuit` writes the save files when play mode exits.

Checked on 2026-12-04: a PlayMode scenario that follows this recipe (seed 24, 3000 frames, hold
right, Jump every 95 frames) gave byte-identical traces of position, velocity, alive, score,
coins, block counts and random state in 20 of 20 separate batchmode Editor runs, and again
after a second load of the scene in the same session. The test lives in the development
repository (`Assets/Tests`), not in this project.

## Limits

- The hooks are static fields and stay set until the next domain reload. A test that sets them
  must restore them.
- Entering Play mode by hand (or through an agent tool) does not set `SaveDirectory`, so it still
  reads and writes the user's real save folder. A harness that must keep that folder clean has to
  delete `%USERPROFILE%\AppData\LocalLow\Bayat Games\Red Runner` itself.
- Two Play scenes must not be loaded at the same time; load the next one with
  `LoadSceneMode.Single` or after unloading the previous one.
