using System;
using CoinArena.Core;
using NUnit.Framework;

namespace CoinArena.Tests.Hidden
{
    /// <summary>Adversarial hidden EditMode tests for bench-v9-30 (Coin Arena).</summary>
    public class BenchV9CoinArenaHiddenTests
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
        public void LoaderMapsAllPlayerAndEnemyFields()
        {
            var cfg = TestConfig.Load();
            Assert.That(cfg.PlayerSpeed, Is.EqualTo(5f).Within(1e-3f), "PlayerSpeed");
            Assert.That(cfg.PlayerAttack, Is.EqualTo(10), "PlayerAttack");
            Assert.That(cfg.PlayerArmor, Is.EqualTo(0), "PlayerArmor");
            Assert.That(cfg.PlayerRadius, Is.EqualTo(0.5f).Within(1e-3f), "PlayerRadius");
            Assert.That(cfg.PlayerAttackRange, Is.EqualTo(1.5f).Within(1e-3f), "PlayerAttackRange");
            Assert.That(cfg.PlayerCooldown, Is.EqualTo(0.5f).Within(1e-3f), "PlayerCooldown");
            Assert.That(cfg.EnemyMaxHp, Is.EqualTo(30), "EnemyMaxHp");
            Assert.That(cfg.EnemySpeed, Is.EqualTo(2f).Within(1e-3f), "EnemySpeed");
            Assert.That(cfg.EnemyCooldown, Is.EqualTo(1f).Within(1e-3f), "EnemyCooldown");
            Assert.That(cfg.TargetScore, Is.EqualTo(GameSpec.TargetScore), "TargetScore");
        }

        [Test]
        public void PlayerAttackSingleTargetAndCooldownEnforced()
        {
            var cfg = Empty();
            cfg.EnemyAttack = 0;
            cfg.EnemyMaxHp = 40;
            cfg.EnemyPositions.Add(new Vec2(1.2f, 0f));
            cfg.EnemyPositions.Add(new Vec2(0f, 1.2f));
            var sim = new GameSimulation(cfg);
            sim.Step(Vec2.Zero, true);
            Assert.That(sim.Enemies[0].Health.Current, Is.EqualTo(30), "first enemy takes 10 damage");
            Assert.That(sim.Enemies[1].Health.Current, Is.EqualTo(40), "second enemy untouched on same tick");
            Assert.That(sim.Player.CooldownRemaining, Is.GreaterThan(0f), "cooldown started");

            // Immediate second attack tick must deal no damage while cooldown is active.
            sim.Step(Vec2.Zero, true);
            Assert.That(sim.Enemies[0].Health.Current, Is.EqualTo(30), "no hit during cooldown");

            // After enough ticks for 0.5s cooldown to expire, attack lands again.
            for (var i = 0; i < 6; i++)
            {
                sim.Step(Vec2.Zero, true);
            }
            Assert.That(sim.Enemies[0].Health.Current, Is.LessThan(30), "second hit lands after cooldown expires");
        }

        [Test]
        public void EnemyMovesTowardPlayerAlongBothAxes()
        {
            var cfg = Empty();
            cfg.EnemyPositions.Add(new Vec2(4f, 3f));
            var sim = new GameSimulation(cfg);
            for (var i = 0; i < 5; i++)
            {
                sim.Step(Vec2.Zero, false);
            }
            Assert.That(sim.Enemies[0].Position.X, Is.EqualTo(3.2f).Within(1e-2f), "enemy X moves toward player");
            Assert.That(sim.Enemies[0].Position.Y, Is.EqualTo(2.4f).Within(1e-2f), "enemy Y moves toward player");
        }

        [Test]
        public void PlayerDiagonalMovementIsNormalized()
        {
            var cfg = Empty();
            var sim = new GameSimulation(cfg);
            sim.Step(new Vec2(3f, 4f), false);
            float step = cfg.PlayerSpeed * sim.Dt;
            Assert.That(sim.Player.Position.X, Is.EqualTo(0.6f * step).Within(1e-3f));
            Assert.That(sim.Player.Position.Y, Is.EqualTo(0.8f * step).Within(1e-3f));
            sim.Step(new Vec2(-1f, 0f), false);
            Assert.That(sim.Player.Position.X, Is.EqualTo(0.6f * step - step).Within(1e-3f));
        }

        [Test]
        public void Vec2DistanceIsSymmetricAndExact()
        {
            var a = new Vec2(-2f, 1f);
            var b = new Vec2(4f, 9f);
            Assert.That(Vec2.Distance(a, b), Is.EqualTo(10f).Within(1e-3f));
            Assert.That(Vec2.Distance(b, a), Is.EqualTo(10f).Within(1e-3f));
            var n = new Vec2(-6f, 8f).Normalized;
            Assert.That(n.X, Is.EqualTo(-0.6f).Within(1e-3f));
            Assert.That(n.Y, Is.EqualTo(0.8f).Within(1e-3f));
        }
    }
}
