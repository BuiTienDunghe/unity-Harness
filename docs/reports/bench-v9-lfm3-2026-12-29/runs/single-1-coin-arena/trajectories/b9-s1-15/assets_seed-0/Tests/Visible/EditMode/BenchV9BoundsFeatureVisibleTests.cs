using System;
using System.Collections.Generic;
using System.Reflection;
using CoinArena.Core;
using NUnit.Framework;

namespace CoinArena.Tests
{
    public class BenchV9BoundsFeatureVisibleTests
    {
        [Test]
        public void Feature_PlayerClampedToArenaHalfExtent()
        {
            var field = typeof(GameConfig).GetField("ArenaHalfExtent");
            Keypoint.Check(field != null && field.FieldType == typeof(float), "arena_bounds_field_exists",
                "GameConfig must expose public float ArenaHalfExtent = 0f",
                "float ArenaHalfExtent", field != null ? field.FieldType.Name : "missing", 0,
                new Dictionary<string, object>(), new[] { "GameConfig.ArenaHalfExtent" });

            var cfg = TestConfig.Load().Clone();
            cfg.CoinPositions.Clear();
            cfg.EnemyPositions.Clear();
            cfg.PlayerStart = Vec2.Zero;
            field.SetValue(cfg, 1.0f);

            var sim = new GameSimulation(cfg);
            for (var i = 0; i < 10; i++)
            {
                sim.Step(new Vec2(1f, 0f), false);
            }
            Keypoint.Check(Math.Abs(sim.Player.Position.X - 1.0f) < 1e-3f,
                "player_clamped_positive_x",
                "player X position must not exceed +ArenaHalfExtent",
                1.0f, sim.Player.Position.X, sim.Tick,
                new Dictionary<string, object> { ["Player.pos"] = sim.Player.Position },
                new[] { "GameSimulation.Step" });
        }
    }
}
