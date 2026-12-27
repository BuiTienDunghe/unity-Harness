Bug report: Ten independent code and asset bugs affect this build (across physics, hazards, collectables, HUD, audio, camera, and terrain):
1. The runner cannot jump from flat ground because ground detection fails.
2. Water hazards do not kill the runner on contact.
3. Background layers fail to zero their horizontal offsets on reset.
4. The on-screen distance score stays stuck at 0m.
5. Coin pickup audio never assigns its sound clip.
6. A mace hazard in one middle block is inactive.
7. A coin in an early middle block cannot be collected on trigger contact.
8. A spike hazard in another middle block is inactive.
9. The main camera minimum horizontal clamp in the scene blocks camera movement.
10. The water splash audio clip reference is missing in the scene.

The game is a Unity 2022.3 project (RedRunner, a 2D endless runner) in /app. A Unity Editor has
the project open, with the scene Assets/Scenes/Play.unity loaded. To compile the game code and
run the visible tests, call the run_tests tool; the visible tests are PlayMode tests. The other
Unity tools read the Editor console, inspect and edit prefabs and scene objects through the
Editor, and look up C# types. Prefabs, scenes and other assets are Unity YAML files under Assets/.

Fix the project so the game behaves as described. Do not modify anything under Assets/Tests.
