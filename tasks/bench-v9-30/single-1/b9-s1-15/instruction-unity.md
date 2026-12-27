Feature request: Add optional arena boundary clamping: add a public float ArenaHalfExtent field defaulting to 0f on the simulation configuration. When ArenaHalfExtent is greater than zero, clamp both the player's and every moving enemy's X and Y coordinates into [-ArenaHalfExtent, +ArenaHalfExtent] after movement on each tick. When ArenaHalfExtent is 0 or negative, keep the arena unbounded as before.

The game is a Unity 2022.3 project (coin-arena) in /app. A Unity Editor has the
project open, with the scene Assets/Scenes/Main.unity loaded. To compile the game
code and run the visible tests, call the run_tests tool (the visible tests are
EditMode tests). The other Unity tools read the Editor console,
inspect and edit prefabs and scene objects through the Editor, and look up C#
types. Prefabs and the scene are Unity YAML files under Assets/.

Fix the project so the game behaves as described. Do not modify anything under
Assets/Tests.
