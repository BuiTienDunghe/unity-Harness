using System.Reflection;
using CoinArena.Core;
using NUnit.Framework;

namespace CoinArena.Tests.Hidden
{
    public class BenchV9BoundsFeatureHiddenTests
    {
        [Test]
        public void HiddenFeature_BothPlayerAndEnemiesClampedOnBothAxes()
        {
            var field = typeof(GameConfig).GetField("ArenaHalfExtent");
            Assert.That(field, Is.Not.Null, "GameConfig.ArenaHalfExtent missing");
            Assert.That((float)field.GetValue(new GameConfig()), Is.EqualTo(0f).Within(1e-6f),
                "default ArenaHalfExtent must be 0f (unbounded)");

            var cfg = TestConfig.Load().Clone();
            cfg.CoinPositions.Clear();
            cfg.EnemyPositions.Clear();
            cfg.PlayerStart = new Vec2(-2f, -2f);
            cfg.EnemyAttack = 0;
            cfg.EnemyPositions.Add(new Vec2(5f, -5f));
            field.SetValue(cfg, 2.5f);

            var sim = new GameSimulation(cfg);
            for (var i = 0; i < 12; i++)
            {
                sim.Step(new Vec2(-1f, -1f), false);
            }
            Assert.That(sim.Player.Position.X, Is.EqualTo(-2.5f).Within(1e-3f), "player min X clamped");
            Assert.That(sim.Player.Position.Y, Is.EqualTo(-2.5f).Within(1e-3f), "player min Y clamped");
            Assert.That(sim.Enemies[0].Position.X, Is.InRange(-2.501f, 2.501f), "enemy X clamped");
            Assert.That(sim.Enemies[0].Position.Y, Is.InRange(-2.501f, 2.501f), "enemy Y clamped");
        }
    }
}
