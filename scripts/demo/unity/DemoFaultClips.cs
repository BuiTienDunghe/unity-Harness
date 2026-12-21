// Demo-only fault clip recorder for the Real-Time Demo Studio (RedRunner).
//
// Copied by scripts/demo/fault_clips.py into an ephemeral demo workspace only (never into the
// repository's game project or a graded workspace). It reads DemoSnapshots/fault_clips.json and,
// for each scene (one scene = one fault location), plays a short scripted scenario at the faulty
// object and records it with a dedicated camera into a real video file (H.264 .mp4 through
// UnityEditor.Media.MediaEncoder; VP8 .webm when H.264 is not available), plus a few JPG stills
// and a manifest.json with what was measured (dead or alive, coins, chest drops, jump rise).
//
// The camera frames the same world spot in the before and the after run, so the two clips of a
// fault can be compared side by side. Captions come from the spec (written by Python from the
// real diff and the task metadata); the verdict line is computed here from measured state.
using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using NUnit.Framework;
using RedRunner.Collectables;
using RedRunner.Enemies;
using RedRunner.TerrainGeneration;
using RedRunner.TestKit;
using UnityEngine;
using UnityEngine.TestTools;
using Object = UnityEngine.Object;

namespace RedRunner.Tests.DemoClips
{
    [Serializable]
    public class ClipScene
    {
        public string id = "";
        public string scenario = "object";   // object | run_jump | fall | death_end | restart | terrain
        public string block = "";
        public string obj = "";
        public string type_hint = "";         // Saw, Water, Spike, Mace, Coin, Chest
        public string check = "";             // jump_rise, no_air_jump, run_speed, score, alive
        public string title = "";
        public string where = "";
        public string rule = "";
        public string verdict_ok = "";
        public string verdict_bad = "";
        public int seed = 1;
    }

    [Serializable]
    public class ClipSpec
    {
        public string out_dir = "";
        public string phase = "before";
        public int width = 960;
        public int height = 540;
        public int frames = 350;             // game frames per clip (0.02 s each)
        public int every = 2;                // record every n-th frame -> fps = 50 / every
        public ClipScene[] scenes = new ClipScene[0];
    }

    [Timeout(1800000)]
    public class DemoFaultClips : RedRunnerKeypoints
    {
        const string SpecFile = "DemoSnapshots/fault_clips.json";

        // ---------------------------------------------------------------- recording state
        ClipSpec m_Spec;
        ClipScene m_Scene;
        string m_Dir;
        Camera m_Cam;
        RenderTexture m_Rt;
        Texture2D m_Tex;
        GameObject m_Overlay;
        TextMesh m_Top, m_Where, m_Rule, m_Bottom, m_Verdict, m_NoticeText;
        SpriteRenderer m_TopBg, m_BottomBg, m_VerdictBg, m_NoticeBg;
        string m_Notice = "";   // centre panel: what the real UI shows (the UI canvas is not in the clip camera)
        LineRenderer m_Outline;
        Font m_Font;
        int m_Tick, m_Captured;
        readonly List<string> m_Stills = new List<string>();
        readonly List<string> m_FrameLog = new List<string>();
        bool m_FollowX, m_FollowY, m_FollowUp;   // m_FollowUp: rise with the runner, never below the start view
        Vector2 m_CamCenter;
        float m_CamSize = 5f;
        float m_TouchedAt = -1f, m_DeadAt = -1f, m_RunStart = -1f;
        string m_Status = "";
        string m_Metric = "";
        bool? m_Ok;
        string m_VideoPath = "", m_VideoKind = "";
        int m_CoinsStart;
        string m_TargetViewport = "null";
#if UNITY_EDITOR
        UnityEditor.Media.MediaEncoder m_Encoder;
#endif
        // measurements
        float m_Rise1 = float.NaN, m_Rise2 = float.NaN, m_MaxVx, m_Vx3 = float.NaN, m_Vx10 = float.NaN, m_Vx90 = float.NaN;
        int m_ChestDrops = -1, m_EndScreenFrames = -1;
        bool m_RestartAlive = true;
        List<string> m_MissingBlocks = new List<string>();
        float m_ScoreErr = float.NaN, m_TerrainAheadMin = float.NaN;
        readonly HashSet<string> m_BlocksSeen = new HashSet<string>();

        [UnityTest, Explicit("demo only: records fault clips, run by name")]
        public IEnumerator RecordFaultClips()
        {
            string path = Path.Combine(Application.dataPath, "..", SpecFile);
            Assert.That(File.Exists(path), Is.True, "no clip spec at " + path);
            // A broken game may log errors (that is often the bug itself): record, do not fail.
            LogAssert.ignoreFailingMessages = true;
            Application.logMessageReceived += OnLog;
            m_Spec = JsonUtility.FromJson<ClipSpec>(File.ReadAllText(path));
            Assert.That(m_Spec != null && m_Spec.scenes != null && m_Spec.scenes.Length > 0, "empty clip spec");
            try
            {
                foreach (ClipScene scene in m_Spec.scenes)
                {
                    yield return RecordScene(scene);
                }
            }
            finally
            {
                Application.logMessageReceived -= OnLog;
            }
        }

        int m_Errors;
        string m_FirstError = "";

        void OnLog(string message, string stack, LogType type)
        {
            if (type != LogType.Error && type != LogType.Exception && type != LogType.Assert) return;
            if (message.StartsWith("[DemoFaultClips]")) return;
            m_Errors++;
            if (m_FirstError.Length == 0) m_FirstError = message.Length > 90 ? message.Substring(0, 90) + "…" : message;
        }

        IEnumerator RecordScene(ClipScene scene)
        {
            m_Scene = scene;
            m_Dir = Path.Combine(m_Spec.out_dir, scene.id);
            if (Directory.Exists(m_Dir))
            {
                Directory.Delete(m_Dir, true);
            }
            Directory.CreateDirectory(m_Dir);
            ResetMeasures();
            string error = "";
            IEnumerator body;
            switch (scene.scenario)
            {
                case "run_jump": body = RunJumpScenario(); break;
                case "fall": body = FallScenario(); break;
                case "death_end": body = DeathEndScenario(); break;
                case "restart": body = RestartScenario(); break;
                case "terrain": body = TerrainScenario(); break;
                default: body = ObjectScenario(); break;
            }
            // Run the scenario step by step so an exception in one scene still writes its manifest.
            var stack = new Stack<IEnumerator>();
            stack.Push(body);
            while (stack.Count > 0)
            {
                bool moved;
                try
                {
                    moved = stack.Peek().MoveNext();
                }
                catch (Exception ex)
                {
                    error = ex.GetType().Name + ": " + ex.Message;
                    Debug.LogWarning("[DemoFaultClips] scene " + scene.id + " stopped: " + ex);
                    break;
                }
                if (!moved)
                {
                    stack.Pop();
                    continue;
                }
                object cur = stack.Peek().Current;
                if (cur is IEnumerator nested)
                {
                    stack.Push(nested);
                    continue;
                }
                yield return cur;
            }
            Finish(error);
        }

        void ResetMeasures()
        {
            m_Tick = 0;
            m_Captured = 0;
            m_Stills.Clear();
            m_FrameLog.Clear();
            m_FollowX = m_FollowY = m_FollowUp = false;
            m_Notice = "";
            m_TouchedAt = m_DeadAt = m_RunStart = -1f;
            m_Status = m_Metric = "";
            m_Ok = null;
            m_Rise1 = m_Rise2 = m_Vx3 = m_Vx10 = m_Vx90 = float.NaN;
            m_MaxVx = 0f;
            m_ChestDrops = -1;
            m_EndScreenFrames = -1;
            m_RestartAlive = true;
            m_ScoreErr = m_TerrainAheadMin = float.NaN;
            m_BlocksSeen.Clear();
            m_MissingBlocks.Clear();
            m_VideoPath = m_VideoKind = "";
            m_Errors = 0;
            m_FirstError = "";
        }

        // ---------------------------------------------------------------- time, one recorded frame
        float T => m_Tick * FrameTime;

        IEnumerator Step(int n = 1)
        {
            for (int i = 0; i < n; i++)
            {
                yield return Frames(1);
                m_Tick++;
                if (Character != null && Dead && m_DeadAt < 0f)
                {
                    m_DeadAt = T;
                }
                if (Body != null)
                {
                    m_MaxVx = Mathf.Max(m_MaxVx, Body.velocity.x);
                }
                if (m_Tick % Mathf.Max(1, m_Spec.every) == 0)
                {
                    Capture();
                }
            }
        }

        IEnumerator Until(int maxTick)
        {
            while (m_Tick < maxTick)
            {
                yield return Step();
            }
        }

        // ---------------------------------------------------------------- scenarios
        static Transform FindByName(Transform root, string name)
        {
            if (root == null || string.IsNullOrEmpty(name)) return null;
            if (root.name == name) return root;
            for (int i = 0; i < root.childCount; i++)
            {
                Transform t = FindByName(root.GetChild(i), name);
                if (t != null) return t;
            }
            return null;
        }

        static Type HintType(string hint)
        {
            switch ((hint ?? "").ToLowerInvariant())
            {
                case "saw": return typeof(Saw);
                case "water": return typeof(Water);
                case "spike": return typeof(Spike);
                case "mace": return typeof(Mace);
                case "coin": return typeof(Coin);
                case "chest": return typeof(Chest);
                case "enemy": case "hazard": return typeof(Enemy);
            }
            return null;
        }

        static Bounds TargetBounds(Transform t)
        {
            var parts = new List<Bounds>();
            foreach (Renderer r in t.GetComponentsInChildren<Renderer>(false))
            {
                if (r.enabled && !(r is ParticleSystemRenderer)) parts.Add(r.bounds);
            }
            if (parts.Count == 0)
            {
                foreach (Collider2D c in t.GetComponentsInChildren<Collider2D>(false))
                {
                    if (c.enabled) parts.Add(c.bounds);
                }
            }
            if (parts.Count == 0)
            {
                // inactive or invisible: use the sprites' local size if there are any, else 1.5 units
                SpriteRenderer sr = t.GetComponentInChildren<SpriteRenderer>(true);
                Vector3 size = sr != null && sr.sprite != null
                    ? Vector3.Scale(sr.sprite.bounds.size, sr.transform.lossyScale)
                    : new Vector3(1.5f, 1.5f, 0f);
                size = new Vector3(Mathf.Abs(size.x), Mathf.Abs(size.y), 0f);
                return new Bounds(sr != null ? sr.transform.position : t.position, size);
            }
            Bounds b = parts[0];
            foreach (Bounds o in parts.Skip(1)) b.Encapsulate(o);
            return b;
        }

        static string Kind(Transform t)
        {
            if (t.GetComponentInChildren<Spike>(true) != null) return "spike";
            if (t.GetComponentInChildren<Enemy>(true) != null) return "hazard";
            if (t.GetComponentInChildren<Chest>(true) != null) return "chest";
            if (t.GetComponentInChildren<Coin>(true) != null) return "coin";
            return "touch";
        }

        /// <summary>The runner reaches the faulty object of a block copy along an arc and stays there.</summary>
        IEnumerator ObjectScenario()
        {
            string block = string.IsNullOrEmpty(m_Scene.block) ? "Start" : m_Scene.block;
            yield return LoadGame(m_Scene.seed);
            yield return Frames(2);
            GameObject copy = Spawn(BlocksFolder + block + ".prefab", new Vector2(FarX, FarY));
            yield return Frames(1);

            Transform target = FindByName(copy.transform, m_Scene.obj);
            Type hint = HintType(m_Scene.type_hint);
            if (target == null && hint != null)
            {
                Component first = copy.GetComponentsInChildren(hint, true).FirstOrDefault();
                target = first != null ? first.transform : null;
            }
            if (target == null)
            {
                target = copy.transform;
            }
            string kind = Kind(target);
            Enemy hazard = target.GetComponentInChildren<Enemy>(true);
            Chest chest = target.GetComponentInChildren<Chest>(true);

            // Only the faulty object may act: other hazards stay visible but cannot touch the runner.
            foreach (Enemy e in copy.GetComponentsInChildren<Enemy>(true))
            {
                if (e == hazard) continue;
                foreach (Collider2D c in e.GetComponentsInChildren<Collider2D>(true)) c.enabled = false;
            }
            if (kind != "chest")
            {
                foreach (Chest other in copy.GetComponentsInChildren<Chest>(true)) other.gameObject.SetActive(false);
            }

            Bounds tb = TargetBounds(target);
            Vector2 touch = tb.center;
            if (kind == "spike")
            {
                touch = new Vector2(tb.center.x, tb.max.y + 0.9f);
            }
            else if (kind == "hazard" && hazard != null)
            {
                Collider2D col = hazard.GetComponentInChildren<Collider2D>();
                if (col != null && col.enabled && col.gameObject.activeInHierarchy) touch = TouchPoint(col, copy, hazard);
            }

            // Start point: on the block's ground about 5.5 units to the left, else hovering up-left.
            float sx = touch.x - 5.5f;
            RaycastHit2D hit = Physics2D.Raycast(new Vector2(sx, tb.max.y + 8f), Vector2.down, 30f, LayerMask.GetMask("Ground"));
            bool grounded = hit.collider != null && hit.point.y > FarY - 15f;
            Vector2 start = grounded ? new Vector2(sx, hit.point.y + 1.2f) : new Vector2(sx, touch.y + 2.5f);

            float minX = Mathf.Min(start.x, tb.min.x) - 1.5f, maxX = Mathf.Max(start.x, tb.max.x) + 2.5f;
            float minY = Mathf.Min(start.y - 1.5f, tb.min.y) - 1f, maxY = Mathf.Max(start.y + 2.5f, tb.max.y) + 2.5f;
            m_CamCenter = new Vector2((minX + maxX) / 2f, (minY + maxY) / 2f);
            float aspect = (float)m_Spec.width / m_Spec.height;
            m_CamSize = Mathf.Clamp(Mathf.Max((maxY - minY) / 2f, (maxX - minX) / 2f / aspect) + 0.6f, 4.5f, 9f);
            // leave room for the caption band at the top
            m_CamCenter.y += m_CamSize * 0.12f;
            BeginRecording(tb);

            m_CoinsStart = Coins;
            Place(start);
            float gravity = Body.gravityScale;
            if (!grounded) Body.gravityScale = 0f;
            m_Status = "Nhân vật đứng gần vật lỗi";
            yield return Until(45);

            // Arc to the touch point (gravity off while guided, collisions on).
            Body.gravityScale = 0f;
            Vector2 p0 = Body.position;
            Vector2 p1 = new Vector2((p0.x + touch.x) / 2f, Mathf.Max(p0.y, touch.y) + 2.5f);
            const int arc = 70;
            m_Status = "Nhân vật đi tới chạm vào vật lỗi";
            for (int i = 1; i <= arc; i++)
            {
                if (Dead) break;
                float u = (float)i / arc;
                Vector2 want = (1 - u) * (1 - u) * p0 + 2 * (1 - u) * u * p1 + u * u * touch;
                Body.velocity = (want - Body.position) / FrameTime;
                yield return Step();
            }
            m_TouchedAt = T;
            if (!Dead) Body.velocity = Vector2.zero;
            m_Status = "Đã chạm vào vật lỗi";
            // Hold still at the object, as the test does (spikes: drop on them instead).
            int hold = kind == "spike" ? 0 : (kind == "hazard" ? 25 : 12);
            for (int i = 0; i < hold && !Dead; i++)
            {
                Body.velocity = Vector2.zero;
                yield return Step();
            }
            Body.gravityScale = gravity;
            bool ran = false;
            while (m_Tick < m_Spec.frames)
            {
                // Then let the runner run on past the object: a dead runner stays put, a live one
                // shows what the fault allows (walking over water, through a saw, past a coin).
                if (!ran && m_Tick >= 190 && !Dead)
                {
                    ran = true;
                    m_RunStart = T;
                    m_Status = "Cho nhân vật chạy tiếp qua vật lỗi";
                    Hold("Horizontal", 1f);
                }
                if (ran && m_Tick >= 225)
                {
                    Release("Horizontal");
                }
                // Never let it fall off the block copy (that death would not be the fault's).
                if (!Dead && Body.gravityScale > 0f && Body.position.y < Mathf.Min(start.y, touch.y) - 1f)
                {
                    Release("Horizontal");
                    Body.gravityScale = 0f;
                    Body.velocity = Vector2.zero;
                    m_Status = "Dừng lại (sắp rơi khỏi khối)";
                }
                if (chest != null) m_ChestDrops = Mathf.Max(m_ChestDrops, DroppedCoins(chest));
                if (m_Tick > m_Spec.frames - 110 && m_Ok == null) Judge(kind);
                yield return Step();
            }
            if (chest != null) m_ChestDrops = Mathf.Max(m_ChestDrops, DroppedCoins(chest));
            Judge(kind);
        }

        void Judge(string kind)
        {
            switch (kind)
            {
                case "spike":
                case "hazard":
                    // only a death at the object counts, not one later on
                    m_Ok = m_DeadAt >= 0f && (m_RunStart < 0f || m_DeadAt <= m_RunStart + 0.05f);
                    break;
                case "coin":
                    m_Ok = Coins > m_CoinsStart;
                    break;
                case "chest":
                    m_Ok = m_ChestDrops > 0 && (m_Scene.check != "chest_count" || Spec.BlockChest.Contains(m_ChestDrops));
                    break;
                default:
                    m_Ok = !Dead;
                    break;
            }
        }

        /// <summary>On the Start block: a jump in place, a press in the air, then a run with a jump.</summary>
        IEnumerator RunJumpScenario()
        {
            yield return LoadGame(m_Scene.seed);
            m_FollowX = true;
            m_CamCenter = new Vector2(Spec.StartX + 3f, Spec.StartGroundTop + 5f);
            m_CamSize = 7f;   // room for a double jump under the caption band
            m_FollowUp = true;
            BeginRecording(null);
            m_Status = "Nhân vật đứng trên khối Start";
            yield return Until(40);
            float y0 = Body.position.y;
            m_Status = "Bấm Nhảy (đứng yên)";
            yield return Tap("Jump");
            m_Tick++;
            float apex = y0;
            while (m_Tick < 110)
            {
                yield return Step();
                apex = Mathf.Max(apex, Body.position.y);
            }
            m_Rise1 = apex - y0;
            m_Status = "Nhảy rồi bấm Nhảy lần nữa giữa không trung";
            y0 = Body.position.y;
            yield return Tap("Jump");
            m_Tick++;
            yield return Until(m_Tick + 10);
            yield return Tap("Jump");
            m_Tick++;
            apex = Body.position.y;
            while (m_Tick < 190)
            {
                yield return Step();
                apex = Mathf.Max(apex, Body.position.y);
            }
            m_Rise2 = apex - y0;
            m_Status = "Giữ phím chạy sang phải";
            Hold("Horizontal", 1f);
            float startScore = Score;
            float furthest = Character.transform.position.x;
            for (int i = 1; i <= 90; i++)
            {
                yield return Step();
                float vx = Body.velocity.x;
                if (i == 3) m_Vx3 = vx;
                if (i == 10) m_Vx10 = vx;
                if (i == 90) m_Vx90 = vx;
                furthest = Mathf.Max(furthest, Character.transform.position.x);
                if (i == 45)
                {
                    m_Status = "Vừa chạy vừa bấm Nhảy";
                    yield return Tap("Jump");
                    m_Tick++;
                }
            }
            m_ScoreErr = Mathf.Abs(Score - furthest);
            Release("Horizontal");
            m_Status = "Thả phím";
            JudgeRun();
            yield return Until(m_Spec.frames);
            JudgeRun();
        }

        void JudgeRun()
        {
            switch (m_Scene.check)
            {
                case "no_air_jump":
                    m_Ok = !float.IsNaN(m_Rise2) && m_Rise2 <= Spec.JumpRiseMax;
                    break;
                case "run_speed":
                    m_Ok = !float.IsNaN(m_Vx90) && m_Vx3 >= Spec.RunSpeed - 0.2f && m_MaxVx <= Spec.MaxRunSpeed + 0.05f
                        && m_Vx90 >= m_Vx10 + 0.4f;
                    break;
                case "score":
                    m_Ok = !float.IsNaN(m_ScoreErr) && m_ScoreErr <= 0.05f;
                    break;
                case "alive":
                    m_Ok = !Dead;
                    break;
                default:
                    m_Ok = !float.IsNaN(m_Rise1) && m_Rise1 >= Spec.JumpRiseMin && m_Rise1 <= Spec.JumpRiseMax;
                    break;
            }
        }

        /// <summary>Dropped left of the Start block, where nothing is below: the fall must kill.</summary>
        IEnumerator FallScenario()
        {
            yield return LoadGame(m_Scene.seed);
            m_FollowX = m_FollowY = true;
            m_CamCenter = new Vector2(Spec.StartX, Spec.StartGroundTop + 2f);
            m_CamSize = 5.5f;
            BeginRecording(null);
            m_Status = "Nhân vật đứng trên khối Start";
            yield return Until(60);
            Place(new Vector2(-60f, 4f));
            m_Status = "Thả nhân vật ở chỗ không có đất bên dưới (y = 4)";
            // Same rule as the keypoint test: dead within 80 game frames of the drop.
            float dropAt = T, limit = 80 * FrameTime;
            while (m_Tick < m_Spec.frames)
            {
                yield return Step();
                if (Dead) m_Status = "Đã chết sau " + (m_DeadAt - dropAt).ToString("0.00", CultureInfo.InvariantCulture) + " s rơi";
                else if (T - dropAt > limit) m_Status = "Đã rơi " + (T - dropAt).ToString("0.0", CultureInfo.InvariantCulture) + " s mà vẫn sống (luật: chết trong 1.6 s)";
            }
            m_Ok = m_DeadAt >= 0f && m_DeadAt - dropAt <= limit + 0.01f;
        }

        void DieInWater()
        {
            Place(new Vector2(21.76f, 1.2f));
        }

        static bool EndOpen()
        {
            return EndScreenOpen();
        }

        /// <summary>Death in the Start water; the end screen must open 1.5 s later.</summary>
        IEnumerator DeathEndScenario()
        {
            yield return LoadGame(m_Scene.seed);
            m_CamCenter = new Vector2(18f, 4.5f);
            m_CamSize = 5.5f;
            BeginRecording(null);
            m_Status = "Nhân vật đứng trên khối Start";
            yield return Until(50);
            DieInWater();
            m_Status = "Cho nhân vật rơi xuống nước";
            int deathTick = -1;
            while (m_Tick < m_Spec.frames)
            {
                yield return Step();
                if (deathTick < 0 && Dead) deathTick = m_Tick;
                if (deathTick >= 0 && m_EndScreenFrames < 0 && EndOpen()) m_EndScreenFrames = m_Tick - deathTick;
                if (EndOpen()) m_Notice = "[ MÀN HÌNH KẾT THÚC đang hiện ]";
                if (deathTick >= 0)
                {
                    m_Status = m_EndScreenFrames >= 0
                        ? "Màn hình kết thúc đã mở sau " + (m_EndScreenFrames * FrameTime).ToString("0.00", CultureInfo.InvariantCulture) + " s"
                        : "Đã chết, chờ màn hình kết thúc… " + ((m_Tick - deathTick) * FrameTime).ToString("0.00", CultureInfo.InvariantCulture) + " s";
                }
                if (m_Tick > deathTick + 110 && deathTick >= 0) JudgeEnd();
            }
            JudgeEnd();
        }

        void JudgeEnd()
        {
            int target = Mathf.RoundToInt(Spec.EndScreenDelay / FrameTime);
            m_Ok = m_EndScreenFrames >= target - 5 && m_EndScreenFrames <= target + 5;
        }

        /// <summary>Death, end screen, restart: the runner must be alive and able to run again.</summary>
        IEnumerator RestartScenario()
        {
            yield return LoadGame(m_Scene.seed);
            m_FollowX = true;
            m_CamCenter = new Vector2(14f, 4.5f);
            m_CamSize = 6f;
            BeginRecording(null);
            m_Status = "Nhân vật đứng trên khối Start";
            yield return Until(40);
            DieInWater();
            m_Status = "Chết trong nước, chờ màn hình kết thúc";
            int guard = 0;
            while (!EndOpen() && guard++ < 110) yield return Step();
            if (EndOpen()) m_Notice = "[ MÀN HÌNH KẾT THÚC đang hiện ]";
            yield return Step(15);
            m_Notice = "";
            m_FollowY = true;
            Restart();
            m_Status = "Bấm Chơi lại (Restart)";
            yield return Step(20);
            m_RestartAlive = !Dead;
            m_Status = m_RestartAlive ? "Sau khi chơi lại: còn sống, giữ phím chạy" : "Sau khi chơi lại: vẫn ĐÃ CHẾT";
            Hold("Horizontal", 1f);
            float x0 = Body.position.x;
            yield return Step(60);
            Release("Horizontal");
            m_Ok = m_RestartAlive && !Dead && Body.position.x > x0 + 2f;
            yield return Until(m_Spec.frames);
        }

        /// <summary>A fast glide high above the generated terrain, from the start to far ahead.</summary>
        IEnumerator TerrainScenario()
        {
            yield return LoadGame(m_Scene.seed);
            m_FollowX = true;
            m_CamCenter = new Vector2(Spec.StartX + 12f, 9f);
            m_CamSize = 9f;
            BeginRecording(null);
            m_Status = "Bay nhanh dọc theo địa hình được sinh ra";
            float gravity = Body.gravityScale;
            Body.gravityScale = 0f;
            float worst = float.MaxValue;
            // Which middle blocks can the generator use at all?  Read from the live settings.
            var listed = new HashSet<string>();
            TerrainGenerator gen = TerrainGenerator.Singleton;
            if (gen != null && gen.Settings != null && gen.Settings.MiddleBlocks != null)
            {
                foreach (Block b in gen.Settings.MiddleBlocks) if (b != null) listed.Add(BlockName(b));
            }
            m_MissingBlocks = Spec.MiddleBlocks.Where(n => !listed.Contains(n)).ToList();
            bool variety = m_Scene.check == "variety";
            while (m_Tick < m_Spec.frames)
            {
                float x = Spec.StartX + m_Tick * 1.1f;
                Place(new Vector2(x, 16f));
                yield return Step();
                List<Block> blocks = TerrainBlocks();
                float end = blocks.Select(b => b.transform.position.x + b.Width).DefaultIfEmpty(0f).Max();
                worst = Mathf.Min(worst, end - x);
                Block under = blocks.FirstOrDefault(b => b.transform.position.x <= x && x < b.transform.position.x + b.Width);
                if (under != null) m_BlocksSeen.Add(BlockName(under));
                m_Metric = "khối bên dưới: " + (under != null ? BlockName(under) : "(không có)")
                    + " · địa hình phía trước: " + R(end - x) + " đơn vị";
                if (variety && m_Tick >= 90)
                {
                    m_Notice = m_MissingBlocks.Count == 0
                        ? "Bộ sinh địa hình dùng đủ " + Spec.MiddleBlocks.Length + "/" + Spec.MiddleBlocks.Length + " loại khối giữa"
                        : "Bộ sinh địa hình chỉ có " + (Spec.MiddleBlocks.Length - m_MissingBlocks.Count) + "/" + Spec.MiddleBlocks.Length
                          + " loại khối — THIẾU " + string.Join(", ", m_MissingBlocks);
                }
            }
            Body.gravityScale = gravity;
            m_TerrainAheadMin = worst;
            m_Ok = worst >= Spec.TerrainAheadMin && (!variety || m_MissingBlocks.Count == 0);
        }

        // ---------------------------------------------------------------- camera and overlay
        void BeginRecording(Bounds? target)
        {
            int w = m_Spec.width, h = m_Spec.height;
            m_Rt = new RenderTexture(w, h, 24, RenderTextureFormat.ARGB32);
            m_Tex = new Texture2D(w, h, TextureFormat.RGBA32, false);
            var camGo = new GameObject("__DemoClipCamera__");
            m_Cam = camGo.AddComponent<Camera>();
            m_Cam.orthographic = true;
            m_Cam.orthographicSize = m_CamSize;
            m_Cam.clearFlags = CameraClearFlags.SolidColor;
            m_Cam.backgroundColor = new Color(0.55f, 0.82f, 0.96f, 1f);
            m_Cam.nearClipPlane = 0.01f;
            m_Cam.farClipPlane = 200f;
            m_Cam.enabled = false;
            m_Cam.targetTexture = m_Rt;
            camGo.transform.position = new Vector3(m_CamCenter.x, m_CamCenter.y, -20f);
            m_TargetViewport = "null";
            if (target.HasValue)
            {
                Vector3 a = m_Cam.WorldToViewportPoint(target.Value.min), z = m_Cam.WorldToViewportPoint(target.Value.max);
                m_TargetViewport = "[" + R(a.x) + "," + R(a.y) + "," + R(z.x) + "," + R(z.y) + "]";
            }
            BuildOverlay(target);
#if UNITY_EDITOR
            OpenEncoder(w, h);
#endif
        }

        static int TopSortingLayer()
        {
            SortingLayer[] layers = SortingLayer.layers;
            return layers.Length > 0 ? layers[layers.Length - 1].id : 0;
        }

        static Sprite s_White;

        static Sprite White()
        {
            if (s_White == null)
            {
                var tex = new Texture2D(4, 4, TextureFormat.RGBA32, false);
                var px = new Color32[16];
                for (int i = 0; i < px.Length; i++) px[i] = new Color32(255, 255, 255, 255);
                tex.SetPixels32(px);
                tex.Apply();
                s_White = Sprite.Create(tex, new Rect(0, 0, 4, 4), new Vector2(0.5f, 0.5f), 4f);
            }
            return s_White;
        }

        SpriteRenderer Panel(string name, Color color, int order)
        {
            var go = new GameObject(name);
            go.transform.SetParent(m_Overlay.transform, false);
            var sr = go.AddComponent<SpriteRenderer>();
            sr.sprite = White();
            sr.color = color;
            sr.sortingLayerID = TopSortingLayer();
            sr.sortingOrder = order;
            return sr;
        }

        TextMesh Label(string name, int fontSize, Color color, TextAnchor anchor, int order)
        {
            var go = new GameObject(name);
            go.transform.SetParent(m_Overlay.transform, false);
            var tm = go.AddComponent<TextMesh>();
            tm.font = m_Font;
            tm.fontSize = fontSize;
            tm.characterSize = m_CamSize / 270f * 1.0f;
            tm.anchor = anchor;
            tm.color = color;
            tm.richText = false;
            var mr = go.GetComponent<MeshRenderer>();
            mr.sharedMaterial = m_Font.material;
            mr.sortingLayerID = TopSortingLayer();
            mr.sortingOrder = order;
            return tm;
        }

        void BuildOverlay(Bounds? target)
        {
            if (m_Font == null)
            {
                m_Font = Font.CreateDynamicFontFromOSFont(new[] { "Segoe UI", "Arial", "Tahoma" }, 32);
            }
            m_Overlay = new GameObject("__DemoClipOverlay__");
            bool before = m_Spec.phase == "before";
            Color band = before ? new Color(0.62f, 0.09f, 0.09f, 0.86f) : new Color(0.07f, 0.42f, 0.16f, 0.86f);
            m_TopBg = Panel("top", band, 30000);
            m_BottomBg = Panel("bottom", new Color(0.05f, 0.07f, 0.11f, 0.82f), 30000);
            m_VerdictBg = Panel("verdict", new Color(0, 0, 0, 0), 30001);
            m_NoticeBg = Panel("notice", new Color(0.04f, 0.05f, 0.09f, 0f), 30001);
            m_Top = Label("title", 30, Color.white, TextAnchor.UpperLeft, 30002);
            m_Where = Label("where", 22, new Color(1f, 0.93f, 0.55f), TextAnchor.UpperLeft, 30002);
            m_Rule = Label("rule", 22, new Color(0.92f, 0.95f, 1f), TextAnchor.UpperLeft, 30002);
            m_Bottom = Label("state", 22, Color.white, TextAnchor.MiddleLeft, 30002);
            m_Verdict = Label("verdict", 28, Color.white, TextAnchor.MiddleCenter, 30003);
            m_NoticeText = Label("notice", 30, new Color(1f, 0.9f, 0.4f), TextAnchor.MiddleCenter, 30003);
            m_Top.text = m_Scene.title;
            m_Where.text = m_Scene.where;
            m_Rule.text = m_Scene.rule;
            m_Verdict.text = "";
            if (target.HasValue)
            {
                Bounds b = target.Value;
                b.Expand(0.5f);
                var go = new GameObject("__DemoClipOutline__");
                go.transform.SetParent(m_Overlay.transform, false);
                m_Outline = go.AddComponent<LineRenderer>();
                m_Outline.useWorldSpace = true;
                m_Outline.loop = true;
                m_Outline.positionCount = 4;
                m_Outline.SetPositions(new[]
                {
                    new Vector3(b.min.x, b.min.y, 0f), new Vector3(b.min.x, b.max.y, 0f),
                    new Vector3(b.max.x, b.max.y, 0f), new Vector3(b.max.x, b.min.y, 0f),
                });
                float wdt = m_CamSize / 75f;
                m_Outline.startWidth = m_Outline.endWidth = wdt;
                m_Outline.material = new Material(Shader.Find("Sprites/Default"));
                m_Outline.startColor = m_Outline.endColor = new Color(1f, 0.85f, 0.1f, 1f);
                m_Outline.sortingLayerID = TopSortingLayer();
                m_Outline.sortingOrder = 29999;
            }
        }

        void LayoutOverlay()
        {
            Vector3 c = m_Cam.transform.position;
            float hh = m_Cam.orthographicSize, hw = hh * m_Cam.aspect;
            float z = c.z + 10f;
            float u = hh / 270f;   // one pixel of a 540 px tall frame, in world units
            float topH = 118f * u, botH = (m_Errors > 0 ? 72f : 42f) * u;
            m_TopBg.transform.position = new Vector3(c.x, c.y + hh - topH / 2f, z);
            m_TopBg.transform.localScale = new Vector3(2f * hw, topH, 1f);
            m_BottomBg.transform.position = new Vector3(c.x, c.y - hh + botH / 2f, z);
            m_BottomBg.transform.localScale = new Vector3(2f * hw, botH, 1f);
            float left = c.x - hw + 14f * u;
            m_Top.transform.position = new Vector3(left, c.y + hh - 8f * u, z);
            m_Where.transform.position = new Vector3(left, c.y + hh - 48f * u, z);
            m_Rule.transform.position = new Vector3(left, c.y + hh - 82f * u, z);
            m_Bottom.transform.position = new Vector3(left, c.y - hh + botH / 2f, z);
            m_Verdict.transform.position = new Vector3(c.x, c.y - hh + botH + 40f * u, z);
            m_VerdictBg.transform.position = new Vector3(c.x, c.y - hh + botH + 40f * u, z);
            m_VerdictBg.transform.localScale = new Vector3(2f * hw * 0.92f, 52f * u, 1f);
            m_NoticeText.transform.position = new Vector3(c.x, c.y + 20f * u, z);
            m_NoticeBg.transform.position = new Vector3(c.x, c.y + 20f * u, z);
            m_NoticeBg.transform.localScale = new Vector3(2f * hw * 0.62f, 64f * u, 1f);
            foreach (TextMesh tm in new[] { m_Top, m_Where, m_Rule, m_Bottom, m_Verdict, m_NoticeText })
            {
                tm.characterSize = u * 10f;
            }
        }

        string StateLine()
        {
            var parts = new List<string> { "t = " + T.ToString("0.0", CultureInfo.InvariantCulture) + " s" };
            if (Character != null)
            {
                parts.Add(Dead ? "Nhân vật: ĐÃ CHẾT" : "Nhân vật: CÒN SỐNG");
            }
            if (GameManager.Singleton != null && GameManager.Singleton.m_Coin != null)
            {
                parts.Add("Xu: " + Coins);
            }
            if (m_ChestDrops >= 0) parts.Add("Rương rơi: " + m_ChestDrops + " xu");
            if (!float.IsNaN(m_Rise1)) parts.Add("Nhảy cao: " + R(m_Rise1));
            if (!float.IsNaN(m_Rise2) && m_Scene.check == "no_air_jump") parts.Add("Nhảy 2 lần: " + R(m_Rise2));
            if (m_Scene.scenario == "run_jump" && Body != null && Mathf.Abs(Body.velocity.x) > 0.05f) parts.Add("Tốc độ: " + R(Body.velocity.x));
            if (m_Scene.scenario == "run_jump" && m_Scene.check == "score") parts.Add("Điểm: " + R(Score));
            if (m_Scene.scenario == "fall" && Body != null) parts.Add("y = " + R(Body.position.y));
            if (!string.IsNullOrEmpty(m_Metric)) parts.Add(m_Metric);
            if (!string.IsNullOrEmpty(m_Status)) parts.Add(m_Status);
            string line = string.Join("  ·  ", parts);
            if (m_Errors > 0) line += "\nConsole: " + m_Errors + " lỗi — " + m_FirstError;
            return line;
        }

        void Capture()
        {
            if (m_Cam == null) return;
            if (Character != null && (m_FollowX || m_FollowY || m_FollowUp))
            {
                Vector3 p = Character.transform.position;
                Vector3 cp = m_Cam.transform.position;
                if (m_FollowX) cp.x = Mathf.Lerp(cp.x, p.x + 2.5f, 0.25f);
                if (m_FollowY) cp.y = Mathf.Lerp(cp.y, p.y + 1f, 0.25f);
                else if (m_FollowUp) cp.y = Mathf.Lerp(cp.y, Mathf.Max(m_CamCenter.y, p.y - 1f), 0.25f);
                m_Cam.transform.position = cp;
            }
            LayoutOverlay();
            m_Bottom.text = StateLine();
            m_NoticeText.text = m_Notice;
            m_NoticeBg.color = new Color(0.04f, 0.05f, 0.09f, string.IsNullOrEmpty(m_Notice) ? 0f : 0.85f);
            if (!string.IsNullOrEmpty(m_Notice))
            {
                // Fit the panel to the text (TextMesh rebuilds its mesh when the text is set).
                float u = m_Cam.orthographicSize / 270f;
                float textW = m_NoticeText.GetComponent<MeshRenderer>().bounds.size.x;
                Vector3 sc = m_NoticeBg.transform.localScale;
                m_NoticeBg.transform.localScale = new Vector3(Mathf.Max(textW + 36f * u, 120f * u), sc.y, 1f);
            }
            if (m_Ok.HasValue)
            {
                bool before = m_Spec.phase == "before";
                m_Verdict.text = m_Ok.Value ? m_Scene.verdict_ok : m_Scene.verdict_bad;
                m_VerdictBg.color = m_Ok.Value ? new Color(0.1f, 0.5f, 0.2f, 0.9f) : new Color(0.7f, 0.12f, 0.1f, 0.9f);
            }
            if (m_Outline != null)
            {
                float pulse = 0.6f + 0.4f * Mathf.Abs(Mathf.Sin(T * 3f));
                m_Outline.startColor = m_Outline.endColor = new Color(1f, 0.85f, 0.1f, pulse);
            }

            var prev = RenderTexture.active;
            try
            {
                m_Cam.Render();
                RenderTexture.active = m_Rt;
                m_Tex.ReadPixels(new Rect(0, 0, m_Rt.width, m_Rt.height), 0, 0);
                m_Tex.Apply();
            }
            finally
            {
                RenderTexture.active = prev;
            }
#if UNITY_EDITOR
            if (m_Encoder != null)
            {
                m_Encoder.AddFrame(m_Tex);
            }
#endif
            if (m_Captured % 10 == 0)
            {
                string name = string.Format(CultureInfo.InvariantCulture, "still_{0:D3}.jpg", m_Captured);
                File.WriteAllBytes(Path.Combine(m_Dir, name), ImageConversion.EncodeToJPG(m_Tex, 82));
                m_Stills.Add(name);
            }
            Vector3 vp = Character != null ? m_Cam.WorldToViewportPoint(Character.transform.position) : Vector3.zero;
            m_FrameLog.Add("{\"t\":" + R(T) + ",\"dead\":" + B(Character != null && Dead) + ",\"coins\":"
                + (GameManager.Singleton != null ? Coins : 0) + ",\"vx\":" + R(vp.x) + ",\"vy\":" + R(vp.y) + "}");
            m_Captured++;
        }

#if UNITY_EDITOR
        void OpenEncoder(int w, int h)
        {
            int fps = Mathf.Max(1, Mathf.RoundToInt(1f / FrameTime / Mathf.Max(1, m_Spec.every)));
            var attrs = new UnityEditor.Media.VideoTrackAttributes
            {
                frameRate = new UnityEditor.Media.MediaRational(fps),
                width = (uint)w,
                height = (uint)h,
                includeAlpha = false,
                bitRateMode = UnityEditor.VideoBitrateMode.High,
            };
            foreach (string ext in new[] { ".mp4", ".webm" })
            {
                string path = Path.Combine(m_Dir, "clip" + ext);
                try
                {
                    m_Encoder = new UnityEditor.Media.MediaEncoder(path, attrs);
                    m_VideoPath = "clip" + ext;
                    m_VideoKind = ext == ".mp4" ? "video/mp4" : "video/webm";
                    return;
                }
                catch (Exception ex)
                {
                    Debug.LogWarning("[DemoFaultClips] " + ext + " encoder unavailable: " + ex.Message);
                    m_Encoder = null;
                    if (File.Exists(path)) File.Delete(path);
                }
            }
        }
#endif

        void Finish(string error)
        {
            try { Release("Horizontal"); } catch (Exception) { }
#if UNITY_EDITOR
            if (m_Encoder != null)
            {
                try { m_Encoder.Dispose(); } catch (Exception ex) { error += " encoder: " + ex.Message; }
                m_Encoder = null;
            }
#endif
            int fps = Mathf.Max(1, Mathf.RoundToInt(1f / FrameTime / Mathf.Max(1, m_Spec.every)));
            var j = new List<string>
            {
                "\"id\":" + Q(m_Scene.id),
                "\"phase\":" + Q(m_Spec.phase),
                "\"scenario\":" + Q(m_Scene.scenario),
                "\"check\":" + Q(m_Scene.check ?? ""),
                "\"block\":" + Q(m_Scene.block),
                "\"object\":" + Q(m_Scene.obj),
                "\"video\":" + Q(m_VideoPath),
                "\"video_type\":" + Q(m_VideoKind),
                "\"fps\":" + fps,
                "\"frames\":" + m_Captured,
                "\"duration\":" + R(m_Captured / (float)fps),
                "\"width\":" + m_Spec.width,
                "\"height\":" + m_Spec.height,
                "\"ok\":" + (m_Ok.HasValue ? B(m_Ok.Value) : "null"),
                "\"dead_at\":" + R(m_DeadAt),
                "\"touched_at\":" + R(m_TouchedAt),
                "\"coins_start\":" + m_CoinsStart,
                "\"coins_end\":" + (GameManager.Singleton != null && GameManager.Singleton.m_Coin != null ? Coins : 0),
                "\"chest_drops\":" + m_ChestDrops,
                "\"rise1\":" + N(m_Rise1),
                "\"rise2\":" + N(m_Rise2),
                "\"vx3\":" + N(m_Vx3),
                "\"vx90\":" + N(m_Vx90),
                "\"max_vx\":" + R(m_MaxVx),
                "\"end_screen_frames\":" + m_EndScreenFrames,
                "\"restart_alive\":" + B(m_RestartAlive),
                "\"score_err\":" + N(m_ScoreErr),
                "\"terrain_ahead_min\":" + N(m_TerrainAheadMin),
                "\"blocks_seen\":[" + string.Join(",", m_BlocksSeen.Select(Q)) + "]",
                "\"missing_blocks\":[" + string.Join(",", m_MissingBlocks.Select(Q)) + "]",
                "\"verdict\":" + Q(m_Ok.HasValue ? (m_Ok.Value ? m_Scene.verdict_ok : m_Scene.verdict_bad) : ""),
                "\"error\":" + Q(error),
                "\"log_errors\":" + m_Errors,
                "\"target_viewport\":" + m_TargetViewport,
                "\"first_log_error\":" + Q(m_FirstError),
                "\"stills\":[" + string.Join(",", m_Stills.Select(Q)) + "]",
                "\"log\":[" + string.Join(",", m_FrameLog) + "]",
            };
            File.WriteAllText(Path.Combine(m_Dir, "manifest.json"), "{" + string.Join(",", j) + "}");
            if (m_Cam != null) Object.Destroy(m_Cam.gameObject);
            if (m_Overlay != null) Object.Destroy(m_Overlay);
            if (m_Rt != null) { m_Rt.Release(); Object.Destroy(m_Rt); }
            if (m_Tex != null) Object.Destroy(m_Tex);
            m_Cam = null;
            m_Overlay = null;
            m_Outline = null;
            m_Rt = null;
            m_Tex = null;
            Time.timeScale = 1f;
        }

        static string Q(string s)
        {
            s = s ?? "";
            return "\"" + s.Replace("\\", "\\\\").Replace("\"", "\\\"").Replace("\n", "\\n").Replace("\r", "") + "\"";
        }

        static string B(bool b) => b ? "true" : "false";

        static string N(float v) => float.IsNaN(v) || float.IsInfinity(v) ? "null" : R(v);
    }
}
