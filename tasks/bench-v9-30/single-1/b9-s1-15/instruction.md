Feature request: Add optional arena boundary clamping: add a public float ArenaHalfExtent field defaulting to 0f on the simulation configuration. When ArenaHalfExtent is greater than zero, clamp both the player's and every moving enemy's X and Y coordinates into [-ArenaHalfExtent, +ArenaHalfExtent] after movement on each tick. When ArenaHalfExtent is 0 or negative, keep the arena unbounded as before.

The game is a Unity 2022.3 project (coin-arena) in /app. The Unity Editor is not
available, and there is no .csproj or .sln to build. To compile the game code and
run the visible tests, run this shell command from /app, with no arguments:

    run-unity-tests

(`./run-unity-tests` works too.) It compiles the plain C# game code and runs the
visible EditMode tests with dotnet and NUnit; it cannot run PlayMode tests or code
that uses UnityEngine. Prefabs and the scene are Unity YAML files under Assets/.

Fix the project so the game behaves as described. Do not modify anything under
Assets/Tests.
