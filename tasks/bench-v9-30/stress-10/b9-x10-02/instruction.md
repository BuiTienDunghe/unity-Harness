Bug report: Multiple gameplay, configuration, and scene-sync defects affect this arena build: coins give zero points, direction normalization and vector scaling are both inverted, enemy attack damage, player attack cooldown, and loaded max-health values are off, reaching the exact target score does not win, and live scene views fail to update player position or hide defeated enemies.

The game is a Unity 2022.3 project (coin-arena) in /app. The Unity Editor is not
available, and there is no .csproj or .sln to build. To compile the game code and
run the visible tests, run this shell command from /app, with no arguments:

    run-unity-tests

(`./run-unity-tests` works too.) It compiles the plain C# game code and runs the
visible EditMode tests with dotnet and NUnit; it cannot run PlayMode tests or code
that uses UnityEngine. Prefabs and the scene are Unity YAML files under Assets/.

Fix the project so the game behaves as described. Do not modify anything under
Assets/Tests.
