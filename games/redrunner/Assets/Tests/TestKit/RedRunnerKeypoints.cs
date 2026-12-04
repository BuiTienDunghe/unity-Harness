// The keypoints of RedRunner: gameplay rules checked in small, repeatable scenarios. Each method
// is one scenario; on a violation it fails with a KEYPOINT_FAILED line (see Keypoint.cs) naming
// the keypoint, what was expected and the observed state. The visible tests call these methods;
// the hidden suite has scenarios of its own on top of them.
//
// Scenarios only use what a player could observe: positions and velocities, alive or dead, the
// coin counter, the score sent by GameManager.OnScoreChanged, which screen is open and which
// objects exist. Expected values are passed in by the tests (design values, see Spec.cs), never
// read from the assets under test.
using System.Collections;
using System.Collections.Generic;
using System.Linq;
using RedRunner.Collectables;
using RedRunner.Enemies;
using RedRunner.TerrainGeneration;
using RedRunner.UI;
using UnityEngine;

namespace RedRunner.TestKit
{
    public abstract class RedRunnerKeypoints : RedRunnerFixture
    {
        /// <summary>Test copies of terrain blocks are placed here, where the generator builds nothing.</summary>
        protected const float FarX = -3000f;

        /// <summary>High enough that a character pushed out of a block copy cannot fall below y = 0 (death) during a check.</summary>
        protected const float FarY = 50f;

        protected const string BlocksFolder = "Assets/Prefabs/Blocks/";

        /// <summary>Loads the game, starts a run and lets the character land on the Start block.</summary>
        protected IEnumerator Settle(int seed = 1)
        {
            yield return LoadGame(seed);
            yield return Frames(40);
            Check(Grounded && !Dead, "setup", "character did not come to rest on the Start block",
                "grounded and alive after 40 frames", Grounded ? "dead" : "not grounded", Frame, State());
        }

        /// <summary>What the end screen's restart button does.</summary>
        protected void Restart()
        {
            GameManager.Singleton.Reset();
            UIManager.Singleton.OpenScreen(UIManager.Singleton.GetUIScreen(UIScreenInfo.IN_GAME_SCREEN));
            GameManager.Singleton.StartGame();
        }

        protected static List<Block> TerrainBlocks()
        {
            return All<Block>().Where(b => !(b is BackgroundBlock) && b.transform.position.x > FarX / 2f).ToList();
        }

        protected static string BlockName(Object o)
        {
            return o.name.Replace("(Clone)", "").Trim();
        }

        // --- running and jumping ---------------------------------------------------------------

        /// <summary>
        /// Holding right from rest, the run starts at the run speed, speeds up, and never goes
        /// faster than the maximum run speed.
        /// </summary>
        protected IEnumerator RunAcceleratesWithinCap()
        {
            yield return Settle();
            Hold("Horizontal", 1f);
            float v10 = 0f;
            for (int i = 1; i <= 90; i++)
            {
                yield return Frames(1);
                float vx = Body.velocity.x;
                Check(vx <= Spec.MaxRunSpeed + 0.05f, "run_speed_cap", "running faster than the maximum run speed",
                    "vx <= " + Spec.MaxRunSpeed, R(vx), Frame, State());
                if (i == 3)
                {
                    Check(vx >= Spec.RunSpeed - 0.2f, "run_start_speed", "a run does not start at the run speed",
                        "vx >= " + R(Spec.RunSpeed - 0.2f) + " three frames after pressing right", R(vx), Frame, State());
                }
                if (i == 10)
                {
                    v10 = vx;
                }
                if (i == 90)
                {
                    Check(vx >= v10 + 0.4f, "run_accelerates", "the character does not speed up while running",
                        "vx at frame 90 >= vx at frame 10 + 0.4 (" + R(v10 + 0.4f) + ")", R(vx), Frame, State());
                }
            }
            Check(!Dead, "setup", "character died on the flat Start block", "alive", "dead", Frame, State());
        }

        /// <summary>A jump from flat ground leaves the ground at once, rises to the design height and lands again.</summary>
        protected IEnumerator JumpReachesDesignHeight()
        {
            yield return Settle();
            float y0 = Body.position.y;
            yield return Tap("Jump");
            yield return Until("jump_takeoff", "pressing Jump on the ground does not leave the ground", 3,
                () => !Grounded && Body.position.y > y0 + 0.05f, "airborne within 3 frames of the press");
            float apex = y0;
            bool landed = false;
            for (int i = 0; i < 110 && !landed; i++)
            {
                yield return Frames(1);
                apex = Mathf.Max(apex, Body.position.y);
                landed = Grounded && Body.velocity.y <= 0.01f && i > 5;
            }
            float rise = apex - y0;
            Check(rise >= Spec.JumpRiseMin && rise <= Spec.JumpRiseMax, "jump_height", "a jump does not reach the design height",
                R(Spec.JumpRiseMin) + " <= rise <= " + R(Spec.JumpRiseMax), R(rise), Frame, State());
            Check(landed, "jump_lands", "the character does not land after a jump", "grounded within 110 frames",
                "not grounded", Frame, State());
        }

        // --- death and restart -------------------------------------------------------------------

        protected static bool EndScreenOpen()
        {
            UIScreen end = UIManager.Singleton.GetUIScreen(UIScreenInfo.END_SCREEN);
            return end != null && end.IsOpen;
        }

        protected IEnumerator DieInStartWater()
        {
            Place(new Vector2(21.76f, 1.2f));   // the water in the gap of the Start block
            yield return Until("water_kills", "the water of the Start block does not kill the character", 20,
                () => Dead, "dead within 20 frames of entering the water");
        }

        /// <summary>After a death the run ends and the end screen opens 1.5 s of game time later.</summary>
        protected IEnumerator DeathOpensEndScreenAfterDelay()
        {
            yield return Settle();
            yield return DieInStartWater();
            int target = Mathf.RoundToInt(Spec.EndScreenDelay / FrameTime);
            int early = target - 5, late = target + 5;
            yield return Until("end_screen", "the end screen does not open after a death", late,
                EndScreenOpen, "end screen open " + early + ".." + late + " frames after death");
            Check(LastWait >= early, "end_screen_delay", "the end screen opens too soon after a death",
                ">= " + early + " frames", LastWait + " frames", Frame, State());
            Check(!GameManager.Singleton.gameRunning, "end_screen_stops_run", "the run goes on behind the end screen",
                "gameRunning false", "true", Frame, State());
        }

        /// <summary>Moves the character 10 units right per frame, high above the terrain.</summary>
        protected IEnumerator TeleportRun(int steps, System.Action<int, float> each = null)
        {
            for (int step = 0; step < steps; step++)
            {
                float x = Spec.StartX + step * 10f;
                Place(new Vector2(x, 60f));
                yield return Frames(1);
                each?.Invoke(step, x);
            }
        }

        // --- hazards -------------------------------------------------------------------------------

        protected static Spec.BlockContents Count(GameObject block)
        {
            return new Spec.BlockContents
            {
                Saws = block.GetComponentsInChildren<Saw>(true).Length,
                Waters = block.GetComponentsInChildren<Water>(true).Length,
                Spikes = block.GetComponentsInChildren<Spike>(true).Length,
                Maces = block.GetComponentsInChildren<Mace>(true).Length,
                Coins = block.GetComponentsInChildren<Coin>(true).Length,
                Chests = block.GetComponentsInChildren<Chest>(true).Length,
            };
        }

        protected IEnumerator BlockCopy(string block, System.Action<GameObject> use)
        {
            yield return LoadGame(1);
            yield return Frames(2);
            GameObject copy = Spawn(BlocksFolder + block + ".prefab", new Vector2(FarX, FarY));
            yield return Frames(1);
            use(copy);
        }

        protected void CheckContents(string block, GameObject copy, Spec.BlockContents expected)
        {
            Spec.BlockContents actual = Count(copy);
            Check(actual.ToString() == expected.ToString(), "block_contents", "block " + block + " does not hold its hazards, coins and chests",
                expected.ToString(), actual.ToString(), Frame, State());
        }

        protected static string Describe(Component c, GameObject block)
        {
            Vector3 local = c.transform.position - block.transform.position;
            return c.GetType().Name + " '" + c.gameObject.name + "' at (" + R(local.x) + ", " + R(local.y) + ") in the block";
        }

        /// <summary>
        /// Every hazard of the block (saw, water, spike, mace) kills the character on contact. Each
        /// hazard is checked on a fresh load: the character is put at the hazard (spikes: dropped on
        /// them from above, at three points along them).
        /// </summary>
        protected IEnumerator BlockHazardsKill(string block, Spec.BlockContents expected)
        {
            GameObject copy = null;
            yield return BlockCopy(block, c => copy = c);
            CheckContents(block, copy, expected);
            int count = copy.GetComponentsInChildren<Enemy>(true).Length;
            for (int k = 0; k < count; k++)
            {
                Enemy hazard = null;
                yield return BlockCopy(block, c => { copy = c; hazard = c.GetComponentsInChildren<Enemy>(true)[k]; });
                string where = Describe(hazard, copy);
                Collider2D col = hazard.GetComponentInChildren<Collider2D>();
                Check(col != null, "hazard_collider", "a hazard has nothing to touch", "a Collider2D on " + where, "none", Frame, State());
                Bounds b = col.bounds;
                bool spike = hazard is Spike;
                var points = spike
                    ? new[] { 0.5f, 0.25f, 0.75f }.Select(t => new Vector2(Mathf.Lerp(b.min.x, b.max.x, t), b.max.y + 0.9f)).ToArray()
                    : new[] { TouchPoint(col, copy, hazard) };
                bool killed = false;
                for (int p = 0; p < points.Length && !killed; p++)
                {
                    if (p > 0)
                    {
                        yield return BlockCopy(block, c => copy = c);
                    }
                    Place(points[p]);
                    int budget = spike ? 60 : 20;
                    for (int i = 0; i < budget && !killed; i++)
                    {
                        yield return Frames(1);
                        killed = Dead;
                    }
                }
                Check(killed, "hazard_kills", "touching a hazard does not kill the character",
                    "dead after touching " + where + " of " + block, "alive", Frame, State());
            }
        }

        /// <summary>
        /// A point of `col` where the character, centred there, touches no other hazard of the block
        /// (water tiles touch each other), so the death can only come from this hazard. Falls back to
        /// the centre.
        /// </summary>
        protected Vector2 TouchPoint(Collider2D col, GameObject block, Enemy hazard)
        {
            Vector3 reach = Character.Collider2D.bounds.extents + new Vector3(0.1f, 0.1f, 0f);
            Bounds[] others = block.GetComponentsInChildren<Enemy>(true).Where(e => e != hazard)
                .SelectMany(e => e.GetComponentsInChildren<Collider2D>()).Select(c =>
                {
                    Bounds o = c.bounds;
                    o.Expand(2f * reach);
                    return o;
                }).ToArray();
            Bounds b = col.bounds;
            for (int iy = 0; iy < 7; iy++)
            {
                for (int ix = 0; ix < 7; ix++)
                {
                    // centre first, then outwards
                    float tx = 0.5f + (ix % 2 == 0 ? 1 : -1) * ((ix + 1) / 2) / 8f;
                    float ty = 0.5f + (iy % 2 == 0 ? 1 : -1) * ((iy + 1) / 2) / 8f;
                    var p = new Vector2(Mathf.Lerp(b.min.x, b.max.x, tx), Mathf.Lerp(b.min.y, b.max.y, ty));
                    if (!others.Any(o => o.Contains(new Vector3(p.x, p.y, o.center.z))))
                    {
                        return p;
                    }
                }
            }
            return b.center;
        }

        // --- coins and chests ---------------------------------------------------------------------

        /// <summary>Each coin of the block adds exactly one to the coin counter, once.</summary>
        protected IEnumerator BlockCoinsCollectedOnce(string block, Spec.BlockContents expected)
        {
            GameObject copy = null;
            yield return BlockCopy(block, c => copy = c);
            CheckContents(block, copy, expected);
            foreach (Enemy e in copy.GetComponentsInChildren<Enemy>(true))
            {
                e.gameObject.SetActive(false);
            }
            foreach (Chest chest in copy.GetComponentsInChildren<Chest>(true))
            {
                chest.gameObject.SetActive(false);
            }
            foreach (Coin coin in copy.GetComponentsInChildren<Coin>(true))
            {
                string where = Describe(coin, copy);
                Vector2 at = coin.transform.position;
                int before = Coins;
                Place(at);
                yield return Until("coin_collect", "touching a coin does not add to the coin counter", 5,
                    () => Coins > before, "coins = " + (before + 1) + " after touching " + where + " of " + block,
                    () => Coins);
                yield return Frames(3);
                Place(at);
                yield return Frames(3);
                Check(Coins == before + 1, "coin_once", "a coin adds more than one, or can be collected again",
                    "coins = " + (before + 1) + " after touching " + where + " twice", Coins, Frame, State());
            }
        }

        protected static int DroppedCoins(Chest chest)
        {
            return chest.GetComponentsInChildren<CoinRigidbody2D>(true).Length;
        }

        protected IEnumerator OpenAndCount(Chest chest, string what, Spec.CoinRange range)
        {
            yield return Until("chest_opens", "touching a chest does not make it drop coins", 40,
                () => DroppedCoins(chest) > 0, "coins dropped within 40 frames of touching " + what);
            yield return Frames(30);
            int n = DroppedCoins(chest);
            Check(range.Contains(n), "chest_coin_count", "a chest drops the wrong number of coins",
                range + " coins from " + what, n, Frame, State());
        }

        /// <summary>
        /// The chest of the block drops its range of coins when touched. Over four or more seeds the
        /// counts reach both halves of the range, so a narrowed range is caught too.
        /// </summary>
        protected IEnumerator BlockChestDropsCoins(string block, Spec.BlockContents expected, Spec.CoinRange range, IEnumerable<int> seeds)
        {
            var counts = new List<int>();
            foreach (int seed in seeds)
            {
                yield return LoadGame(seed);
                yield return Frames(2);
                GameObject copy = Spawn(BlocksFolder + block + ".prefab", new Vector2(FarX, FarY));
                yield return Frames(1);
                CheckContents(block, copy, expected);
                foreach (Enemy e in copy.GetComponentsInChildren<Enemy>(true))
                {
                    e.gameObject.SetActive(false);
                }
                Chest chest = copy.GetComponentInChildren<Chest>(true);
                Place(chest.GetComponent<Collider2D>().bounds.center);
                yield return OpenAndCount(chest, "the chest " + Describe(chest, copy) + " of " + block + " (seed " + seed + ")", range);
                counts.Add(DroppedCoins(chest));
            }
            if (counts.Count >= 4)
            {
                float mid = (range.Min + range.MaxExclusive - 1) / 2f;
                Check(counts.Min() <= mid && counts.Max() >= mid, "chest_coin_spread",
                    "the coins a chest drops do not spread over its range", "counts on both sides of " + R(mid) + " in " + range,
                    string.Join(",", counts), Frame, State());
            }
        }

        // --- terrain and score -----------------------------------------------------------------------

        /// <summary>However fast the character advances, terrain has been generated well ahead of it.</summary>
        protected IEnumerator TerrainStaysAhead(int seed)
        {
            yield return LoadGame(seed);
            float worst = float.MaxValue;
            int worstStep = -1;
            yield return TeleportRun(150, (step, x) =>
            {
                float end = TerrainBlocks().Select(b => b.transform.position.x + b.Width).DefaultIfEmpty(0f).Max();
                if (end - x < worst)
                {
                    worst = end - x;
                    worstStep = step;
                }
            });
            Check(worst >= Spec.TerrainAheadMin, "terrain_ahead", "the terrain does not reach far enough ahead of the character",
                "terrain end - x >= " + R(Spec.TerrainAheadMin), R(worst) + " at x=" + R(Spec.StartX + worstStep * 10f), Frame, State());
        }

        /// <summary>The score is the furthest distance run, and never goes down.</summary>
        protected IEnumerator ScoreFollowsFurthestDistance()
        {
            yield return Settle();
            Hold("Horizontal", 1f);
            float furthest = Character.transform.position.x;
            for (int i = 0; i < 80; i++)
            {
                yield return Frames(1);
                furthest = Mathf.Max(furthest, Character.transform.position.x);
            }
            Check(Mathf.Abs(Score - furthest) <= 0.05f, "score_distance", "the score is not the distance run",
                "score = " + R(furthest), R(Score), Frame, State());
            float before = Score;
            Hold("Horizontal", -1f);
            yield return Frames(20);
            Check(Score >= before - 0.001f, "score_monotonic", "the score goes down when the character runs back",
                "score >= " + R(before), R(Score), Frame, State());
        }
    }
}
