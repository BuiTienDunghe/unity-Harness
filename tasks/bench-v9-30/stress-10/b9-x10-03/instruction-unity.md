Bug report: Ten separate UI, camera, audio, and visual-tracking bugs are present in this build:
1. The camera never follows the runner horizontally.
2. The coin counter on the display stays frozen when coins are collected.
3. The high-score display drops to the latest run's score instead of keeping the best.
4. The live distance text forgets to reset its new-record flag on game reset.
5. Open screens invert their interactable state so buttons cannot be clicked.
6. Pressing Pause opens the menu without stopping the game.
7. Pressing Resume closes the pause menu without resuming gameplay.
8. The sound toggle button displays the muted and unmuted icons backwards.
9. Audio playback clears sound clips instead of assigning them.
10. Mace enemy eyes fail to detect and track the nearby runner.

The game is a Unity 2022.3 project (RedRunner, a 2D endless runner) in /app. A Unity Editor has
the project open, with the scene Assets/Scenes/Play.unity loaded. To compile the game code and
run the visible tests, call the run_tests tool; the visible tests are PlayMode tests. The other
Unity tools read the Editor console, inspect and edit prefabs and scene objects through the
Editor, and look up C# types. Prefabs, scenes and other assets are Unity YAML files under Assets/.

Fix the project so the game behaves as described. Do not modify anything under Assets/Tests.
