// Hidden behaviour tests of the RedRunner task set. They use the fixture and the shared scenarios
// of RedRunner.TestKit (visible to agents) and add scenarios and design values of their own,
// which agents do not see. The suite runs every scenario on every block and seed listed below.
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
    /// <summary>Design values only the hidden tests use (measured on the unmodified project, 2026-12-04).</summary>
    public static class HiddenSpec
    {
        public static readonly string[] MiddleBlocks =
        {
            "Middle", "Middle_1", "Middle_2", "Middle_3", "Middle_4", "Middle_5", "Middle_6", "Middle_7",
            "Middle_8", "Middle_9", "Middle_10", "Middle_11", "Middle_12", "Middle_13", "Middle_14", "Middle_15",
        };

        /// <summary>Hazards, coins and chests of each terrain block prefab. Blocks hold copies, not nested prefabs.</summary>
        public static readonly Dictionary<string, Spec.BlockContents> Blocks = new Dictionary<string, Spec.BlockContents>
        {
            ["Start"] = new Spec.BlockContents { Waters = 1, Coins = 2 },
            ["Middle"] = new Spec.BlockContents { Spikes = 1, Coins = 1 },
            ["Middle_1"] = new Spec.BlockContents { Maces = 1, Coins = 3 },
            ["Middle_2"] = new Spec.BlockContents { Spikes = 4, Coins = 4 },
            ["Middle_3"] = new Spec.BlockContents { Coins = 1 },
            ["Middle_4"] = new Spec.BlockContents { Saws = 2, Waters = 1, Spikes = 1, Coins = 6 },
            ["Middle_5"] = new Spec.BlockContents { Saws = 6, Waters = 1, Spikes = 1, Coins = 3 },
            ["Middle_6"] = new Spec.BlockContents { Saws = 1, Waters = 5, Spikes = 1, Coins = 8, Chests = 1 },
            ["Middle_7"] = new Spec.BlockContents { Saws = 4, Spikes = 3, Coins = 5 },
            ["Middle_8"] = new Spec.BlockContents { Saws = 7, Waters = 3, Spikes = 1, Coins = 9 },
            ["Middle_9"] = new Spec.BlockContents { Saws = 2, Waters = 9, Coins = 8, Chests = 1 },
            ["Middle_10"] = new Spec.BlockContents { Saws = 6, Waters = 2, Coins = 5 },
            ["Middle_11"] = new Spec.BlockContents { Saws = 3, Waters = 3, Maces = 2, Coins = 9 },
            ["Middle_12"] = new Spec.BlockContents { Saws = 5, Waters = 4, Coins = 4 },
            ["Middle_13"] = new Spec.BlockContents { Saws = 1, Waters = 1, Coins = 4 },
            ["Middle_14"] = new Spec.BlockContents { Waters = 1, Maces = 1, Chests = 1 },
            ["Middle_15"] = new Spec.BlockContents { Maces = 4 },
        };

        /// <summary>Coins a chest inside a block drops (m_MinimumCoins 4, m_MaximumCoins 6).</summary>
        public static readonly Spec.CoinRange BlockChest = new Spec.CoinRange(4, 6);

        /// <summary>One hazard of each kind, taken from a block that holds it: "Type@Block".</summary>
        public static readonly string[] HazardSamples = { "Saw@Middle_4", "Spike@Middle_4", "Water@Middle_9", "Mace@Middle_1" };
    }

    [Timeout(300000)]
    public class HiddenKeypointTests : RedRunnerKeypoints
    {
        static readonly string[] HazardBlocks = HiddenSpec.Blocks.Where(kv => kv.Value.Hazards > 0).Select(kv => kv.Key).ToArray();
        static readonly string[] CoinBlocks = HiddenSpec.Blocks.Where(kv => kv.Value.Coins > 0).Select(kv => kv.Key).ToArray();
        static readonly string[] ChestBlocks = HiddenSpec.Blocks.Where(kv => kv.Value.Chests > 0).Select(kv => kv.Key).ToArray();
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
            yield return BlockHazardsKill(block, HiddenSpec.Blocks[block]);
        }

        [UnityTest]
        public IEnumerator Hazard_HarmlessWithoutContact([ValueSource(nameof(HazardSamples))] string sample)
        {
            yield return HazardHarmlessWithoutContact(sample);
        }

        [UnityTest]
        public IEnumerator BlockCoins_CollectedOnce([ValueSource(nameof(CoinBlocks))] string block)
        {
            yield return BlockCoinsCollectedOnce(block, HiddenSpec.Blocks[block]);
        }

        [UnityTest]
        public IEnumerator BlockChest_DropsCoins([ValueSource(nameof(ChestBlocks))] string block)
        {
            yield return BlockChestDropsCoins(block, HiddenSpec.Blocks[block], HiddenSpec.BlockChest, ChestSeeds);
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

        /// <summary>Pressing Jump in the air does nothing: there is no second jump.</summary>
        IEnumerator JumpOnlyFromGround()
        {
            yield return Settle();
            float y0 = Body.position.y;
            yield return Tap("Jump");
            yield return Frames(10);
            float vyBefore = Body.velocity.y;
            yield return Tap("Jump");
            float vyAfter = Body.velocity.y;
            Check(vyAfter <= vyBefore + 0.05f, "no_air_jump", "pressing Jump in the air boosts the character",
                "vy after the press <= vy before (" + R(vyBefore) + ")", R(vyAfter), Frame, State());
            float apex = Body.position.y;
            for (int i = 0; i < 80; i++)
            {
                yield return Frames(1);
                apex = Mathf.Max(apex, Body.position.y);
            }
            Check(apex - y0 <= Spec.JumpRiseMax, "no_air_jump", "pressing Jump in the air makes the jump higher",
                "rise <= " + R(Spec.JumpRiseMax), R(apex - y0), Frame, State());
        }

        /// <summary>Falling below the level (y below 0) kills the character.</summary>
        IEnumerator FallBelowLevelKills()
        {
            yield return Settle();
            Place(new Vector2(-60f, 4f));   // no terrain left of the Start block
            yield return Until("fall_death", "falling below the level does not kill the character", 80,
                () => Dead, "dead within 80 frames of falling from y=4 with nothing below");
        }

        /// <summary>Restarting after a death puts a living character back at the start of fresh terrain.</summary>
        IEnumerator RestartRestoresRun()
        {
            yield return Settle();
            yield return DieInStartWater();
            yield return Until("end_screen", "the end screen does not open after a death", 100, EndScreenOpen, "end screen open");
            Restart();
            yield return Frames(3);
            Check(!Dead, "restart_alive", "the character is still dead after a restart", "alive", "dead", Frame, State());
            Vector3 p = Character.transform.position;
            Check(Mathf.Abs(p.x - Spec.StartX) < 0.1f, "restart_position", "the character does not go back to the start",
                "x = " + R(Spec.StartX), R(p.x), Frame, State());
            Block first = TerrainBlocks().OrderBy(b => b.transform.position.x).FirstOrDefault();
            Check(first != null && BlockName(first) == "Start" && Mathf.Abs(first.transform.position.x) < 0.01f,
                "restart_terrain", "the terrain does not start again with the Start block at x=0", "Start@0",
                first == null ? "no block" : BlockName(first) + "@" + R(first.transform.position.x), Frame, State());
            yield return Frames(40);
            float x0 = Body.position.x;
            Hold("Horizontal", 1f);
            yield return Frames(30);
            Check(Body.position.x > x0 + 2f && !Dead, "restart_runs", "the character cannot run after a restart",
                "x > " + R(x0 + 2f) + " and alive", R(Body.position.x), Frame, State());
        }

        /// <summary>
        /// Restarting after a long run (terrain with maces built and then removed by the restart)
        /// raises no errors, also on the second restart.
        /// </summary>
        IEnumerator RestartAfterLongRunIsClean()
        {
            yield return LoadGame(3);
            yield return TeleportRun(150);
            Check(All<Mace>().Any(), "setup", "no mace was generated in the run", "at least one mace", "none", Frame, State());
            Restart();
            yield return Frames(5);
            yield return TeleportRun(100);
            Restart();
            yield return Frames(5);
            Restart();
            yield return Frames(5);
            Check(!Dead, "restart_alive", "the character is dead after restarting", "alive", "dead", Frame, State());
        }

        /// <summary>Over a few runs the generator uses every kind of middle block, after the Start block.</summary>
        IEnumerator TerrainUsesEveryMiddleBlock(IEnumerable<int> seeds)
        {
            var seen = new HashSet<string>();
            foreach (int seed in seeds)
            {
                yield return LoadGame(seed);
                yield return TeleportRun(300);
                List<Block> blocks = TerrainBlocks().OrderBy(b => b.transform.position.x).ToList();
                Check(blocks.Count > 0 && BlockName(blocks[0]) == "Start", "terrain_start", "the terrain does not begin with the Start block",
                    "Start", blocks.Count == 0 ? "no block" : BlockName(blocks[0]), Frame, State());
                foreach (Block b in blocks.Skip(1))
                {
                    seen.Add(BlockName(b));
                }
            }
            string[] missing = HiddenSpec.MiddleBlocks.Where(n => !seen.Contains(n)).ToArray();
            Check(missing.Length == 0, "terrain_variety", "some middle blocks are never generated",
                "all of " + string.Join(",", HiddenSpec.MiddleBlocks), "missing " + string.Join(",", missing), Frame, State());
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

        /// <summary>Coins dropped by the chest of a block can be collected, each adding one.</summary>
        IEnumerator ChestCoinsCanBeCollected(string block)
        {
            GameObject copy = null;
            yield return BlockCopy(block, c => copy = c);
            foreach (Enemy e in copy.GetComponentsInChildren<Enemy>(true))
            {
                e.gameObject.SetActive(false);
            }
            Chest chest = copy.GetComponentInChildren<Chest>(true);
            int start = Coins;
            Place(chest.GetComponent<Collider2D>().bounds.center);
            yield return Until("chest_opens", "touching a chest does not make it drop coins", 40,
                () => DroppedCoins(chest) > 0, "coins dropped within 40 frames");
            yield return Frames(50);
            CoinRigidbody2D[] dropped = chest.GetComponentsInChildren<CoinRigidbody2D>(true);
            foreach (CoinRigidbody2D coin in dropped)
            {
                if (coin == null || !coin.Collider2D.enabled)
                {
                    continue;   // already collected while the character stood by the chest
                }
                int before = Coins;
                Place(coin.transform.position);
                yield return Until("chest_coin_collect", "a coin dropped by a chest cannot be collected", 5,
                    () => Coins > before, "coins = " + (before + 1), () => Coins);
            }
            yield return Frames(3);
            Check(Coins == start + dropped.Length, "chest_coin_collect", "collecting the dropped coins does not add one each",
                "coins = " + (start + dropped.Length) + " (" + dropped.Length + " dropped)", Coins, Frame, State());
        }
    }
}
