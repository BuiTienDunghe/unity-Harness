using System.Collections.Generic;
using CoinArena.Core;
using NUnit.Framework;

namespace CoinArena.Tests
{
    /// <summary>
    /// Internal verifier the agent may run. Each test checks one gameplay keypoint on a
    /// simulation built from the project's real assets.
    /// </summary>
    public class VisibleKeypointTests
    {
        private static GameConfig Arena(System.Action<GameConfig> tweak)
        {
            var cfg = TestConfig.Load().Clone();
            cfg.CoinPositions.Clear();
            cfg.EnemyPositions.Clear();
            cfg.PlayerStart = Vec2.Zero;
            tweak(cfg);
            return cfg;
        }

        [Test]
        public void ConfigLoadsFromScene()
        {
            var cfg = TestConfig.Load();
            Assert.That(cfg, Is.Not.Null);
        }

        [Test]
        public void CoinTouchedByPlayerAddsScore()
        {
            var sim = new GameSimulation(Arena(c => c.CoinPositions.Add(new Vec2(0.5f, 0f))));
            sim.Step(Vec2.Zero, false);
            Keypoint.Check(
                sim.Score.Score == GameSpec.CoinValue,
                "coin_pickup_adds_score",
                "touching a coin adds its value to the score",
                GameSpec.CoinValue,
                sim.Score.Score,
                sim.Tick,
                new Dictionary<string, object>
                {
                    ["Player.position"] = sim.Player.Position,
                    ["Coin0.position"] = sim.Coins[0].Position,
                    ["Coin0.active"] = sim.Coins[0].Active,
                    ["Coin.value"] = sim.Coins[0].Value,
                    ["ScoreModel.Score"] = sim.Score.Score
                },
                new[] { "CollisionRules.Overlaps", "ScoreModel.AddCoin", "GameSimulation.CollectCoins" });
        }

        [Test]
        public void FarCoinIsNotCollected()
        {
            var sim = new GameSimulation(Arena(c => c.CoinPositions.Add(new Vec2(6f, 0f))));
            sim.Step(Vec2.Zero, false);
            Keypoint.Check(
                sim.Coins[0].Active,
                "far_coin_not_collected",
                "a coin 6 units away is not collected",
                "Coin0.active=True",
                "Coin0.active=" + sim.Coins[0].Active,
                sim.Tick,
                new Dictionary<string, object>
                {
                    ["Player.position"] = sim.Player.Position,
                    ["Coin0.position"] = sim.Coins[0].Position,
                    ["distance"] = Vec2.Distance(sim.Player.Position, sim.Coins[0].Position)
                },
                new[] { "CollisionRules.Overlaps", "GameSimulation.CollectCoins" });
        }

        [Test]
        public void EnemyHitDealsDamage()
        {
            var sim = new GameSimulation(Arena(c => c.EnemyPositions.Add(new Vec2(0.8f, 0f))));
            sim.Step(Vec2.Zero, false);
            var expected = GameSpec.PlayerMaxHp - GameSpec.EnemyAttack;
            Keypoint.Check(
                sim.Player.Health.Current == expected,
                "enemy_hit_deals_damage",
                "one enemy hit removes (enemy attack - player armor) hp",
                expected,
                sim.Player.Health.Current,
                sim.Tick,
                new Dictionary<string, object>
                {
                    ["Enemy.attack"] = sim.Enemies[0].Attack,
                    ["Health.armor@Player"] = sim.Player.Armor,
                    ["Health.current@Player"] = sim.Player.Health.Current
                },
                new[] { "CombatRules.ComputeDamage", "HealthModel.TakeDamage", "GameSimulation.EnemiesAct" });
        }

        [Test]
        public void EnemyRespectsCooldown()
        {
            var sim = new GameSimulation(Arena(c => c.EnemyPositions.Add(new Vec2(0.8f, 0f))));
            for (var i = 0; i < 5; i++)
            {
                sim.Step(Vec2.Zero, false);
            }

            var hits = (GameSpec.PlayerMaxHp - sim.Player.Health.Current) / System.Math.Max(1, GameSpec.EnemyAttack);
            Keypoint.Check(
                hits == 1,
                "enemy_respects_cooldown",
                "an enemy with a 1s cooldown hits at most once in 0.5s",
                1,
                hits,
                sim.Tick,
                new Dictionary<string, object>
                {
                    ["Enemy.attackCooldown"] = sim.Enemies[0].Cooldown,
                    ["Enemy0.cooldownRemaining"] = sim.Enemies[0].CooldownRemaining,
                    ["Health.current@Player"] = sim.Player.Health.Current
                },
                new[] { "CombatRules.CanAttack", "GameSimulation.EnemiesAct", "GameSimulation.TickCooldowns" });
        }

        [Test]
        public void HealthNeverNegative()
        {
            var hp = new HealthModel(GameSpec.PlayerMaxHp);
            hp.TakeDamage(GameSpec.PlayerMaxHp + 50);
            Keypoint.Check(
                hp.Current == 0,
                "health_clamped_at_zero",
                "health never drops below zero",
                0,
                hp.Current,
                0,
                new Dictionary<string, object> { ["damage"] = GameSpec.PlayerMaxHp + 50 },
                new[] { "HealthModel.TakeDamage" });
        }

        [Test]
        public void CollectingTargetCoinsWins()
        {
            var sim = new GameSimulation(Arena(c =>
            {
                c.TargetScore = GameSpec.TargetScore;
                for (var i = 0; i < GameSpec.TargetScore; i++)
                {
                    c.CoinPositions.Add(new Vec2(0.2f * i, 0f));
                }
            }));
            sim.Step(Vec2.Zero, false);
            Keypoint.Check(
                sim.State == GameState.Won,
                "target_score_wins",
                "reaching the target score ends the round as Won",
                GameState.Won,
                sim.State,
                sim.Tick,
                new Dictionary<string, object>
                {
                    ["ScoreModel.Score"] = sim.Score.Score,
                    ["GameManager.targetScore"] = sim.Config.TargetScore
                },
                new[] { "WinRules.IsWon", "GameSimulation.Step" });
        }

        [Test]
        public void DeadEnemyCannotAttack()
        {
            var sim = new GameSimulation(Arena(c =>
            {
                c.EnemyPositions.Add(new Vec2(0.8f, 0f));
                c.EnemyMaxHp = 1;
            }));
            sim.Enemies[0].Health.TakeDamage(1);
            var before = sim.Player.Health.Current;
            sim.Step(Vec2.Zero, false);
            Keypoint.Check(
                sim.Player.Health.Current == before,
                "dead_cannot_attack",
                "a dead character cannot attack",
                before,
                sim.Player.Health.Current,
                sim.Tick,
                new Dictionary<string, object>
                {
                    ["Enemy0.dead"] = sim.Enemies[0].Health.IsDead,
                    ["Health.current@Player"] = sim.Player.Health.Current
                },
                new[] { "CombatRules.CanAttack", "GameSimulation.EnemiesAct" });
        }
    }
}
