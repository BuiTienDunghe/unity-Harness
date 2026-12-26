#if !UNITY_5_3_OR_NEWER
// Headless stand-in for Assets/Tests/Support/TestConfig.cs. Compiled only by the harness's
// dotnet test project, never by Unity. The config JSON is produced by
// harness/backends/headless.py, which mirrors AssetConfigLoader.Build on the serialized assets.
using System;
using System.IO;
using System.Text.Json;
using CoinArena.Core;

namespace CoinArena.Tests
{
    public sealed class HeadlessUnityException : Exception
    {
        private readonly string unityStack;

        public HeadlessUnityException(string type, string message, string stack)
            : base(type + ": " + message)
        {
            unityStack = stack;
        }

        public override string StackTrace => unityStack;
    }

    public static class TestConfig
    {
        public const string MainScene = "Assets/Scenes/Main.unity";

        public static GameConfig Load()
        {
            var path = Environment.GetEnvironmentVariable("HARNESS_ASSET_CONFIG");
            if (string.IsNullOrEmpty(path) || !File.Exists(path))
            {
                throw new InvalidOperationException("HARNESS_ASSET_CONFIG not set; run through the harness");
            }

            using var doc = JsonDocument.Parse(File.ReadAllText(path));
            var root = doc.RootElement;
            if (root.TryGetProperty("error", out var err))
            {
                throw new HeadlessUnityException(
                    err.GetProperty("type").GetString(),
                    err.GetProperty("message").GetString(),
                    err.GetProperty("stack").GetString());
            }

            var c = new GameConfig();
            foreach (var p in root.GetProperty("config").EnumerateObject())
            {
                var f = typeof(GameConfig).GetField(p.Name);
                if (f == null)
                {
                    continue;
                }

                if (f.FieldType == typeof(int)) f.SetValue(c, p.Value.GetInt32());
                else if (f.FieldType == typeof(float)) f.SetValue(c, (float)p.Value.GetDouble());
                else if (f.FieldType == typeof(Vec2)) f.SetValue(c, V(p.Value));
                else if (f.Name == "CoinPositions") foreach (var v in p.Value.EnumerateArray()) c.CoinPositions.Add(V(v));
                else if (f.Name == "EnemyPositions") foreach (var v in p.Value.EnumerateArray()) c.EnemyPositions.Add(V(v));
            }

            return c;
        }

        private static Vec2 V(JsonElement e) => new Vec2((float)e.GetProperty("x").GetDouble(), (float)e.GetProperty("y").GetDouble());
    }
}
#endif
