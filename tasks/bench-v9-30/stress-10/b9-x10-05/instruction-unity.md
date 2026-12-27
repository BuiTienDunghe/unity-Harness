Bug report: A release regression broke multiple systems across camera, UI, audio, enemies, and level prefabs: the camera will not follow the runner, the coin display stays stuck at zero, open screens fail to block clicks, resuming from pause fails to restart the run, the sound button icon stops responding to mute toggles, enemy eyes stop moving their pupils toward the runner, a mace in one block is inactive, and a saw in another block passes harmlessly through the runner.

The game is a Unity 2022.3 project (RedRunner, a 2D endless runner) in /app. A Unity Editor has
the project open, with the scene Assets/Scenes/Play.unity loaded. To compile the game code and
run the visible tests, call the run_tests tool; the visible tests are PlayMode tests. The other
Unity tools read the Editor console, inspect and edit prefabs and scene objects through the
Editor, and look up C# types. Prefabs, scenes and other assets are Unity YAML files under Assets/.

Fix the project so the game behaves as described. Do not modify anything under Assets/Tests.
