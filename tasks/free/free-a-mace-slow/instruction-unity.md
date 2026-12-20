Request: Make the maces (the spiked balls that swing or move along a path) move half as fast as they do now. Everything else in the game should stay the same.

The game is a Unity 2022.3 project (RedRunner, a 2D endless runner) in /app. A Unity Editor has
the project open, with the scene Assets/Scenes/Play.unity loaded. To compile the game code and
run the visible tests, call the run_tests tool; the visible tests are PlayMode tests. The other
Unity tools read the Editor console, inspect and edit prefabs and scene objects through the
Editor, and look up C# types. Prefabs, scenes and other assets are Unity YAML files under Assets/.

Change the project so the game does what the request asks, and keep the rest of the game as it
is. The visible tests check the original design of the game. A visible test that fails only because of the requested change is expected: name it in your final message. Do not modify anything under Assets/Tests.
