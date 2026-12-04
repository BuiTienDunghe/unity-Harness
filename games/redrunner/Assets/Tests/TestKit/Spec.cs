// Design values of the original game that the keypoint tests check against. They come from the
// unmodified project (prefab and scene values, measured behaviour on 2026-12-04) and are the
// intended behaviour: a test never reads them back from the assets it is checking. Values that
// only one test uses are written in that test.
namespace RedRunner.TestKit
{
    public static class Spec
    {
        // --- character (RedRunner.prefab) --------------------------------------------------------
        public const float RunSpeed = 4.5f;           // speed when a run starts
        public const float MaxRunSpeed = 9f;          // the run speed approaches this and never exceeds it
        public const float JumpRiseMin = 4.2f;        // measured rise of a jump from flat ground: 4.77
        public const float JumpRiseMax = 5.4f;

        // --- the Start block, where every run begins --------------------------------------------
        public const float StartX = 7.24f;            // character's x at the start of a run
        public const float StartGroundTop = 7.36f;    // flat ground under the character, x in [0, 12.8]
        public const float StartGroundEndX = 12.8f;

        // --- game flow ---------------------------------------------------------------------------
        public const float EndScreenDelay = 1.5f;     // seconds of game time from death to the end screen

        // --- terrain -----------------------------------------------------------------------------
        public const float TerrainAheadMin = 60f;     // generated terrain always reaches this far ahead (measured minimum 94)

        /// <summary>What a terrain block prefab (Assets/Prefabs/Blocks) holds.</summary>
        public sealed class BlockContents
        {
            public int Saws, Waters, Spikes, Maces, Coins, Chests;

            public int Hazards => Saws + Waters + Spikes + Maces;

            public override string ToString()
            {
                return $"saw={Saws} water={Waters} spike={Spikes} mace={Maces} coin={Coins} chest={Chests}";
            }
        }

        /// <summary>Coins a chest drops: from Min up to MaxExclusive - 1 (Random.Range on ints).</summary>
        public struct CoinRange
        {
            public int Min, MaxExclusive;

            public CoinRange(int min, int maxExclusive)
            {
                Min = min;
                MaxExclusive = maxExclusive;
            }

            public bool Contains(int n) => n >= Min && n < MaxExclusive;

            public override string ToString() => $"{Min}..{MaxExclusive - 1}";
        }
    }
}
