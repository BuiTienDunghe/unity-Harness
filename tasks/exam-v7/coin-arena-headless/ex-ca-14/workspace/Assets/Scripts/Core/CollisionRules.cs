namespace CoinArena.Core
{
    public static class CollisionRules
    {
        /// <summary>Two circles touch when the distance between centres is at most the sum of radii.</summary>
        public static bool Overlaps(Vec2 a, float radiusA, Vec2 b, float radiusB)
        {
            return Vec2.Distance(a, b) <= radiusA + radiusB;
        }
    }
}
