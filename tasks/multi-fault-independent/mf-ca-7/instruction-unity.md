Bug report: Seven separate things are broken in this build:
1. Collecting a coin adds the wrong number of points to the score.
2. Coins far away from the player are collected immediately.
3. Enemy hits deal the wrong amount of damage.
4. Enemies ignore their attack cooldown and hit on every tick.
5. Taking heavy damage drops health below zero.
6. Reaching the target coin score does not win the round.
7. Dead enemies can still attack the player.

The game is a Unity 2022.3 project (coin-arena) in /app. A Unity Editor has the
project open, with the scene Assets/Scenes/Main.unity loaded. To compile the game
code and run the visible tests, call the run_tests tool (the visible tests are
EditMode tests). The other Unity tools read the Editor console,
inspect and edit prefabs and scene objects through the Editor, and look up C#
types. Prefabs and the scene are Unity YAML files under Assets/.

Fix the project so the game behaves as described. Do not modify anything under
Assets/Tests.
