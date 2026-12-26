Bug report: Ten separate things are broken in this build:
1. The runner never speeds up to full top speed during a run.
2. Jumping does not reach the normal height.
3. The runner can jump again while already in mid-air.
4. Falling off the bottom of the level does not kill the runner.
5. After death, the end screen opens much too early.
6. Dropping onto spikes does not kill the runner.
7. A coin on the starting block cannot be picked up.
8. Opening a chest in one of the middle blocks drops too few coins.
9. Terrain generation never spawns one of the middle block types.
10. The distance score stops updating as the runner moves forward.

The game is a Unity 2022.3 project (RedRunner, a 2D endless runner) in /app. A Unity Editor has
the project open, with the scene Assets/Scenes/Play.unity loaded. To compile the game code and
run the visible tests, call the run_tests tool; the visible tests are PlayMode tests. The other
Unity tools read the Editor console, inspect and edit prefabs and scene objects through the
Editor, and look up C# types. Prefabs, scenes and other assets are Unity YAML files under Assets/.

Fix the project so the game behaves as described. Do not modify anything under Assets/Tests.
