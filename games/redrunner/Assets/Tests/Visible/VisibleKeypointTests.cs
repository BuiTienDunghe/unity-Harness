// Visible behaviour tests of RedRunner. They check gameplay rules (keypoints) in small scenarios;
// a failing test prints a line starting with KEYPOINT_FAILED that names the rule, the expected
// behaviour and the observed state of the game.
using System.Collections;
using NUnit.Framework;
using RedRunner.TestKit;
using UnityEngine.TestTools;

namespace RedRunner.Tests.Visible
{
    [Timeout(300000)]
    public class VisibleKeypointTests : RedRunnerKeypoints
    {
        // What the two blocks used below hold, and the coins a chest in a block drops.
        static readonly Spec.BlockContents Middle4 = new Spec.BlockContents { Saws = 2, Waters = 1, Spikes = 1, Coins = 6 };
        static readonly Spec.BlockContents Middle9 = new Spec.BlockContents { Saws = 2, Waters = 9, Coins = 8, Chests = 1 };
        static readonly Spec.CoinRange BlockChest = new Spec.CoinRange(4, 6);

        [UnityTest] public IEnumerator Run_StartsAtRunSpeedAndAccelerates() { yield return RunAcceleratesWithinCap(); }
        [UnityTest] public IEnumerator Jump_ReachesDesignHeight() { yield return JumpReachesDesignHeight(); }
        [UnityTest] public IEnumerator Death_OpensEndScreenAfterDelay() { yield return DeathOpensEndScreenAfterDelay(); }
        [UnityTest] public IEnumerator BlockHazards_KillOnContact_Middle4() { yield return BlockHazardsKill("Middle_4", Middle4); }
        [UnityTest] public IEnumerator BlockCoins_CollectedOnce_Middle4() { yield return BlockCoinsCollectedOnce("Middle_4", Middle4); }
        [UnityTest] public IEnumerator BlockChest_DropsCoins_Middle9() { yield return BlockChestDropsCoins("Middle_9", Middle9, BlockChest, new[] { 1 }); }
        [UnityTest] public IEnumerator Terrain_StaysAhead_Seed1() { yield return TerrainStaysAhead(1); }
        [UnityTest] public IEnumerator Score_FollowsFurthestDistance() { yield return ScoreFollowsFurthestDistance(); }
    }
}
