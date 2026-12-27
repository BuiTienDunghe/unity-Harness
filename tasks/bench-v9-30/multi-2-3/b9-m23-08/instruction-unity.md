Bug report: Unit direction vectors point in the exact opposite direction of the input vector, and fixing only that breaks both player steering and enemy pursuit.

The game is a Unity 2022.3 project (coin-arena) in /app. A Unity Editor has the
project open, with the scene Assets/Scenes/Main.unity loaded. To compile the game
code and run the visible tests, call the run_tests tool (the visible tests are
EditMode tests). The other Unity tools read the Editor console,
inspect and edit prefabs and scene objects through the Editor, and look up C#
types. Prefabs and the scene are Unity YAML files under Assets/.

Fix the project so the game behaves as described. Do not modify anything under
Assets/Tests.
