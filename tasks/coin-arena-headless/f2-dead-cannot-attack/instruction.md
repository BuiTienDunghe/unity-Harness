Feature request: a character whose health has reached zero must not be able to attack
any more. Currently a dead enemy standing next to the player keeps hitting.

The game is a Unity 2022.3 project (coin-arena) in /app. The Unity Editor is not
available. `run-unity-tests` compiles the plain C# game code and runs the visible
EditMode tests with dotnet and NUnit; it cannot run PlayMode tests or code that
uses UnityEngine. Prefabs and the scene are Unity YAML files under Assets/.

Fix the project so the game behaves as described. Do not modify anything under
Assets/Tests.
