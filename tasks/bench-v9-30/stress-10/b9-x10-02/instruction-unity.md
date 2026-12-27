Bug report: Multiple gameplay, configuration, and scene-sync defects affect this arena build: coins give zero points, direction normalization and vector scaling are both inverted, enemy attack damage, player attack cooldown, and loaded max-health values are off, reaching the exact target score does not win, and live scene views fail to update player position or hide defeated enemies.

The game is a Unity 2022.3 project (coin-arena) in /app. A Unity Editor has the
project open, with the scene Assets/Scenes/Main.unity loaded. To compile the game
code and run the visible tests, call the run_tests tool (the visible tests are
EditMode tests). The other Unity tools read the Editor console,
inspect and edit prefabs and scene objects through the Editor, and look up C#
types. Prefabs and the scene are Unity YAML files under Assets/.

Fix the project so the game behaves as described. Do not modify anything under
Assets/Tests.
