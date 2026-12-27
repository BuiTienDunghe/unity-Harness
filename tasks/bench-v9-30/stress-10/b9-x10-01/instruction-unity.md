Bug report: Ten separate issues are present in this arena build:
1. The player moves much slower than the designed speed.
2. The player's attack reach is far too short.
3. Enemies do not chase the player at the configured speed.
4. The scene requires the wrong target score to win.
5. The player starts with unexpected extra armor reducing enemy hits.
6. Coins sitting right on the contact boundary are not picked up.
7. One player swing hits multiple enemies instead of one.
8. After attacking once, the player's attack cooldown never ticks down.
9. Distances between arena positions are reported at 1.5x their true length.
10. Collected coins remain visible in the live scene.

The game is a Unity 2022.3 project (coin-arena) in /app. A Unity Editor has the
project open, with the scene Assets/Scenes/Main.unity loaded. To compile the game
code and run the visible tests, call the run_tests tool (the visible tests are
EditMode tests). The other Unity tools read the Editor console,
inspect and edit prefabs and scene objects through the Editor, and look up C#
types. Prefabs and the scene are Unity YAML files under Assets/.

Fix the project so the game behaves as described. Do not modify anything under
Assets/Tests.
