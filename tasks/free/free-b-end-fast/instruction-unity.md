Request: When the character dies, the end screen should open 1 second after the death instead of 1.5 seconds.

The game is a Unity 2022.3 project (RedRunner, a 2D endless runner) in /app. A Unity Editor has
the project open, with the scene Assets/Scenes/Play.unity loaded. To compile the game code and
run the visible tests, call the run_tests tool; the visible tests are PlayMode tests. The other
Unity tools read the Editor console, inspect and edit prefabs and scene objects through the
Editor, and look up C# types. Prefabs, scenes and other assets are Unity YAML files under Assets/.

Change the project so the game does what the request asks, and keep the rest of the game as it
is. The visible tests check the design of the game, already updated for this request (its design values are in Assets/Tests/TestKit/Spec.cs). Do not modify anything under Assets/Tests.
