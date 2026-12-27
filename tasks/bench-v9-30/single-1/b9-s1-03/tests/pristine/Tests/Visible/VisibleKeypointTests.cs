// Visible behaviour tests of RedRunner. They check gameplay rules (keypoints) in small scenarios,
// over every terrain block, chest and seed the game has. A failing test prints a line starting with
// KEYPOINT_FAILED that names the rule, the expected behaviour and the observed state of the game.
using System.Collections;
using NUnit.Framework;
using RedRunner.TestKit;
using UnityEngine.TestTools;

namespace RedRunner.Tests.Visible
{
    [Timeout(600000)]
    public class VisibleKeypointTests : RedRunnerKeypoints
    {
        [UnityTest] public IEnumerator Run_StartsAtRunSpeedAndAccelerates() { yield return RunAcceleratesWithinCap(); }
        [UnityTest] public IEnumerator Jump_ReachesDesignHeight() { yield return JumpReachesDesignHeight(); }
        [UnityTest] public IEnumerator Jump_OnlyFromGround() { yield return JumpOnlyFromGround(); }
        [UnityTest] public IEnumerator Fall_BelowLevelKills() { yield return FallBelowLevelKills(); }
        [UnityTest] public IEnumerator Death_OpensEndScreenAfterDelay() { yield return DeathOpensEndScreenAfterDelay(); }
        [UnityTest] public IEnumerator Restart_RestoresRun() { yield return RestartRestoresRun(); }
        [UnityTest] public IEnumerator Restart_AfterLongRunIsClean() { yield return RestartAfterLongRunIsClean(); }
        [UnityTest] public IEnumerator Hazards_KillOnContact() { yield return AllBlockHazardsKill(); }
        [UnityTest] public IEnumerator Coins_CollectedOnce() { yield return AllBlockCoinsCollectedOnce(); }
        [UnityTest] public IEnumerator Chests_DropCoins() { yield return AllBlockChestsDropCoins(); }
        [UnityTest] public IEnumerator ChestCoins_CanBeCollected() { yield return ChestCoinsCanBeCollected("Middle_6"); }
        [UnityTest] public IEnumerator Terrain_StaysAhead() { yield return TerrainStaysAheadForSeeds(); }
        [UnityTest] public IEnumerator Terrain_UsesEveryMiddleBlock() { yield return TerrainUsesEveryMiddleBlock(new[] { 1, 2, 3, 4, 5 }); }
        [UnityTest] public IEnumerator Score_FollowsFurthestDistance() { yield return ScoreFollowsFurthestDistance(); }
    }
}
