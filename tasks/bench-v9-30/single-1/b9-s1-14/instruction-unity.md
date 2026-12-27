Feature request: Add healing on enemy defeat: add a public Heal(int amount) method to the health model (ignoring non-positive amounts, doing nothing when already dead, and clamping health at maximum), add a public int KillHealAmount field defaulting to 0 on the simulation configuration, and heal the player by KillHealAmount whenever the player's attack defeats an enemy. All existing behavior must stay unchanged when KillHealAmount is 0.

The game is a Unity 2022.3 project (coin-arena) in /app. A Unity Editor has the
project open, with the scene Assets/Scenes/Main.unity loaded. To compile the game
code and run the visible tests, call the run_tests tool (the visible tests are
EditMode tests). The other Unity tools read the Editor console,
inspect and edit prefabs and scene objects through the Editor, and look up C#
types. Prefabs and the scene are Unity YAML files under Assets/.

Fix the project so the game behaves as described. Do not modify anything under
Assets/Tests.
