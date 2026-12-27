using System.Reflection;
using CoinArena.Core;
using NUnit.Framework;

namespace CoinArena.Tests.Hidden
{
    public class BenchV9HealFeatureHiddenTests
    {
        [Test]
        public void HiddenFeature_HealEdgeCasesAndNonLethalNoHeal()
        {
            var heal = typeof(HealthModel).GetMethod("Heal", new[] { typeof(int) });
            var field = typeof(GameConfig).GetField("KillHealAmount");
            Assert.That(heal, Is.Not.Null, "HealthModel.Heal(int) missing");
            Assert.That(field, Is.Not.Null, "GameConfig.KillHealAmount missing");

            // Default KillHealAmount must be 0 so original rules are untouched.
            var fresh = new GameConfig();
            Assert.That((int)field.GetValue(fresh), Is.EqualTo(0), "default KillHealAmount must be 0");

            // Negative or zero heal must be ignored.
            var hp = new HealthModel(80);
            hp.TakeDamage(30);
            heal.Invoke(hp, new object[] { 0 });
            heal.Invoke(hp, new object[] { -25 });
            Assert.That(hp.Current, Is.EqualTo(50), "non-positive heal must not change Current");

            // Non-lethal hit must NOT trigger kill heal; lethal hit DOES trigger and clamps at Max.
            var cfg = TestConfig.Load().Clone();
            cfg.CoinPositions.Clear();
            cfg.EnemyPositions.Clear();
            cfg.PlayerStart = Vec2.Zero;
            cfg.EnemyAttack = 0;
            cfg.EnemySpeed = 0f;
            cfg.EnemyMaxHp = 20;
            cfg.EnemyPositions.Add(new Vec2(1.4f, 0f));
            field.SetValue(cfg, 25);

            var sim = new GameSimulation(cfg);
            sim.Player.Health.TakeDamage(10); // 90/100
            sim.Step(Vec2.Zero, true); // Enemy 20 -> 10 (still alive)
            Assert.That(sim.Enemies[0].Health.IsDead, Is.False);
            Assert.That(sim.Player.Health.Current, Is.EqualTo(90), "non-lethal hit must not heal");

            for (var i = 0; i < 6; i++)
            {
                sim.Step(Vec2.Zero, true); // second hit kills enemy -> +25 clamped to 100
            }
            Assert.That(sim.Enemies[0].Health.IsDead, Is.True);
            Assert.That(sim.Player.Health.Current, Is.EqualTo(100), "lethal hit heals and clamps to Max");
        }
    }
}
