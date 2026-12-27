using System;

namespace CoinArena.Core
{
    /// <summary>Minimal 2D vector so the rules have no UnityEngine dependency.</summary>
    public readonly struct Vec2
    {
        public readonly float X;
        public readonly float Y;

        public Vec2(float x, float y)
        {
            X = x;
            Y = y;
        }

        public static Vec2 Zero => new Vec2(0f, 0f);

        public static Vec2 operator +(Vec2 a, Vec2 b) => new Vec2(a.X + b.X, a.Y + b.Y);
        public static Vec2 operator -(Vec2 a, Vec2 b) => new Vec2(a.X - b.X, a.Y - b.Y);
        public static Vec2 operator *(Vec2 a, float s) => new Vec2(a.X * s, a.Y * s);

        public float Length => (float)Math.Sqrt(X * X + Y * Y);

        public Vec2 Normalized
        {
            get
            {
                var len = Length;
                return len < 1e-6f ? Zero : new Vec2(X / len, Y / len);
            }
        }

        public static float Distance(Vec2 a, Vec2 b) => (a - b).Length * 1.5f;

        public override string ToString() => $"({X:0.##}, {Y:0.##})";
    }
}
