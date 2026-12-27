using System;
using System.Collections.Generic;
using System.Reflection;
using CoinArena.Core;
using NUnit.Framework;
using UnityEditor.SceneManagement;
using UnityEngine;

namespace CoinArena.Tests
{
    /// <summary>
    /// Extended visible keypoints for bench-v9-30 (Coin Arena):
    /// covers full AssetConfigLoader mapping, PlayerAttack, Enemy chase AI, Player movement,
    /// Vec2 distance/normalization, and GameManager view synchronization.
    /// </summary>
    public class BenchV9CoinArenaVisibleTests
    {
        private static GameConfig Arena(Action<GameConfig> tweak)
        {
            var cfg = TestConfig.Load().Clone();
            cfg.CoinPositions.Clear();
            cfg.EnemyPositions.Clear();
            cfg.PlayerStart = Vec2.Zero;
            tweak(cfg);
            return cfg;
        }

        [Test]
        public void ConfigMatchesFullPrefabSpec()
        {
            var cfg = TestConfig.Load();
            Keypoint.Check(
                Math.Abs(cfg.PlayerSpeed - 5f) < 1e-3f
                && Math.Abs(cfg.PlayerAttackRange - 1.5f) < 1e-3f
                && Math.Abs(cfg.EnemySpeed - 2f) < 1e-3f
                && cfg.TargetScore == GameSpec.TargetScore,
                "config_full_prefab_spec",
                "loaded GameConfig must match Player/Enemy prefabs and Main.unity TargetScore",
                "PlayerSpeed=5 AttackRange=1.5 EnemySpeed=2 TargetScore=3",
                $"PlayerSpeed={cfg.PlayerSpeed} AttackRange={cfg.PlayerAttackRange} EnemySpeed={cfg.EnemySpeed} TargetScore={cfg.TargetScore}",
                0,
                new Dictionary<string, object>
                {
                    ["PlayerSpeed"] = cfg.PlayerSpeed,
                    ["PlayerAttackRange"] = cfg.PlayerAttackRange,
                    ["EnemySpeed"] = cfg.EnemySpeed,
                    ["TargetScore"] = cfg.TargetScore,
                },
                new[] { "AssetConfigLoader.Build", "Player.prefab", "Enemy.prefab", "Main.unity" });
        }

        [Test]
        public void PlayerAttackHitsSingleEnemyAndStartsCooldown()
        {
            var sim = new GameSimulation(Arena(c =>
            {
                c.EnemyAttack = 0;
                c.EnemyMaxHp = 30;
                c.EnemyPositions.Add(new Vec2(1.0f, 0f));
                c.EnemyPositions.Add(new Vec2(-1.0f, 0f));
            }));
            sim.Step(Vec2.Zero, true);
            bool hitOneOnly = sim.Enemies[0].Health.Current < 30 && sim.Enemies[1].Health.Current == 30;
            bool cdSet = sim.Player.CooldownRemaining > 0f;
            Keypoint.Check(
                hitOneOnly && cdSet,
                "player_attack_single_and_cooldown",
                "one player attack hits a single enemy in range and starts attack cooldown",
                "Enemy0<30 Enemy1==30 CooldownRemaining>0",
                $"Enemy0={sim.Enemies[0].Health.Current} Enemy1={sim.Enemies[1].Health.Current} cd={sim.Player.CooldownRemaining}",
                sim.Tick,
                new Dictionary<string, object>
                {
                    ["Enemy0.hp"] = sim.Enemies[0].Health.Current,
                    ["Enemy1.hp"] = sim.Enemies[1].Health.Current,
                    ["Player.cooldownRemaining"] = sim.Player.CooldownRemaining,
                    ["Player.attackRange"] = sim.Config.PlayerAttackRange,
                },
                new[] { "GameSimulation.PlayerAttack", "GameSimulation.TickCooldowns" });
        }

        [Test]
        public void PlayerAttackCooldownExpiresOverTicks()
        {
            var sim = new GameSimulation(Arena(c =>
            {
                c.EnemyAttack = 0;
                c.EnemyMaxHp = 50;
                c.EnemyPositions.Add(new Vec2(1.0f, 0f));
            }));
            sim.Step(Vec2.Zero, true);
            int hpAfterFirst = sim.Enemies[0].Health.Current;
            for (var i = 0; i < 6; i++)
            {
                sim.Step(Vec2.Zero, true);
            }
            Keypoint.Check(
                sim.Enemies[0].Health.Current < hpAfterFirst,
                "player_cooldown_expires",
                "after cooldown ticks down the player can attack again",
                $"hp < {hpAfterFirst}",
                sim.Enemies[0].Health.Current,
                sim.Tick,
                new Dictionary<string, object>
                {
                    ["hpAfterFirst"] = hpAfterFirst,
                    ["hpNow"] = sim.Enemies[0].Health.Current,
                    ["Player.cooldownRemaining"] = sim.Player.CooldownRemaining,
                },
                new[] { "GameSimulation.TickCooldowns", "GameSimulation.PlayerAttack" });
        }

        [Test]
        public void EnemyChasesPlayerWhenOutOfContact()
        {
            var sim = new GameSimulation(Arena(c =>
            {
                c.EnemyPositions.Add(new Vec2(5f, 0f));
            }));
            float d0 = Vec2.Distance(sim.Enemies[0].Position, sim.Player.Position);
            for (var i = 0; i < 5; i++)
            {
                sim.Step(Vec2.Zero, false);
            }
            float d1 = Vec2.Distance(sim.Enemies[0].Position, sim.Player.Position);
            Keypoint.Check(
                d1 < d0 - 0.5f,
                "enemy_chases_player",
                "an enemy away from the player moves closer each tick",
                $"distance < {d0 - 0.5f:0.##}",
                $"{d1:0.##}",
                sim.Tick,
                new Dictionary<string, object>
                {
                    ["Enemy0.pos"] = sim.Enemies[0].Position,
                    ["Enemy0.speed"] = sim.Enemies[0].Speed,
                    ["d0"] = d0,
                    ["d1"] = d1,
                },
                new[] { "GameSimulation.EnemiesAct", "Enemy.prefab" });
        }

        [Test]
        public void PlayerMovementMatchesInputDirection()
        {
            var sim = new GameSimulation(Arena(_ => { }));
            sim.Step(new Vec2(1f, 0f), false);
            Keypoint.Check(
                Math.Abs(sim.Player.Position.X - sim.Player.Speed * sim.Dt) < 1e-3f && Math.Abs(sim.Player.Position.Y) < 1e-3f,
                "player_moves_in_input_direction",
                "stepping with (+1, 0) moves the player +Speed*Dt on X",
                $"({sim.Player.Speed * sim.Dt:0.##}, 0)",
                sim.Player.Position,
                sim.Tick,
                new Dictionary<string, object>
                {
                    ["Player.pos"] = sim.Player.Position,
                    ["Player.speed"] = sim.Player.Speed,
                },
                new[] { "GameSimulation.Step", "Vec2.Normalized" });
        }

        [Test]
        public void Vec2DistanceAndNormalizationAreAccurate()
        {
            float dist = Vec2.Distance(new Vec2(0f, 0f), new Vec2(3f, 4f));
            var n = new Vec2(3f, 4f).Normalized;
            Keypoint.Check(
                Math.Abs(dist - 5f) < 1e-3f && Math.Abs(n.X - 0.6f) < 1e-3f && Math.Abs(n.Y - 0.8f) < 1e-3f,
                "vec2_math_accurate",
                "Vec2.Distance((0,0),(3,4)) must be 5 and Normalized must be (0.6, 0.8)",
                "dist=5 norm=(0.6, 0.8)",
                $"dist={dist:0.###} norm={n}",
                0,
                new Dictionary<string, object> { ["dist"] = dist, ["norm"] = n },
                new[] { "Vec2.Distance", "Vec2.Normalized" });
        }

        [Test]
        public void SceneViewSyncUpdatesCoinAndPlayer()
        {
            EditorSceneManager.OpenScene(TestConfig.MainScene, OpenSceneMode.Single);
            var gm = UnityEngine.Object.FindObjectOfType<GameManager>();
            Assert.That(gm, Is.Not.Null);
            var startMethod = typeof(GameManager).GetMethod("Start", BindingFlags.Instance | BindingFlags.NonPublic);
            Assert.That(startMethod, Is.Not.Null);
            startMethod.Invoke(gm, null);
            try
            {
                gm.Player.UseKeyboard = false;
                var coin = gm.Simulation.Coins[0];
                gm.Simulation.Player.Position = coin.Position;
                gm.Player.MoveInput = Vector2.zero;
                gm.StepOnce();
                var coinGo = GameObject.Find(coin.Name);
                bool playerSynced = Vector3.Distance(gm.Player.transform.position, new Vector3(gm.Simulation.Player.Position.X, gm.Simulation.Player.Position.Y, 0f)) < 1e-3f;
                bool coinHidden = coinGo == null || !coinGo.activeSelf;
                Keypoint.Check(
                    !coin.Active && coinHidden && playerSynced,
                    "scene_view_sync",
                    "GameManager.StepOnce must sync Player transform and hide collected coin GameObject",
                    "coin.Active=False coinHidden=True playerSynced=True",
                    $"coin.Active={coin.Active} coinHidden={coinHidden} playerSynced={playerSynced}",
                    gm.Simulation.Tick,
                    new Dictionary<string, object>
                    {
                        ["coin.Active"] = coin.Active,
                        ["coinHidden"] = coinHidden,
                        ["playerSynced"] = playerSynced,
                    },
                    new[] { "GameManager.StepOnce", "GameManager.SyncViews" });
            }
            finally
            {
                EditorSceneManager.OpenScene(TestConfig.MainScene, OpenSceneMode.Single);
            }
        }
    }
}
