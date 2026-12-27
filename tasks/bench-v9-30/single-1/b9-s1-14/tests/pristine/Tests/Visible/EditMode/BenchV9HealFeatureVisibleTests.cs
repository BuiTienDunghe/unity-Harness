using System;
using System.Collections.Generic;
using System.Reflection;
using CoinArena.Core;
using NUnit.Framework;

namespace CoinArena.Tests
{
    public class BenchV9HealFeatureVisibleTests
    {
        [Test]
        public void Feature_HealthModelHealClampsAndIgnoresDead()
        {
            var heal = typeof(HealthModel).GetMethod("Heal", new[] { typeof(int) });
            Keypoint.Check(heal != null, "heal_method_exists",
                "HealthModel must expose public void Heal(int amount)",
                "Heal(int)", "missing", 0,
                new Dictionary<string, object>(), new[] { "HealthModel.Heal" });

            var hp = new HealthModel(100);
            hp.TakeDamage(30);
            heal.Invoke(hp, new object[] { 50 });
            Keypoint.Check(hp.Current == 100, "heal_clamps_to_max",
                "Heal must clamp Current at Max", 100, hp.Current, 0,
                new Dictionary<string, object> { ["Current"] = hp.Current }, new[] { "HealthModel.Heal" });

            hp.TakeDamage(200);
            heal.Invoke(hp, new object[] { 20 });
            Keypoint.Check(hp.Current == 0 && hp.IsDead, "heal_ignores_dead",
                "Heal must not revive a dead HealthModel", 0, hp.Current, 0,
                new Dictionary<string, object> { ["Current"] = hp.Current }, new[] { "HealthModel.Heal" });
        }

        [Test]
        public void Feature_KillingEnemyHealsPlayerByKillHealAmount()
        {
            var field = typeof(GameConfig).GetField("KillHealAmount");
            Keypoint.Check(field != null && field.FieldType == typeof(int), "kill_heal_field_exists",
                "GameConfig must expose public int KillHealAmount = 0",
                "int KillHealAmount", field != null ? field.FieldType.Name : "missing", 0,
                new Dictionary<string, object>(), new[] { "GameConfig.KillHealAmount" });

            var cfg = TestConfig.Load().Clone();
            cfg.CoinPositions.Clear();
            cfg.EnemyPositions.Clear();
            cfg.PlayerStart = Vec2.Zero;
            cfg.EnemyAttack = 0;
            cfg.EnemyMaxHp = 10;
            cfg.EnemyPositions.Add(new Vec2(1f, 0f));
            field.SetValue(cfg, 15);

            var sim = new GameSimulation(cfg);
            sim.Player.Health.TakeDamage(40);
            sim.Step(Vec2.Zero, true);
            Keypoint.Check(sim.Enemies[0].Health.IsDead && sim.Player.Health.Current == 75,
                "kill_heals_player",
                "killing an enemy must heal the player by KillHealAmount",
                75, sim.Player.Health.Current, sim.Tick,
                new Dictionary<string, object> { ["hp"] = sim.Player.Health.Current },
                new[] { "GameSimulation.PlayerAttack", "HealthModel.Heal" });
        }
    }
}
