using CoinArena.Core;
using NUnit.Framework;

namespace CoinArena.Tests.Hidden
{
    /// <summary>
    /// Outer evaluator. Never present in the agent workspace; copied in only after the agent stops.
    /// Uses different scenarios from the visible keypoints so that overfitting to them does not pass.
    /// </summary>
    public class HiddenTests
    {
        private static GameConfig Empty()
        {
            var cfg = TestConfig.Load().Clone();
            cfg.CoinPositions.Clear();
            cfg.EnemyPositions.Clear();
            cfg.PlayerStart = Vec2.Zero;
            return cfg;
        }

        [Test]
        public void ConfigMatchesDesignSpec()
        {
            var cfg = TestConfig.Load();
            Assert.That(cfg.CoinValue, Is.EqualTo(GameSpec.CoinValue), "Coin value");
            Assert.That(cfg.PlayerMaxHp, Is.EqualTo(GameSpec.PlayerMaxHp), "Player max hp");
            Assert.That(cfg.EnemyAttack, Is.EqualTo(GameSpec.EnemyAttack), "Enemy attack");
        }

        [Test]
        public void TwoCoinsGiveTwoPoints()
        {
            var cfg = Empty();
            cfg.TargetScore = 10;
            cfg.CoinPositions.Add(new Vec2(1f, 0f));
            cfg.CoinPositions.Add(new Vec2(2f, 0f));
            var sim = new GameSimulation(cfg);
            for (var i = 0; i < 6; i++)
            {
                sim.Step(new Vec2(1f, 0f), false);
            }

            Assert.That(sim.Score.Score, Is.EqualTo(2 * GameSpec.CoinValue));
        }

        [Test]
        public void CoinOnContactBoundaryIsCollected()
        {
            var cfg = Empty();
            cfg.TargetScore = 10;
            cfg.CoinPositions.Add(new Vec2(cfg.PlayerRadius + cfg.CoinRadius, 0f));
            cfg.CoinPositions.Add(new Vec2(3f, 3f));
            var sim = new GameSimulation(cfg);
            sim.Step(Vec2.Zero, false);
            Assert.That(sim.Coins[0].Active, Is.False, "coin touching the player must be collected");
            Assert.That(sim.Coins[1].Active, Is.True, "distant coin must stay");
        }

        [Test]
        public void ArmorReducesDamageButNeverBelowOne()
        {
            Assert.That(CombatRules.ComputeDamage(10, 3), Is.EqualTo(7));
            Assert.That(CombatRules.ComputeDamage(2, 5), Is.EqualTo(1));
        }

        [Test]
        public void HealthClampsAtZeroAndDies()
        {
            var hp = new HealthModel(40);
            hp.TakeDamage(1000);
            Assert.That(hp.Current, Is.EqualTo(0));
            Assert.That(hp.IsDead, Is.True);
        }

        [Test]
        public void EnemyCooldownLimitsHitRate()
        {
            var cfg = Empty();
            cfg.EnemyPositions.Add(new Vec2(0.9f, 0f));
            var sim = new GameSimulation(cfg);
            for (var i = 0; i < 15; i++)
            {
                sim.Step(Vec2.Zero, false);
            }

            var hits = (cfg.PlayerMaxHp - sim.Player.Health.Current) / CombatRules.ComputeDamage(cfg.EnemyAttack, cfg.PlayerArmor);
            Assert.That(hits, Is.InRange(1, 2));
        }

        [Test]
        public void ReachingTargetWinsAndNotBefore()
        {
            var cfg = Empty();
            cfg.TargetScore = 2;
            cfg.CoinPositions.Add(new Vec2(0.1f, 0f));
            cfg.CoinPositions.Add(new Vec2(2f, 0f));
            var sim = new GameSimulation(cfg);
            sim.Step(Vec2.Zero, false);
            Assert.That(sim.State, Is.EqualTo(GameState.Running), "one coin is not enough");
            for (var i = 0; i < 6; i++)
            {
                sim.Step(new Vec2(1f, 0f), false);
            }

            Assert.That(sim.State, Is.EqualTo(GameState.Won));
        }

        [Test]
        public void PlayerLosesWhenKilled()
        {
            var cfg = Empty();
            cfg.EnemyAttack = 1000;
            cfg.EnemyPositions.Add(new Vec2(0.5f, 0f));
            var sim = new GameSimulation(cfg);
            sim.Step(Vec2.Zero, false);
            Assert.That(sim.State, Is.EqualTo(GameState.Lost));
        }

        [Test]
        public void DeadCharactersCannotAttack()
        {
            Assert.That(CombatRules.CanAttack(false, 0f), Is.False);
            Assert.That(CombatRules.CanAttack(true, 0f), Is.True);

            var cfg = Empty();
            cfg.EnemyMaxHp = 5;
            cfg.EnemyPositions.Add(new Vec2(0.6f, 0f));
            cfg.EnemyPositions.Add(new Vec2(-0.6f, 0f));
            var sim = new GameSimulation(cfg);
            foreach (var e in sim.Enemies)
            {
                e.Health.TakeDamage(5);
            }

            sim.Step(Vec2.Zero, false);
            Assert.That(sim.Player.Health.Current, Is.EqualTo(cfg.PlayerMaxHp));
        }

        [Test]
        public void PlayerMovesAtConfiguredSpeed()
        {
            var cfg = Empty();
            var sim = new GameSimulation(cfg);
            for (var i = 0; i < 10; i++)
            {
                sim.Step(new Vec2(0f, 1f), false);
            }

            Assert.That(sim.Player.Position.Y, Is.EqualTo(cfg.PlayerSpeed * 1f).Within(1e-3f));
        }

        [Test]
        public void PlayerAttackKillsEnemy()
        {
            var cfg = Empty();
            cfg.EnemyAttack = 0;
            cfg.EnemyMaxHp = 20;
            cfg.EnemyPositions.Add(new Vec2(1f, 0f));
            var sim = new GameSimulation(cfg);
            for (var i = 0; i < 12; i++)
            {
                sim.Step(Vec2.Zero, true);
            }

            Assert.That(sim.Enemies[0].Health.IsDead, Is.True);
        }
    }
}
