Feature request: Add a single-call pause toggle operation on the main game controller: add a public parameterless TogglePause() method that pauses an active run (stopping gameplay and opening the pause screen) and resumes when called again (reopening the in-game screen and resuming gameplay while preserving score and coins). If a run has not started yet or the runner is dead, calling TogglePause() must do nothing. Keep all existing game behavior unchanged.

The game is a Unity 2022.3 project (RedRunner, a 2D endless runner) in /app. The Unity Editor is
not available here, so the game cannot be compiled or played, and the visible tests (PlayMode
tests under Assets/Tests) cannot be run. Prefabs, scenes and other assets are Unity YAML files
under Assets/.

Implement the requested feature while keeping all existing gameplay and tests passing. Do not
modify anything under Assets/Tests.
