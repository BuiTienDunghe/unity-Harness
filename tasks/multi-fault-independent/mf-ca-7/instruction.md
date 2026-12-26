Bug report: Seven separate things are broken in this build:
1. Collecting a coin adds the wrong number of points to the score.
2. Coins far away from the player are collected immediately.
3. Enemy hits deal the wrong amount of damage.
4. Enemies ignore their attack cooldown and hit on every tick.
5. Taking heavy damage drops health below zero.
6. Reaching the target coin score does not win the round.
7. Dead enemies can still attack the player.

The game is a Unity 2022.3 project (coin-arena) in /app. The Unity Editor is not
available, and there is no .csproj or .sln to build. To compile the game code and
run the visible tests, run this shell command from /app, with no arguments:

    run-unity-tests

(`./run-unity-tests` works too.) It compiles the plain C# game code and runs the
visible EditMode tests with dotnet and NUnit; it cannot run PlayMode tests or code
that uses UnityEngine. Prefabs and the scene are Unity YAML files under Assets/.

Fix the project so the game behaves as described. Do not modify anything under
Assets/Tests.
