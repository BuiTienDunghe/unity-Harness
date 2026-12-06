// Design values of the original game that the keypoint tests check against. They come from the
// unmodified project (prefab and scene values, measured behaviour on 2026-12-04) and are the
// intended behaviour: a test never reads them back from the assets it is checking.
using System.Collections.Generic;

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

        public static readonly string[] MiddleBlocks =
        {
            "Middle", "Middle_1", "Middle_2", "Middle_3", "Middle_4", "Middle_5", "Middle_6", "Middle_7",
            "Middle_8", "Middle_9", "Middle_10", "Middle_11", "Middle_12", "Middle_13", "Middle_14", "Middle_15",
        };

        /// <summary>Hazards, coins and chests of each terrain block prefab. Blocks hold copies, not nested prefabs.</summary>
        public static readonly Dictionary<string, BlockContents> Blocks = new Dictionary<string, BlockContents>
        {
            ["Start"] = new BlockContents { Waters = 1, Coins = 2 },
            ["Middle"] = new BlockContents { Spikes = 1, Coins = 1 },
            ["Middle_1"] = new BlockContents { Maces = 1, Coins = 3 },
            ["Middle_2"] = new BlockContents { Spikes = 4, Coins = 4 },
            ["Middle_3"] = new BlockContents { Coins = 1 },
            ["Middle_4"] = new BlockContents { Saws = 2, Waters = 1, Spikes = 1, Coins = 6 },
            ["Middle_5"] = new BlockContents { Saws = 6, Waters = 1, Spikes = 1, Coins = 3 },
            ["Middle_6"] = new BlockContents { Saws = 1, Waters = 5, Spikes = 1, Coins = 8, Chests = 1 },
            ["Middle_7"] = new BlockContents { Saws = 4, Spikes = 3, Coins = 5 },
            ["Middle_8"] = new BlockContents { Saws = 7, Waters = 3, Spikes = 1, Coins = 9 },
            ["Middle_9"] = new BlockContents { Saws = 2, Waters = 9, Coins = 8, Chests = 1 },
            ["Middle_10"] = new BlockContents { Saws = 6, Waters = 2, Coins = 5 },
            ["Middle_11"] = new BlockContents { Saws = 3, Waters = 3, Maces = 2, Coins = 9 },
            ["Middle_12"] = new BlockContents { Saws = 5, Waters = 4, Coins = 4 },
            ["Middle_13"] = new BlockContents { Saws = 1, Waters = 1, Coins = 4 },
            ["Middle_14"] = new BlockContents { Waters = 1, Maces = 1, Chests = 1 },
            ["Middle_15"] = new BlockContents { Maces = 4 },
        };

        /// <summary>Coins a chest inside a block drops (m_MinimumCoins 4, m_MaximumCoins 6).</summary>
        public static readonly CoinRange BlockChest = new CoinRange(4, 6);
    }
}
