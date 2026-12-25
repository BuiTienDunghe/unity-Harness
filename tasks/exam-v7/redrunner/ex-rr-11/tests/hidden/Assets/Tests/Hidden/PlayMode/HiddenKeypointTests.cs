// Hidden behaviour tests of the RedRunner task set. They run the scenarios of RedRunner.TestKit
// (visible to agents) one case per block, chest and seed, so a grade names the exact case that
// failed, and add two scenarios agents do not see. The visible suite runs the same scenarios as a
// few coarse tests whose names do not tell which block failed.
using System.Collections;
using System.Collections.Generic;
using System.Linq;
using NUnit.Framework;
using RedRunner.Collectables;
using RedRunner.Enemies;
using RedRunner.TerrainGeneration;
using RedRunner.TestKit;
using RedRunner.Utilities;
using UnityEngine;
using UnityEngine.TestTools;

namespace RedRunner.Tests.Hidden
{
    /// <summary>Values only the hidden tests use.</summary>
    public static class HiddenSpec
    {
        /// <summary>One hazard of each kind, taken from a block that holds it: "Type@Block".</summary>
        public static readonly string[] HazardSamples = { "Saw@Middle_4", "Spike@Middle_4", "Water@Middle_9", "Mace@Middle_1" };
    }

    [Timeout(300000)]
    public class HiddenKeypointTests : RedRunnerKeypoints
    {
        static readonly string[] HazardBlocks = Spec.Blocks.Where(kv => kv.Value.Hazards > 0).Select(kv => kv.Key).ToArray();
        static readonly string[] CoinBlocks = Spec.Blocks.Where(kv => kv.Value.Coins > 0).Select(kv => kv.Key).ToArray();
        static readonly string[] ChestBlocks = Spec.Blocks.Where(kv => kv.Value.Chests > 0).Select(kv => kv.Key).ToArray();
        static readonly string[] HazardSamples = HiddenSpec.HazardSamples;
        static readonly int[] TerrainSeeds = { 1, 2, 3 };
        static readonly int[] ChestSeeds = { 1, 2, 3, 4, 5, 6 };

        [UnityTest] public IEnumerator Run_StartsAtRunSpeedAndAccelerates() { yield return RunAcceleratesWithinCap(); }
        [UnityTest] public IEnumerator Run_FacesMoveDirection() { yield return RunFacesMoveDirection(); }
        [UnityTest] public IEnumerator Jump_ReachesDesignHeight() { yield return JumpReachesDesignHeight(); }
        [UnityTest] public IEnumerator Jump_OnlyFromGround() { yield return JumpOnlyFromGround(); }
        [UnityTest] public IEnumerator Fall_BelowLevelKills() { yield return FallBelowLevelKills(); }
        [UnityTest] public IEnumerator Death_OpensEndScreenAfterDelay() { yield return DeathOpensEndScreenAfterDelay(); }
        [UnityTest] public IEnumerator Restart_RestoresRun() { yield return RestartRestoresRun(); }
        [UnityTest] public IEnumerator Restart_AfterLongRunIsClean() { yield return RestartAfterLongRunIsClean(); }

        [UnityTest]
        public IEnumerator BlockHazards_KillOnContact([ValueSource(nameof(HazardBlocks))] string block)
        {
            yield return BlockHazardsKill(block, Spec.Blocks[block]);
        }

        [UnityTest]
        public IEnumerator Hazard_HarmlessWithoutContact([ValueSource(nameof(HazardSamples))] string sample)
        {
            yield return HazardHarmlessWithoutContact(sample);
        }

        [UnityTest]
        public IEnumerator BlockCoins_CollectedOnce([ValueSource(nameof(CoinBlocks))] string block)
        {
            yield return BlockCoinsCollectedOnce(block, Spec.Blocks[block]);
        }

        [UnityTest]
        public IEnumerator BlockChest_DropsCoins([ValueSource(nameof(ChestBlocks))] string block)
        {
            yield return BlockChestDropsCoins(block, Spec.Blocks[block], Spec.BlockChest, ChestSeeds);
        }

        [UnityTest] public IEnumerator ChestCoins_CanBeCollected() { yield return ChestCoinsCanBeCollected("Middle_6"); }

        [UnityTest]
        public IEnumerator Terrain_StaysAhead([ValueSource(nameof(TerrainSeeds))] int seed)
        {
            yield return TerrainStaysAhead(seed);
        }

        [UnityTest] public IEnumerator Terrain_UsesEveryMiddleBlock() { yield return TerrainUsesEveryMiddleBlock(new[] { 1, 2, 3, 4, 5 }); }
        [UnityTest] public IEnumerator Score_FollowsFurthestDistance() { yield return ScoreFollowsFurthestDistance(); }

        // --- scenarios only the hidden suite runs -------------------------------------------------

        /// <summary>The character moves and faces the way the player steers.</summary>
        IEnumerator RunFacesMoveDirection()
        {
            yield return Settle();
            float x0 = Body.position.x;
            Hold("Horizontal", -1f);
            yield return Frames(20);
            Check(Body.velocity.x <= -(Spec.RunSpeed - 0.2f) && Body.position.x < x0 - 1f, "steer_left",
                "holding left does not move the character left", "vx <= " + R(-(Spec.RunSpeed - 0.2f)) + " and x < " + R(x0 - 1f),
                "vx=" + R(Body.velocity.x) + " x=" + R(Body.position.x), Frame, State());
            Check(Character.transform.localScale.x < 0f, "face_left", "the character does not face left when moving left",
                "localScale.x < 0", R(Character.transform.localScale.x), Frame, State());
            float x1 = Body.position.x;
            Hold("Horizontal", 1f);
            yield return Frames(20);
            Check(Body.velocity.x >= Spec.RunSpeed - 0.2f && Body.position.x > x1 + 1f, "steer_right",
                "holding right does not move the character right", "vx >= " + R(Spec.RunSpeed - 0.2f) + " and x > " + R(x1 + 1f),
                "vx=" + R(Body.velocity.x) + " x=" + R(Body.position.x), Frame, State());
            Check(Character.transform.localScale.x > 0f, "face_right", "the character does not face right when moving right",
                "localScale.x > 0", R(Character.transform.localScale.x), Frame, State());
        }

        /// <summary>
        /// A hazard whose sprite is 0.3 units from the character's collider does not kill it: hazards
        /// kill only on contact with what the player sees. The hazard is taken out of a copy of its
        /// block and set down on the Start block next to the resting character, its path follower off.
        /// </summary>
        IEnumerator HazardHarmlessWithoutContact(string sample)
        {
            string[] parts = sample.Split('@');
            yield return Settle();
            GameObject copy = Spawn(BlocksFolder + parts[1] + ".prefab", new Vector2(FarX, FarY));
            yield return Frames(1);
            Enemy hazard = copy.GetComponentsInChildren<Enemy>(true).First(e => e.GetType().Name == parts[0]);
            foreach (PathFollower follower in hazard.GetComponentsInChildren<PathFollower>(true))
            {
                follower.enabled = false;
            }
            hazard.transform.SetParent(null, true);
            Bounds hb = Visual(hazard.gameObject);
            Bounds cb = Character.Collider2D.bounds;
            hazard.transform.position += new Vector3(cb.max.x + 0.3f - hb.min.x, Spec.StartGroundTop + 0.02f - hb.min.y, 0f);
            yield return Always("hazard_needs_contact", "a hazard kills the character without touching it", 60, () => !Dead,
                "alive with the sprite of the " + sample + " 0.3 units away", () => "dead", null);
        }

        static Bounds Visual(GameObject go)
        {
            SpriteRenderer[] sprites = go.GetComponentsInChildren<SpriteRenderer>(false);
            Bounds b = sprites[0].bounds;
            foreach (SpriteRenderer r in sprites)
            {
                b.Encapsulate(r.bounds);
            }
            return b;
        }

    }
}
