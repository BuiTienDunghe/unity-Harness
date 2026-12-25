# ex-ca-10, leaf-original

## Attempt 1 of 1: 15 steps, 164 s, stopped by `agent`, hidden-test grade 1.0

<details><summary>What the model was given</summary>

```text
Bug report: All the coins are collected at once at the start of the round although the player is nowhere near them, and the round is won straight away. A coin the player does touch is not collected.

The game is a Unity 2022.3 project (coin-arena) in /app. The Unity Editor is not
available, and there is no .csproj or .sln to build. To compile the game code and
run the visible tests, run this shell command from /app, with no arguments:

    run-unity-tests

(`./run-unity-tests` works too.) It compiles the plain C# game code and runs the
visible EditMode tests with dotnet and NUnit; it cannot run PlayMode tests or code
that uses UnityEngine. Prefabs and the scene are Unity YAML files under Assets/.

Fix the project so the game behaves as described. Do not modify anything under
Assets/Tests.
```

</details>

### Step 1

**Reasoning**

```text
The user is reporting a bug where coins are collected at once at the start of the round, even though the player is nowhere near them, and the round is won immediately. Also, a coin the player does touch is not collected.

This sounds like a bug related to coin collection logic - likely an issue with the collision detection or the way coins are being checked for collection.

Let me first explore the project structure to understand the codebase, then look at the relevant files to find the bug.

Let me start by exploring the repository structure and finding the relevant game code.
```

**Call** `Glob`

```text
{"pattern":"**/*.cs","path":"/app"}
```

**Result**

```text
Assets/Editor/Harness/HarnessApiDump.cs
Assets/Editor/Harness/HarnessAssetOps.cs
Assets/Scripts/AssetConfigLoader.cs
Assets/Scripts/Coin.cs
Assets/Scripts/Core/CollisionRules.cs
Assets/Scripts/Core/CombatRules.cs
Assets/Scripts/Core/GameConfig.cs
Assets/Scripts/Core/GameSimulation.cs
Assets/Scripts/Core/HealthModel.cs
Assets/Scripts/Core/ScoreModel.cs
Assets/Scripts/Core/Vec2.cs
Assets/Scripts/Core/WinRules.cs
Assets/Scripts/Enemy.cs
Assets/Scripts/GameManager.cs
Assets/Scripts/Health.cs
Assets/Scripts/PlayerController.cs
Assets/Tests/Support/GameSpec.cs
Assets/Tests/Support/Keypoint.cs
Assets/Tests/Support/TestConfig.cs
Assets/Tests/Visible/EditMode/VisibleKeypointTests.cs
```

### Step 2

**Reasoning**

```text
Let me look at the Coin.cs file first since the bug is about coins not being collected properly.
```

**Call** `Read`

```text
{"file_path":"/app/Assets/Scripts/Coin.cs"}
```

**Result**

```text
Assets/Scripts/Coin.cs
1. using UnityEngine;
2. 
3. namespace CoinArena
4. {
5.     public class Coin : MonoBehaviour
6.     {
7.         [SerializeField] private int value = 1;
8.         [SerializeField] private float radius = 0.3f;
9. 
10.         public int Value => value;
11.         public float Radius => radius;
12.     }
13. }
```

### Step 3

**Reasoning**

```text
The Coin.cs file is quite simple - it just has the coin's properties. The actual collection logic must be somewhere else. Let me check the PlayerController.cs since it likely handles coin collection.
```

**Call** `Read`

```text
{"file_path":"/app/Assets/Scripts/PlayerController.cs"}
```

**Result**

```text
Assets/Scripts/PlayerController.cs
1. using CoinArena.Core;
2. using UnityEngine;
3. 
4. namespace CoinArena
5. {
6.     public class PlayerController : MonoBehaviour
7.     {
8.         [SerializeField] private float speed = 5f;
9.         [SerializeField] private int attack = 10;
10.         [SerializeField] private float radius = 0.5f;
11.         [SerializeField] private float attackRange = 1.5f;
12.         [SerializeField] private float attackCooldown = 0.5f;
13.         [SerializeField] private bool useKeyboard = true;
14. 
15.         public float Speed => speed;
16.         public int Attack => attack;
17.         public float Radius => radius;
18.         public float AttackRange => attackRange;
19.         public float AttackCooldown => attackCooldown;
20. 
21.         /// <summ
... [356 characters left out] ...
d Update()
32.         {
33.             if (!useKeyboard)
34.             {
35.                 return;
36.             }
37. 
38.             MoveInput = new Vector2(Input.GetAxisRaw("Horizontal"), Input.GetAxisRaw("Vertical"));
39.             AttackPressed = Input.GetKey(KeyCode.Space);
40.         }
41. 
42.         public Vec2 ReadMove() => new Vec2(MoveInput.x, MoveInput.y);
43.     }
44. }
```

### Step 4

**Reasoning**

```text
The PlayerController.cs doesn't seem to have coin collection logic. Let me check the GameManager.cs which likely handles game state and coin collection.
```

**Call** `Read`

```text
{"file_path":"/app/Assets/Scripts/GameManager.cs"}
```

**Result**

```text
Assets/Scripts/GameManager.cs
1. using System.Collections.Generic;
2. using CoinArena.Core;
3. using UnityEngine;
4. 
5. namespace CoinArena
6. {
7.     public class GameManager : MonoBehaviour
8.     {
9.         [SerializeField] private PlayerController playerPrefab;
10.         [SerializeField] private Coin coinPrefab;
11.         [SerializeField] private Enemy enemyPrefab;
12.         [SerializeField] private int targetScore = 3;
13.         [SerializeField] private Vector2 playerStart = Vector2.zero;
14.         [SerializeField] private List<Vector2> coinPositions = new List<Vector2>();
15.         [SerializeField] private List<Vector2> enemyPositions = new List<Vector2>();
16.         [SerializeField] private float tickSeconds = 0.1f;
17. 
18.         public PlayerController PlayerPr
... [2943 characters left out] ...
}
89. 
90.             for (var i = 0; i < enemyViews.Count; i++)
91.             {
92.                 enemyViews[i].transform.position = ToVector3(Simulation.Enemies[i].Position);
93.                 enemyViews[i].SetActive(!Simulation.Enemies[i].Health.IsDead);
94.             }
95.         }
96. 
97.         private static Vector3 ToVector3(Vec2 v) => new Vector3(v.X, v.Y, 0f);
98.     }
99. }
```

### Step 5

**Reasoning**

```text
I see the GameManager creates a GameSimulation and steps through it. The key is in the GameSimulation class. Let me look at that next.
```

**Call** `Read`

```text
{"file_path":"/app/Assets/Scripts/Core/GameSimulation.cs"}
```

**Result**

```text
Assets/Scripts/Core/GameSimulation.cs
1. using System.Collections.Generic;
2. 
3. namespace CoinArena.Core
4. {
5.     public enum GameState
6.     {
7.         Running,
8.         Won,
9.         Lost
10.     }
11. 
12.     public sealed class Entity
13.     {
14.         public string Name;
15.         public Vec2 Position;
16.         public float Radius;
17.         public HealthModel Health;
18.         public int Attack;
19.         public int Armor;
20.         public float Speed;
21.         public float Cooldown;
22.         public float CooldownRemaining;
23.         public int Value;
24.         public bool Active = true;
25.     }
26. 
27.     /// <summary>
28.     /// Deterministic fixed-tick simulation of the arena. The Unity layer
29.     /// (GameManager) only feeds input i
... [5897 characters left out] ...
yer.CooldownRemaining > 0f)
182.             {
183.                 Player.CooldownRemaining -= Dt;
184.             }
185. 
186.             foreach (var enemy in Enemies)
187.             {
188.                 if (enemy.CooldownRemaining > 0f)
189.                 {
190.                     enemy.CooldownRemaining -= Dt;
191.                 }
192.             }
193.         }
194.     }
195. }
```

### Step 6

**Reasoning**

```text
I see the CollectCoins() method. It checks if the coin is already not active (line 122-125) and continues if so. The issue is that it's setting `coin.Active = false` on line 129, which marks the coin as "not active" after it's collected.

But wait, the bug report says "All the coins are collected at once at the start of the round although the player is nowhere near them". This suggests that the coins are being collected even when the player is not near them.

Let me look at the CollisionRules.cs to understand how the overlap check works.
```

**Call** `Read`

```text
{"file_path":"/app/Assets/Scripts/Core/CollisionRules.cs"}
```

**Result**

```text
Assets/Scripts/Core/CollisionRules.cs
1. namespace CoinArena.Core
2. {
3.     public static class CollisionRules
4.     {
5.         /// <summary>Two circles touch when the distance between centres is at most the sum of radii.</summary>
6.         public static bool Overlaps(Vec2 a, float radiusA, Vec2 b, float radiusB)
7.         {
8.             return Vec2.Distance(a, b) <= radiusA + radiusB;
9.         }
10.     }
11. }
```

### Step 7

**Reasoning**

```text
The CollisionRules.Overlaps method looks correct - it checks if the distance between centers is at most the sum of radii.

Now let me look at the AssetConfigLoader.cs to see how the game configuration is built, especially how coins are initialized.
```

**Call** `Read`

```text
{"file_path":"/app/Assets/Scripts/AssetConfigLoader.cs"}
```

**Result**

```text
Assets/Scripts/AssetConfigLoader.cs
1. using CoinArena.Core;
2. using UnityEngine;
3. 
4. namespace CoinArena
5. {
6.     /// <summary>
7.     /// Resolves a GameConfig from the prefabs referenced by a GameManager.
8.     /// This is the single place where serialized asset data enters the simulation.
9.     /// </summary>
10.     public static class AssetConfigLoader
11.     {
12.         public static GameConfig Build(GameManager gm)
13.         {
14.             if (gm.PlayerPrefab == null)
15.             {
16.                 throw new UnassignedReferenceException(Unassigned("playerPrefab"));
17.             }
18. 
19.             if (gm.CoinPrefab == null)
20.             {
21.                 throw new UnassignedReferenceException(Unassigned("coinPrefab"));
22.             }
23. 
24.
... [2224 characters left out] ...
5. 
76.             return cfg;
77.         }
78. 
79.         private static string Unassigned(string field) =>
80.             $"The variable {field} of GameManager has not been assigned.\n" +
81.             $"You probably need to assign the {field} variable of the GameManager script in the inspector.";
82. 
83.         private static Vec2 ToVec(Vector2 v) => new Vec2(v.x, v.y);
84.     }
85. }
```

### Step 8

**Reasoning**

```text
Let me also look at the WinRules.cs to understand the win condition:
```

**Call** `Read`

```text
{"file_path":"/app/Assets/Scripts/Core/WinRules.cs"}
```

**Result**

```text
Assets/Scripts/Core/WinRules.cs
1. namespace CoinArena.Core
2. {
3.     public static class WinRules
4.     {
5.         public static bool IsWon(int score, int targetScore) => score >= targetScore;
6. 
7.         public static bool IsLost(HealthModel player) => player.IsDead;
8.     }
9. }
```

### Step 9

**Reasoning**

```text
Let me also check the ScoreModel.cs to see how score is tracked.
```

**Call** `Read`

```text
{"file_path":"/app/Assets/Scripts/Core/ScoreModel.cs"}
```

**Result**

```text
Assets/Scripts/Core/ScoreModel.cs
1. using System;
2. 
3. namespace CoinArena.Core
4. {
5.     public sealed class ScoreModel
6.     {
7.         public int Score { get; private set; }
8. 
9.         public void AddCoin(int value)
10.         {
11.             if (value < 0)
12.             {
13.                 throw new ArgumentOutOfRangeException(nameof(value), value, "Coin value cannot be negative.");
14.             }
15. 
16.             Score += value;
17.         }
18.     }
19. }
```

### Step 10

**Reasoning**

```text
Let me look at the test files to understand the expected behavior and see how the tests are structured.
```

**Call** `Read`

```text
{"file_path":"/app/Assets/Tests/Support/GameSpec.cs"}
```

**Result**

```text
Assets/Tests/Support/GameSpec.cs
1. namespace CoinArena.Tests
2. {
3.     /// <summary>
4.     /// Design values from the game spec. Tests compare runtime behaviour against these,
5.     /// never against whatever happens to be serialized in the assets.
6.     /// </summary>
7.     public static class GameSpec
8.     {
9.         public const int CoinValue = 1;
10.         public const int PlayerMaxHp = 100;
11.         public const int EnemyAttack = 5;
12.         public const float EnemyCooldown = 1f;
13.         public const int TargetScore = 3;
14.     }
15. }
```

### Step 11

**Reasoning**

```text
Let me also check the VisibleKeypointTests.cs to understand how the tests work.
```

**Call** `Read`

```text
{"file_path":"/app/Assets/Tests/Visible/EditMode/VisibleKeypointTests.cs"}
```

**Result**

```text
Assets/Tests/Visible/EditMode/VisibleKeypointTests.cs
1. using System.Collections.Generic;
2. using CoinArena.Core;
3. using NUnit.Framework;
4. 
5. namespace CoinArena.Tests
6. {
7.     /// <summary>
8.     /// Internal verifier the agent may run. Each test checks one gameplay keypoint on a
9.     /// simulation built from the project's real assets.
10.     /// </summary>
11.     public class VisibleKeypointTests
12.     {
13.         private static GameConfig Arena(System.Action<GameConfig> tweak)
14.         {
15.             var cfg = TestConfig.Load().Clone();
16.             cfg.CoinPositions.Clear();
17.             cfg.EnemyPositions.Clear();
18.             cfg.PlayerStart = Vec2.Zero;
19.             tweak(cfg);
20.             return cfg;
21.         }
22. 
23.         [Test]
24
... [6935 characters left out] ...
182.                 sim.Tick,
183.                 new Dictionary<string, object>
184.                 {
185.                     ["Enemy0.dead"] = sim.Enemies[0].Health.IsDead,
186.                     ["Health.current@Player"] = sim.Player.Health.Current
187.                 },
188.                 new[] { "CombatRules.CanAttack", "GameSimulation.EnemiesAct" });
189.         }
190.     }
191. }
```

### Step 12

**Reasoning**

````text
Now I have a good understanding of the code. Let me re-read the bug report:

"All the coins are collected at once at the start of the round although the player is nowhere near them, and the round is won straight away. A coin the player does touch is not collected."

Wait, this is very strange. Let me look at the CollectCoins method again:

```csharp
private void CollectCoins()
{
    foreach (var coin in Coins)
    {
        if (!coin.Active)
        {
            continue;
        }

        if (!(CollisionRules.Overlaps(Player.Position, Player.Radius, coin.Position, coin.Radius)))
        {
            coin.Active = false;
            Score.AddCoin(coin.Value);
            Log.Add($"tick {Tick}: {coin.Name} collected (+{coin.Value})");
        }
    }
}
```

Hmm, this looks correct. The check is: if the coin is NOT overlapping with the player, then collect it. That seems backwards!

Wait, let me read this more carefully:

```csharp
if (!(CollisionRules.Overlaps(Player.Position, Player.Radius, coin.Position, coin.Radius)))
{
    coin.Active = false;
    ...
}
```

This says: "If the player and coin are NOT overlapping, then collect the coin." That's definitely wrong! It should be "If the player and coin ARE overlapping, then collect the coin."

So the bug is that the condition is inverted. It's collecting coins that the player is NOT touching, instead of collecting coins that the player IS touching.

But wait, the bug report says "All the coins are collected at once at the start of the round". This would happen if all coins are being collected immediately, which would happen if the Overlaps check was inverted.

Let me verify: If the condition is `!(Overlaps(...))`, then it would be true when NOT overlapping, meaning coins are collected when NOT overlapping. That doesn't sound like "all coins at once".

Wait, let me think again. 

Actually, looking at this more carefully: if the Overlaps check returns true when overlapping, then `!(Overlaps(...))` would be false when overlapping and true when not overlapping. So coins would be collected when NOT overlapping - meaning coins far away would be collected, not coins near the player.

But the bug report says "All the coins are collected at once at the start of the round". That would happen if ALL coins are being collected, regardless of position. This would only happen if the Overlaps check was returning true for ALL positions (maybe a bug in the Overlaps function itself), or if the condition was completely wrong.

Wait, let me re-read the CollectCoins method:

```csharp
if (!(CollisionRules.Overlaps(Player.Position, Player.Radius, coin.Position, coin.Radius)))
{
    coin.Active = false;
    ...
}
```

If Overlaps returns true when there's overlap and false otherwise, then `!(Overlaps(...))` is true when NOT overlapping. So coins are collected when NOT overlapping.

But if the Overlaps function was buggy and always returned true, then coins would be collected when they're not overlapping, which would still be the wrong behavior.

Actually, I think the real issue is that the condition is inverted. It should be:

```csharp
if (CollisionRules.Overlaps(Player.Position, Player.Radius, coin.Position, coin.Radius))
{
    coin.Active = false;
    ...
}
```

This would collect coins only when the player IS touching them.

But wait, the bug report says "All the coins are collected at once at the start of the round". If the Overlaps function was buggy and always returned true, then `!(Overlaps(...))` would be false for all coins, meaning no coins would be collected.

Actually, I need to reconsider. If Overlaps always returned true, then `!(Overlaps(...))` would be false for all coins, so no coins would be collected. But the bug report says coins ARE being collected.

Let me look at this from a different angle. The bug report says:
1. "All the coins are collected at once at the start of the round" - coins are being collected immediately
2. "although the player is nowhere near them" - the player is not near the coins
3. "A coin the player does touch is not collected" - coins that the player touches are not collected

This suggests that coins are being collected when they're NOT touching the player, not when they ARE touching. This matches what I thought: the condition is inverted.

But then why does it say "all the coins are collected at once"? Let me think...

Actually, wait. Let me re-read the CollectCoins method more carefully:

```csharp
private void CollectCoins()
{
    foreach (var coin in Coins)
    {
        if (!coin.Active)
        {
            continue;
        }

        if (!(CollisionRules.Overlaps(Player.Position, Player.Radius, coin.Position, coin.Radius)))
        {
            coin.Active = false;
            Score.AddCoin(coin.Value);
            ...
        }
    }
}
```

Hmm, this is weird. If the condition is `!(Overlaps(...))`, then coins are collected when NOT overlapping. But if Overlaps is working correctly (returns true when overlapping, false otherwise), then coins are collected when NOT overlapping.

Wait, I think I might have been misreading this. Let me think about what happens:

- If Overlaps(PlayerPosition, PlayerRadius, CoinPosition, CoinRadius) returns true (overlapping), then `!(true)` is false, so the if block doesn't execute, and the coin is NOT collected.
- If Overlaps returns false (not overlapping), then `!(false)` is true, so the if block executes, and the coin IS collected.

So coins are collected when NOT overlapping, which is the opposite of what should happen!

But the bug report says "all the coins are collected at once at the start of the round". If coins are collected when NOT overlapping, and the player is nowhere near them, then coins would be collected immediately. That matches!

And "A coin the player does touch is not collected" - if the player touches a coin, Overlaps would return true, and `!(true)` is false, so the coin is NOT collected. That also matches!

So the bug is that the condition is inverted. It should be:

```csharp
if (CollisionRules.Overlaps(Player.Position, Player.Radius, coin.Position, coin.Radius))
{
    coin.Active = false;
    ...
}
```

Let me run the tests to see if this is the issue:
````

**Answer**

```text
Let me run the tests first to see the current state:
```

**Call** `Bash`

```text
{"command":"cd /app \u0026\u0026 run-unity-tests","description":"Run Unity tests to check current state","timeout":120}
```

**Result**

```text
Exit code: 1
STDOUT:
[FAILED] CollectingTargetCoinsWins
    KEYPOINT_FAILED {"keypoint":"target_score_wins","violated":"reaching the target score ends the round as Won","expected":"Won","actual":"Running","tick":1,"state":{"ScoreModel.Score":"0","GameManager.targetScore":"3"},"rules":["WinRules.IsWon","GameSimulation.Step"]}
    at CoinArena.Tests.Keypoint.Check(Boolean ok, String keypoint, String violated, Object expected, Object actual, Int32 tick, IDictionary`2 state, IEnumerable`1 rules) in /app/Assets/Tests/Support/Keypoint.cs:line 32
       at CoinArena.Tests.VisibleKeypointTests.CollectingTargetCoinsWins() in /app/Assets/Tests/Visible/EditMode/VisibleKeypointTests.cs:line 150
    
    1)    at CoinArena.Tests.Keypoint.Check(Boolean ok, String keypoint, String violated, Object expect
... [2372 characters left out] ...
.Tests.VisibleKeypointTests.CoinTouchedByPlayerAddsScore() in /app/Assets/Tests/Visible/EditMode/VisibleKeypointTests.cs:line 35
[PASSED] EnemyHitDealsDamage
[PASSED] ConfigLoadsFromScene
[PASSED] HealthNeverNegative
[PASSED] DeadEnemyCannotAttack
[PASSED] EnemyRespectsCooldown
not run headless (uses UnityEngine/UnityEditor): Assets/Tests/Support/TestConfig.cs
5 passed, 3 failed, 8 total

STDERR:
```

### Step 13

**Reasoning**

```text
The tests confirm the bug:
1. `CoinTouchedByPlayerAddsScore` - A coin at position (0.5, 0) should be collected when the player is at (0, 0), but it's not being collected (Score is 0 instead of 1).
2. `FarCoinIsNotCollected` - A coin at position (6, 0) should NOT be collected when the player is at (0, 0), but it IS being collected (Active is False instead of True).
3. `CollectingTargetCoinsWins` - The score is 0 instead of 3, so the game doesn't win.

This confirms that the `CollectCoins` method has an inverted condition. It's collecting coins when they're NOT overlapping with the player, instead of when they ARE overlapping.

Let me fix this by changing the condition in `GameSimulation.cs`:
```

**Answer**

```text
The tests confirm the bug. The `CollectCoins` method has an inverted condition - it's collecting coins when they're NOT overlapping with the player, instead of when they ARE overlapping.

Let me fix this:
```

**Call** `Edit`

```text
{"file_path":"/app/Assets/Scripts/Core/GameSimulation.cs","old_string":"        private void CollectCoins()\n        {\n            foreach (var coin in Coins)\n            {\n                if (!coin.Active)\n                {\n                    continue;\n                }\n\n                if (!(CollisionRules.Overlaps(Player.Position, Player.Radius, coin.Position, coin.Radius)))\n                {\n                    coin.Active = false;\n                    Score.AddCoin(coin.Value);\n                    Log.Add($\"tick {Tick}: {coin.Name} collected (+{coin.Value})\");\n                }\n            }\n        }","new_string":"        private void CollectCoins()\n        {\n            foreach (var coin in Coins)\n            {\n                if (!coin.Active)\n               
... [3 characters left out] ...
n                    continue;\n                }\n\n                if (CollisionRules.Overlaps(Player.Position, Player.Radius, coin.Position, coin.Radius))\n                {\n                    coin.Active = false;\n                    Score.AddCoin(coin.Value);\n                    Log.Add($\"tick {Tick}: {coin.Name} collected (+{coin.Value})\");\n                }\n            }\n        }"}
```

**Result**

```text
Edited Assets/Scripts/Core/GameSimulation.cs (1 replacement).
```

### Step 14

**Reasoning**

```text
Now let me run the tests again to verify the fix:
```

**Answer**

```text
Now let me run the tests again to verify the fix:
```

**Call** `Bash`

```text
{"command":"cd /app \u0026\u0026 run-unity-tests","description":"Run Unity tests to verify the fix","timeout":120}
```

**Result**

```text
Exit code: 0
STDOUT:
[PASSED] EnemyHitDealsDamage
[PASSED] CoinTouchedByPlayerAddsScore
[PASSED] EnemyRespectsCooldown
[PASSED] ConfigLoadsFromScene
[PASSED] DeadEnemyCannotAttack
[PASSED] HealthNeverNegative
[PASSED] CollectingTargetCoinsWins
[PASSED] FarCoinIsNotCollected
not run headless (uses UnityEngine/UnityEditor): Assets/Tests/Support/TestConfig.cs
8 passed, 0 failed, 8 total

STDERR:
```

### Step 15

**Reasoning**

```text
All tests pass now. The fix was to change the inverted condition in `CollectCoins` method from `!(CollisionRules.Overlaps(...))` to `CollisionRules.Overlaps(...)`.

The bug was that coins were being collected when they were NOT overlapping with the player (because the condition was `!(CollisionRules.Overlaps(...))`), instead of when they WERE overlapping. This caused:
1. All coins to be collected at once at the start (since the player might be at position (0,0) and coins are scattered, but the inverted condition was collecting coins that are NOT near the player)
2. The round to be won immediately (since all coins were collected)
3. Coins that the player touched to not be collected (because the condition was looking for non-overlapping coins)

The fix was simple - just change the condition from `!(CollisionRules.Overlaps(...))` to `CollisionRules.Overlaps(...)`.
```

**Answer**

````text
All tests pass now. 

The bug was in the `CollectCoins` method in `GameSimulation.cs`. The condition was inverted:

**Before (buggy):**
```csharp
if (!(CollisionRules.Overlaps(Player.Position, Player.Radius, coin.Position, coin.Radius)))
{
    coin.Active = false;
    ...
}
```

This collected coins when they were **NOT** overlapping with the player, which caused:
1. All coins to be collected at once at the start (since the inverted condition was true for coins far away)
2. The round to be won immediately (all coins collected)
3. Coins the player touched to not be collected (the condition was false when overlapping)

**After (fixed):**
```csharp
if (CollisionRules.Overlaps(Player.Position, Player.Radius, coin.Position, coin.Radius))
{
    coin.Active = false;
    ...
}
```

Now coins are only collected when the player actually touches them (overlaps with them).
````
