// Reference-free runtime probe of RedRunner (scripts/game_audit/runtime). It records raw facts as JSON lines
// (path in the AUDIT_OUT environment variable); every verdict is made later in Python, so the thresholds can be
// tuned without another Unity run. No golden value of the original game is used: it only looks at what the game
// under audit does (positions, deaths, counters, screens, errors) and compares objects of one family.
//
// Records (one JSON object per line, key "k"):
//   phase  begin/end marker of a probe group      s     one frame of a scenario (character, counters, screen, camera)
//   err    logged error / exception / assert      boot  the scene did not reach its start screen
//   meas   a named measurement                    inj   outcome of one injected hazard / coin / chest
//   surf   outcome of one ground tile             tr    terrain state during a long run
//   fps    outcome class of a timed scenario      info  free text
using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;
using NUnit.Framework;
using RedRunner.Characters;
using RedRunner.Collectables;
using RedRunner.Enemies;
using RedRunner.TerrainGeneration;
using RedRunner.UI;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.TestTools;
using UnityStandardAssets.CrossPlatformInput;
using Object = UnityEngine.Object;

namespace RedRunner.Tests.AuditRuntime
{
    [Timeout(1500000)]
    public class AuditRuntimeTests
    {
        const string PlayScene = "Assets/Scenes/Play.unity";
        const float FixedStep = 0.02f;
        const float FarX = -3000f, FarY = 50f;
        static readonly CultureInfo Inv = CultureInfo.InvariantCulture;

        static StreamWriter s_Out;
        static string s_Scenario = "";
        static int s_Frame;

        RedCharacter Ch;
        Rigidbody2D Body;
        bool Loaded, Recording;
        Animator m_DeadAnimator;
        string m_DeadParam;
        float m_Score;
        string m_SaveDir;
        readonly HashSet<string> m_Buttons = new HashSet<string>(), m_Axes = new HashSet<string>();

        // ---------------------------------------------------------------- output

        static string Esc(string s)
        {
            if (s == null) return "";
            var sb = new StringBuilder(s.Length + 8);
            foreach (char c in s)
            {
                if (c == '"') sb.Append("\\\"");
                else if (c == '\\') sb.Append("\\\\");
                else if (c == '\n') sb.Append("\\n");
                else if (c == '\r') { }
                else if (c == '\t') sb.Append("\\t");
                else if (c < 32) sb.Append(' ');
                else sb.Append(c);
            }
            return sb.ToString();
        }

        static string Q(string s) { return "\"" + Esc(s) + "\""; }

        static string N(float v)
        {
            if (float.IsNaN(v) || float.IsInfinity(v)) return "\"" + v.ToString(Inv) + "\"";
            return v.ToString("0.####", Inv);
        }

        static string B(bool b) { return b ? "true" : "false"; }

        static void Emit(string json)
        {
            if (s_Out == null)
            {
                string path = Environment.GetEnvironmentVariable("AUDIT_OUT");
                if (string.IsNullOrEmpty(path)) path = Path.Combine(Path.GetTempPath(), "audit-runtime.jsonl");
                s_Out = new StreamWriter(path, true, new UTF8Encoding(false)) { AutoFlush = true };
            }
            s_Out.WriteLine(json);
        }

        static void Meas(string key, string valueJson)
        {
            Emit("{\"k\":\"meas\",\"sc\":" + Q(s_Scenario) + ",\"key\":" + Q(key) + ",\"v\":" + valueJson + "}");
        }

        static void OnLog(string msg, string stack, LogType type)
        {
            if (type == LogType.Warning || type == LogType.Log) return;
            Emit("{\"k\":\"err\",\"sc\":" + Q(s_Scenario) + ",\"f\":" + s_Frame + ",\"type\":" + Q(type.ToString()) +
                 ",\"msg\":" + Q(msg.Length > 600 ? msg.Substring(0, 600) : msg) + ",\"stack\":" +
                 Q(stack != null && stack.Length > 2000 ? stack.Substring(0, 2000) : stack) + "}");
        }

        // ---------------------------------------------------------------- set-up

        [UnitySetUp]
        public IEnumerator SetUp()
        {
            LogAssert.ignoreFailingMessages = true;   // a game exception must not abort the trace
            Application.logMessageReceived += OnLog;
            m_SaveDir = Path.Combine(Path.GetTempPath(), "audit-rt-saves-" + Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(m_SaveDir);
            GameManager.SaveDirectory = m_SaveDir;
            GameManager.RealtimeWaits = false;
            CrossPlatformInputManager.SwitchActiveInputMethod(CrossPlatformInputManager.ActiveInputMethod.Touch);
            Time.timeScale = 1f;
            Time.captureDeltaTime = FixedStep;
            Recording = false;
            yield return null;
        }

        [UnityTearDown]
        public IEnumerator TearDown()
        {
            foreach (string a in m_Axes) CrossPlatformInputManager.SetAxisZero(a);
            foreach (string b in m_Buttons) CrossPlatformInputManager.SetButtonUp(b);
            m_Axes.Clear();
            m_Buttons.Clear();
            CrossPlatformInputManager.SwitchActiveInputMethod(CrossPlatformInputManager.ActiveInputMethod.Hardware);
            GameManager.OnScoreChanged -= OnScore;
            Application.logMessageReceived -= OnLog;
            Scene empty = SceneManager.CreateScene("AuditEmpty" + Guid.NewGuid().ToString("N"));
            SceneManager.SetActiveScene(empty);
            var old = new List<Scene>();
            for (int i = 0; i < SceneManager.sceneCount; i++)
            {
                Scene sc = SceneManager.GetSceneAt(i);
                if (sc != empty) old.Add(sc);
            }
            foreach (Scene sc in old) yield return SceneManager.UnloadSceneAsync(sc);
            Time.captureDeltaTime = 0f;
            Time.timeScale = 1f;
            GameManager.RealtimeWaits = true;
            GameManager.SaveDirectory = null;
            try { Directory.Delete(m_SaveDir, true); } catch (Exception) { }
        }

        // ---------------------------------------------------------------- probe group runner

        /// <summary>Runs `root`, catching an exception thrown anywhere in it (also in nested enumerators).</summary>
        IEnumerator Safe(string name, IEnumerator root)
        {
            float t0 = Time.realtimeSinceStartup;
            Emit("{\"k\":\"phase\",\"name\":" + Q(name) + ",\"ev\":\"begin\"}");
            var stack = new Stack<IEnumerator>();
            stack.Push(root);
            while (stack.Count > 0)
            {
                IEnumerator top = stack.Peek();
                bool more = false;
                try { more = top.MoveNext(); }
                catch (Exception e)
                {
                    Emit("{\"k\":\"err\",\"sc\":" + Q(s_Scenario) + ",\"f\":" + s_Frame + ",\"type\":\"ProbeException\",\"msg\":" +
                         Q(e.GetType().Name + ": " + e.Message) + ",\"stack\":" + Q(e.StackTrace) + "}");
                    break;
                }
                if (!more) { stack.Pop(); continue; }
                if (top.Current is IEnumerator inner) { stack.Push(inner); continue; }
                yield return top.Current;
            }
            Emit("{\"k\":\"phase\",\"name\":" + Q(name) + ",\"ev\":\"end\",\"wall\":" + N(Time.realtimeSinceStartup - t0) + "}");
        }

        [UnityTest] public IEnumerator A_Scenarios() { yield return Safe("scenarios", ScenarioGroup()); }
        [UnityTest] public IEnumerator B_Timing() { yield return Safe("timing", TimingGroup()); }
        [UnityTest] public IEnumerator C_Injection() { yield return Safe("injection", InjectionGroup()); }
        [UnityTest] public IEnumerator D_Terrain() { yield return Safe("terrain", TerrainGroup()); }

        // ---------------------------------------------------------------- game helpers

        void OnScore(float s, float h, float l) { m_Score = s; }

        static readonly System.Reflection.FieldInfo ScoreField =
            typeof(GameManager).GetField("m_Score", System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Instance);

        /// <summary>The game's current score (its private field, so a restart that forgets to reset it is seen); falls back to the last event.</summary>
        float ReadScore()
        {
            if (ScoreField != null && GameManager.Singleton != null) return (float)ScoreField.GetValue(GameManager.Singleton);
            return m_Score;
        }

        bool Dead { get { return Ch != null && Ch.IsDead != null && Ch.IsDead.Value; } }
        bool Grounded { get { return Ch != null && Ch.GroundCheck != null && Ch.GroundCheck.IsGrounded; } }
        int Coins { get { return GameManager.Singleton != null ? GameManager.Singleton.m_Coin.Value : -1; } }

        static List<string> OpenScreens()
        {
            var l = new List<string>();
            if (UIManager.Singleton == null) return l;
            foreach (UIScreen s in UIManager.Singleton.UISCREENS)
                if (s != null && s.IsOpen) l.Add(s.gameObject.name);
            l.Sort();
            return l;
        }

        static bool ScreenOpen(UIScreenInfo info)
        {
            if (UIManager.Singleton == null) return false;
            UIScreen s = UIManager.Singleton.GetUIScreen(info);
            return s != null && s.IsOpen;
        }

        static bool EndScreenOpen() { return ScreenOpen(UIScreenInfo.END_SCREEN); }

        IEnumerator LoadGame(int seed, bool start = true)
        {
            Loaded = false;
            Time.timeScale = 1f;
            GameManager.OnScoreChanged -= OnScore;
            UnityEngine.Random.InitState(seed);
            SceneManager.LoadScene(PlayScene, LoadSceneMode.Single);
            int frames = 0;
            while (true)
            {
                yield return null;
                frames++;
                if (frames > 200)
                {
                    Emit("{\"k\":\"boot\",\"ok\":false,\"reason\":\"the Play scene does not open its start screen within 200 frames\",\"screens\":" +
                         Q(string.Join(",", OpenScreens().ToArray())) + "}");
                    yield break;
                }
                if (GameManager.Singleton == null || UIManager.Singleton == null) continue;
                UIScreen ss = UIManager.Singleton.GetUIScreen(UIScreenInfo.START_SCREEN);
                if (ss != null && ss.IsOpen) break;
            }
            Ch = Object.FindObjectOfType<RedCharacter>();
            if (Ch == null || Ch.Rigidbody2D == null)
            {
                Emit("{\"k\":\"boot\",\"ok\":false,\"reason\":\"the Play scene has no RedCharacter with a Rigidbody2D\"}");
                yield break;
            }
            Body = Ch.Rigidbody2D;
            m_DeadAnimator = null; m_DeadParam = null;
            foreach (Animator a in Ch.GetComponentsInChildren<Animator>(true))
            {
                if (a.runtimeAnimatorController == null) continue;
                foreach (AnimatorControllerParameter ap in a.parameters)
                    if (m_DeadParam == null && ap.type == AnimatorControllerParameterType.Bool && ap.name.IndexOf("dead", StringComparison.OrdinalIgnoreCase) >= 0)
                    { m_DeadAnimator = a; m_DeadParam = ap.name; }
            }
            foreach (Rigidbody2D b in Ch.GetComponentsInChildren<Rigidbody2D>(true)) b.interpolation = RigidbodyInterpolation2D.None;
            m_Score = 0f;
            GameManager.OnScoreChanged += OnScore;
            s_Frame = 0;
            Loaded = true;
            if (start) StartRun();
        }

        void StartRun()
        {
            UIScreen inGame = UIManager.Singleton.GetUIScreen(UIScreenInfo.IN_GAME_SCREEN);
            if (inGame != null) UIManager.Singleton.OpenScreen(inGame);
            GameManager.Singleton.StartGame();
            s_Frame = 0;
        }

        /// <summary>What the end screen's restart button does.</summary>
        void RestartGame()
        {
            GameManager.Singleton.Reset();
            UIManager.Singleton.OpenScreen(UIManager.Singleton.GetUIScreen(UIScreenInfo.IN_GAME_SCREEN));
            GameManager.Singleton.StartGame();
            s_Frame = 0;
        }

        /// <summary>Back to a live character without waiting for the end screen (pending death coroutines are stopped).</summary>
        IEnumerator Revive()
        {
            GameManager.Singleton.StopAllCoroutines();
            GameManager.Singleton.Reset();
            GameManager.Singleton.StartGame();
            yield return Frames(2);
        }

        void Hold(string axis, float v) { m_Axes.Add(axis); CrossPlatformInputManager.SetAxis(axis, v); }
        void Release(string axis) { CrossPlatformInputManager.SetAxisZero(axis); }

        IEnumerator Tap(string button)
        {
            m_Buttons.Add(button);
            CrossPlatformInputManager.SetButtonDown(button);
            yield return null;
            s_Frame++;
            Step();
            CrossPlatformInputManager.SetButtonUp(button);
        }

        IEnumerator Frames(int n)
        {
            for (int i = 0; i < n; i++)
            {
                yield return null;
                s_Frame++;
                Step();
            }
        }

        void Place(Vector2 p)
        {
            Body.position = p;
            Ch.transform.position = new Vector3(p.x, p.y, Ch.transform.position.z);
            Body.velocity = Vector2.zero;
        }

        static bool IsBad(float v) { return float.IsNaN(v) || float.IsInfinity(v); }

        void Step()
        {
            if (!Recording || Ch == null) return;
            Vector2 p = Body != null ? Body.position : (Vector2)Ch.transform.position;
            Vector2 v = Body != null ? Body.velocity : Vector2.zero;
            Camera cam = Camera.main;
            var sb = new StringBuilder(256);
            sb.Append("{\"k\":\"s\",\"sc\":").Append(Q(s_Scenario)).Append(",\"f\":").Append(s_Frame)
              .Append(",\"x\":").Append(N(p.x)).Append(",\"y\":").Append(N(p.y))
              .Append(",\"vx\":").Append(N(v.x)).Append(",\"vy\":").Append(N(v.y))
              .Append(",\"dead\":").Append(B(Dead)).Append(",\"gr\":").Append(B(Grounded))
              .Append(",\"coins\":").Append(Coins).Append(",\"score\":").Append(N(ReadScore()))
              .Append(",\"ts\":").Append(N(Time.timeScale))
              .Append(",\"run\":").Append(B(GameManager.Singleton != null && GameManager.Singleton.gameRunning))
              .Append(",\"scr\":").Append(Q(string.Join(",", OpenScreens().ToArray())))
              .Append(",\"end\":").Append(B(EndScreenOpen())).Append(",\"pause\":").Append(B(ScreenOpen(UIScreenInfo.PAUSE_SCREEN)))
              .Append(",\"ad\":").Append(m_DeadAnimator == null ? "null" : B(m_DeadAnimator.GetBool(m_DeadParam)));
            if (cam != null) sb.Append(",\"cx\":").Append(N(cam.transform.position.x)).Append(",\"cy\":").Append(N(cam.transform.position.y));
            if (s_Frame % 10 == 0)
            {
                int blocks = Object.FindObjectsOfType<Block>().Count(b => !(b is BackgroundBlock) && b.transform.position.x > FarX / 2f);
                sb.Append(",\"n\":{\"coin\":").Append(Object.FindObjectsOfType<Coin>().Length)
                  .Append(",\"enemy\":").Append(Object.FindObjectsOfType<Enemy>().Length)
                  .Append(",\"block\":").Append(blocks)
                  .Append(",\"tr\":").Append(Object.FindObjectsOfType<Transform>().Length).Append("}");
            }
            sb.Append("}");
            Emit(sb.ToString());
        }

        static string Hier(Transform t, Transform root)
        {
            var parts = new List<string>();
            for (Transform c = t; c != null && c != root.parent; c = c.parent) parts.Add(c.name);
            parts.Reverse();
            return string.Join("/", parts.ToArray());
        }

        // ---------------------------------------------------------------- group A: scenarios (recorder, invariants, metamorphic)

        /// <summary>A bot that jumps at the edge of a gap and in front of a hazard (looks at the physics scene only).</summary>
        float m_BestX;
        int m_BestFrame;

        bool ShouldJump()
        {
            if (!Grounded || Dead) return false;
            Vector2 p = Body.position;
            if (p.x > m_BestX + 0.3f) { m_BestX = p.x; m_BestFrame = s_Frame; }
            if (s_Frame - m_BestFrame > 40 && (s_Frame - m_BestFrame) % 25 == 0) return true;   // blocked: try a jump
            float look = 0.8f + Mathf.Max(Body.velocity.x, 3f) * 0.3f;
            int ground = LayerMask.GetMask("Ground");
            RaycastHit2D hit = Physics2D.Raycast(new Vector2(p.x + look, p.y), Vector2.down, 6f, ground);
            if (hit.collider == null) return true;
            foreach (Collider2D c in Physics2D.OverlapBoxAll(new Vector2(p.x + look * 0.9f, p.y + 0.5f), new Vector2(look, 2.5f), 0f))
                if (c.GetComponentInParent<Enemy>() != null) return true;
            return false;
        }

        IEnumerator Idle(string sc, int frames)
        {
            yield return LoadGame(1);
            if (!Loaded) yield break;
            s_Scenario = sc; Recording = true;
            yield return Frames(frames);
            Recording = false;
        }

        /// <summary>Run right, jump now and then, until the end screen; a character that survives is killed through its API.</summary>
        IEnumerator RunScript(string sc, int seed, int maxFrames, bool restartAfter)
        {
            yield return LoadGame(seed);
            if (!Loaded) yield break;
            s_Scenario = sc; Recording = true;
            m_BestX = -1000f; m_BestFrame = 0;
            Hold("Horizontal", 1f);
            int deadAt = -1;
            bool forced = false;
            for (int i = 0; i < maxFrames + 400; i++)
            {
                if (!forced && i >= maxFrames && deadAt < 0)
                {
                    forced = true;
                    Meas("forced_death", "true");
                    Ch.Die();
                }
                if (sc == "run2" && i % 97 == 50 && !Dead) yield return Tap(i % 2 == 0 ? "Guard" : "Fire");
                else if (i < maxFrames && ShouldJump()) yield return Tap("Jump");
                else yield return Frames(1);
                if (Dead && deadAt < 0) { deadAt = s_Frame; Meas("death_frame", deadAt.ToString(Inv)); }
                if (deadAt >= 0 && s_Frame - deadAt > 140) break;
            }
            Release("Horizontal");
            if (restartAfter)
            {
                s_Scenario = sc + "_restart";
                RestartGame();
                yield return Frames(45);
            }
            Recording = false;
        }

        IEnumerator MotionScript()
        {
            yield return LoadGame(1);
            if (!Loaded) yield break;
            s_Scenario = "motion"; Recording = true;
            yield return Frames(40);
            Meas("settled_grounded", B(Grounded && !Dead));
            float x0 = Body.position.x;
            Hold("Horizontal", 1f);
            for (int i = 1; i <= 50 && !Dead; i++)
            {
                yield return Frames(1);
                if (i == 3 || i == 10 || i == 50) Meas("vx_" + i, N(Body.velocity.x));
            }
            Meas("run_dx", N(Body.position.x - x0));
            Release("Horizontal");
            yield return Frames(30);
            if (!Dead && Grounded)
            {
                float y0 = Body.position.y;
                yield return Tap("Jump");
                float apex = y0;
                int air = 0, landed = -1;
                for (int i = 0; i < 150; i++)
                {
                    yield return Frames(1);
                    apex = Mathf.Max(apex, Body.position.y);
                    if (!Grounded) air++;
                    if (air > 3 && Grounded) { landed = i; break; }
                }
                Meas("jump_rise", N(apex - y0));
                Meas("jump_landed_frames", landed.ToString(Inv));
                Meas("jump_left_ground", B(air > 3));
            }
            Recording = false;
        }

        IEnumerator ScenarioGroup()
        {
            yield return Idle("fresh", 45);
            yield return MotionScript();
            yield return RunScript("run1", 1, 1500, true);
            yield return RunScript("run1b", 1, 1500, false);
            yield return RunScript("run2", 2, 2000, false);
            yield return RunScript("run3", 3, 2000, false);
            yield return PauseScript();
            yield return StartScreenScript();
        }

        static UnityEngine.UI.Button FindButton(UIScreenInfo info, string key)
        {
            UIScreen screen = UIManager.Singleton != null ? UIManager.Singleton.GetUIScreen(info) : null;
            if (screen == null) return null;
            return screen.GetComponentsInChildren<UnityEngine.UI.Button>(true)
                .FirstOrDefault(b => b.name.IndexOf(key, StringComparison.OrdinalIgnoreCase) >= 0);
        }

        /// <summary>Pauses and resumes through the screens' own buttons (their onClick), as a player would.</summary>
        IEnumerator PauseScript()
        {
            yield return LoadGame(1);
            if (!Loaded) yield break;
            s_Scenario = "pause"; Recording = true;
            yield return Frames(40);
            Hold("Horizontal", 1f);
            yield return Frames(10);
            var pauseBtn = FindButton(UIScreenInfo.IN_GAME_SCREEN, "pause");
            Meas("pause_button", B(pauseBtn != null));
            if (pauseBtn != null)
            {
                pauseBtn.onClick.Invoke();
                yield return Frames(30);
                var resumeBtn = FindButton(UIScreenInfo.PAUSE_SCREEN, "resume");
                Meas("resume_button", B(resumeBtn != null));
                if (resumeBtn != null) resumeBtn.onClick.Invoke();
                yield return Frames(20);
            }
            Release("Horizontal");
            Recording = false;
        }

        IEnumerator StartScreenScript()
        {
            yield return LoadGame(1, false);
            if (!Loaded) yield break;
            s_Scenario = "start_screen"; Recording = true;
            yield return Frames(30);
            Recording = false;
        }

        // ---------------------------------------------------------------- group B: frame-rate independence

        IEnumerator Timed(string sc, int fps, bool jump)
        {
            Time.captureDeltaTime = 1f / fps;
            yield return LoadGame(1);
            if (!Loaded) { Time.captureDeltaTime = FixedStep; yield break; }
            s_Scenario = sc;
            Recording = false;
            int f = 0, deadF = -1, endF = -1, limit = 7 * fps;
            float y0 = Body.position.y, apex = y0, x1 = float.NaN, x2 = float.NaN;
            int jumpF = fps + fps / 2;   // 1.5 s: the character has settled
            if (!jump) Hold("Horizontal", 1f);
            for (f = 1; f <= limit; f++)
            {
                if (jump && f == jumpF) { m_Buttons.Add("Jump"); CrossPlatformInputManager.SetButtonDown("Jump"); y0 = Body.position.y; apex = y0; }
                if (jump && f == jumpF + 2) CrossPlatformInputManager.SetButtonUp("Jump");
                yield return null;
                s_Frame++;
                if (f == fps) x1 = Body.position.x;
                if (f == 2 * fps) x2 = Body.position.x;
                if (!jump || f >= jumpF) apex = Mathf.Max(apex, Body.position.y);
                if (Dead && deadF < 0) deadF = f;
                if (EndScreenOpen() && endF < 0) { endF = f; if (!jump) break; }
                if (jump && f > 4 * fps + fps / 2) break;
            }
            Release("Horizontal");
            Emit("{\"k\":\"fps\",\"sc\":" + Q(sc) + ",\"fps\":" + fps + ",\"t_death\":" + N(deadF < 0 ? -1f : (float)deadF / fps) +
                 ",\"t_end\":" + N(endF < 0 ? -1f : (float)endF / fps) + ",\"x1\":" + N(x1) + ",\"x2\":" + N(x2) +
                 ",\"rise\":" + N(apex - y0) + ",\"dead\":" + B(Dead) + "}");
            Time.captureDeltaTime = FixedStep;
        }

        IEnumerator TimingGroup()
        {
            foreach (int fps in new[] { 30, 60, 120 })
            {
                yield return Timed("run_off_start", fps, false);
                yield return Timed("standing_jump", fps, true);
            }
        }

        // ---------------------------------------------------------------- group C: state injection

        struct BlockPrefab { public string path; public GameObject prefab; }

        static List<BlockPrefab> BlockPrefabs()
        {
            var list = new List<BlockPrefab>();
            foreach (string guid in UnityEditor.AssetDatabase.FindAssets("t:Prefab", new[] { "Assets" }))
            {
                string path = UnityEditor.AssetDatabase.GUIDToAssetPath(guid);
                if (path.Contains("/Tests/")) continue;
                GameObject go = UnityEditor.AssetDatabase.LoadAssetAtPath<GameObject>(path);
                if (go != null && go.GetComponent<Block>() != null && go.GetComponent<BackgroundBlock>() == null)
                    list.Add(new BlockPrefab { path = path, prefab = go });
            }
            list.Sort((a, b) => string.CompareOrdinal(a.path, b.path));
            return list;
        }

        static string SourceFile(GameObject instance, string fallback)
        {
            try
            {
                Object src = UnityEditor.PrefabUtility.GetCorrespondingObjectFromSource(instance);
                string p = src != null ? UnityEditor.AssetDatabase.GetAssetPath(src) : "";
                return string.IsNullOrEmpty(p) ? fallback : p;
            }
            catch (Exception) { return fallback; }
        }

        string InjJson(string fam, string block, string path, Component c, GameObject copy, string res)
        {
            return "{\"k\":\"inj\",\"fam\":" + Q(fam) + ",\"block\":" + Q(block) + ",\"file\":" + Q(path) + ",\"obj\":" + Q(c.gameObject.name) +
                   ",\"hier\":" + Q(Hier(c.transform, copy.transform)) + ",\"src\":" + Q(SourceFile(c.gameObject, path)) + ",\"res\":{" + res + "}}";
        }

        void EmitInj(string fam, string block, string path, Component c, GameObject copy, string res)
        {
            Emit(InjJson(fam, block, path, c, copy, res));
        }

        static List<BlockPrefab> StandalonePrefabs(List<BlockPrefab> blocks)
        {
            var list = new List<BlockPrefab>();
            foreach (string guid in UnityEditor.AssetDatabase.FindAssets("t:Prefab", new[] { "Assets" }))
            {
                string path = UnityEditor.AssetDatabase.GUIDToAssetPath(guid);
                if (path.Contains("/Tests/") || blocks.Any(b => b.path == path)) continue;
                GameObject go = UnityEditor.AssetDatabase.LoadAssetAtPath<GameObject>(path);
                if (go == null || go.GetComponentInChildren<Block>(true) != null || go.GetComponentInChildren<Character>(true) != null) continue;
                if (go.GetComponentInChildren<Enemy>(true) == null && go.GetComponentInChildren<Chest>(true) == null &&
                    go.GetComponentsInChildren<Coin>(true).All(c => c is CoinRigidbody2D)) continue;
                list.Add(new BlockPrefab { path = path, prefab = go });
            }
            list.Sort((a, b) => string.CompareOrdinal(a.path, b.path));
            return list;
        }

        IEnumerator InjectionGroup()
        {
            yield return LoadGame(1);
            if (!Loaded) yield break;
            s_Scenario = "inject";
            Recording = false;
            float gravity = Body.gravityScale;
            List<BlockPrefab> blocks = BlockPrefabs();
            Meas("block_prefabs", blocks.Count.ToString(Inv));
            foreach (BlockPrefab bp in blocks) yield return ProbePrefab(bp, true, gravity);
            List<BlockPrefab> standalone = StandalonePrefabs(blocks);
            Meas("standalone_prefabs", standalone.Count.ToString(Inv));
            foreach (BlockPrefab bp in standalone) yield return ProbePrefab(bp, false, gravity);
            Body.gravityScale = gravity;
        }

        /// <summary>One prefab (a terrain block, or a standalone hazard / coin / chest prefab) instantiated far away and probed.</summary>
        IEnumerator ProbePrefab(BlockPrefab bp, bool isBlock, float gravity)
        {
            string block = Path.GetFileNameWithoutExtension(bp.path);
            s_Scenario = (isBlock ? "inject:" : "standalone:") + block;
            GameObject copy = Object.Instantiate(bp.prefab, new Vector3(FarX, FarY, bp.prefab.transform.position.z), bp.prefab.transform.rotation);
            yield return Frames(2);
            if (isBlock) EmitBlockInfo(block, bp.path, copy);
            // objects that are switched off in the prefab (a peer that is off while the others are on)
            foreach (Component c in copy.GetComponentsInChildren<Component>(true))
            {
                string fam = c is Enemy ? c.GetType().Name : (c is Chest ? "Chest" : (c is Coin && !(c is CoinRigidbody2D) ? "Coin" : null));
                if (fam != null && !c.gameObject.activeInHierarchy)
                    EmitInj(fam, block, bp.path, c, copy, "\"inactive\":true");
            }
            yield return MoverProbe(block, bp.path, copy, gravity);
            Enemy[] enemies = copy.GetComponentsInChildren<Enemy>(false);
            Coin[] coins = copy.GetComponentsInChildren<Coin>(false).Where(c => !(c is CoinRigidbody2D)).ToArray();
            Chest[] chests = copy.GetComponentsInChildren<Chest>(false);
            foreach (Enemy e in copy.GetComponentsInChildren<Enemy>(true)) e.gameObject.SetActive(false);
            foreach (Chest c in chests) c.gameObject.SetActive(false);
            foreach (Coin c in coins) c.gameObject.SetActive(false);
            yield return Frames(1);
            if (isBlock)
            {
                yield return SurfaceProbe(block, bp.path, copy);
                if (!Loaded || Dead) { yield return Revive(); }
            }
            foreach (Coin c in coins) c.gameObject.SetActive(true);

            // --- hazards
            foreach (Enemy e in enemies)
            {
                if (e == null) continue;
                e.gameObject.SetActive(true);
                foreach (Coin c in coins) c.gameObject.SetActive(false);
                yield return Frames(1);
                string res = "";
                yield return HazardProbe(e, r => res = r);
                e.gameObject.SetActive(false);
                EmitInj(e.GetType().Name, block, bp.path, e, copy, res);
                if (Dead) yield return Revive();
            }
            foreach (Enemy e in copy.GetComponentsInChildren<Enemy>(true)) e.gameObject.SetActive(false);
            foreach (Coin c in coins) c.gameObject.SetActive(true);

            // --- coins (removal is checked once for the whole block, after the particle time)
            var pending = new List<KeyValuePair<Coin, string>>();
            foreach (Coin c in coins)
            {
                if (c == null) continue;
                if (Dead) yield return Revive();
                Body.gravityScale = 0f;
                int before = Coins;
                Place(c.transform.position);
                int within = -1;
                for (int i = 1; i <= 8; i++)
                {
                    yield return Frames(1);
                    if (Coins > before) { within = i; break; }
                }
                int delta = Coins - before;
                yield return Frames(2);
                Place(new Vector2(FarX - 500f, FarY));
                yield return Frames(2);
                int after = Coins - before;
                bool gone = c == null || !c.gameObject.activeInHierarchy || (c.Collider2D != null && !c.Collider2D.enabled);
                pending.Add(new KeyValuePair<Coin, string>(c, InjJson("Coin", block, bp.path, c, copy,
                    "\"delta\":" + delta + ",\"total\":" + after + ",\"frames\":" + within + ",\"hidden_after\":" + B(gone) + ",\"removed\":@@")));
                Body.gravityScale = gravity;
            }
            if (pending.Count > 0)
            {
                Body.gravityScale = 0f;
                Place(new Vector2(FarX - 500f, FarY));
                yield return Frames(150);
                Body.gravityScale = gravity;
            }
            if (Dead) yield return Revive();
            foreach (var kv in pending) Emit(kv.Value.Replace("@@", B(kv.Key == null)));

            // --- chests (first pass on the copy that was used for the rest, then fresh copies with other seeds)
            foreach (Chest ch in chests)
            {
                if (ch == null) continue;
                yield return ChestProbe(ch, block, bp.path, copy, 0, gravity);
            }
            if (chests.Length > 0)
            {
                for (int rep = 1; rep <= 5; rep++)
                {
                    UnityEngine.Random.InitState(100 + rep);
                    GameObject c2 = Object.Instantiate(bp.prefab, new Vector3(FarX - 300f * rep, FarY, bp.prefab.transform.position.z), bp.prefab.transform.rotation);
                    yield return Frames(1);
                    foreach (Enemy e in c2.GetComponentsInChildren<Enemy>(true)) e.gameObject.SetActive(false);
                    foreach (Chest ch in c2.GetComponentsInChildren<Chest>(false))
                        yield return ChestProbe(ch, block, bp.path, c2, rep, gravity);
                    Object.Destroy(c2);
                }
            }
            if (Dead) yield return Revive();
            Object.Destroy(copy);
            yield return Frames(1);
        }

        /// <summary>Declared width of a block against the extent of its drawn sprites.</summary>
        void EmitBlockInfo(string block, string path, GameObject copy)
        {
            Block b = copy.GetComponent<Block>();
            if (b == null) return;
            float x0 = copy.transform.position.x;
            float lo = float.MaxValue, hi = float.MinValue;
            foreach (SpriteRenderer r in copy.GetComponentsInChildren<SpriteRenderer>(false))
            {
                lo = Mathf.Min(lo, r.bounds.min.x - x0);
                hi = Mathf.Max(hi, r.bounds.max.x - x0);
            }
            if (lo > hi) return;
            Emit("{\"k\":\"binfo\",\"block\":" + Q(block) + ",\"file\":" + Q(path) + ",\"width\":" + N(b.Width) + ",\"left\":" + N(lo) + ",\"right\":" + N(hi) + "}");
        }

        IEnumerator ChestProbe(Chest ch, string block, string path, GameObject copy, int rep, float gravity)
        {
            if (Dead) yield return Revive();
            ch.gameObject.SetActive(true);
            Body.gravityScale = 0f;
            Collider2D cc = ch.GetComponent<Collider2D>();
            Vector2 at = cc != null ? (Vector2)cc.bounds.center : (Vector2)ch.transform.position;
            Place(at);
            int firstDrop = -1;
            for (int i = 1; i <= 40; i++)
            {
                yield return Frames(1);
                if (ch.GetComponentsInChildren<CoinRigidbody2D>(true).Length > 0) { firstDrop = i; break; }
            }
            Place(new Vector2(FarX - 100f, FarY + 30f));
            yield return Frames(40);
            CoinRigidbody2D[] dropped = ch.GetComponentsInChildren<CoinRigidbody2D>(true);
            int n = dropped.Length;
            int gain = 0, tried = 0;
            foreach (CoinRigidbody2D d in dropped.Take(2))
            {
                if (d == null || d.Collider2D == null || !d.Collider2D.enabled) continue;
                int b0 = Coins;
                Place(d.transform.position);
                tried++;
                for (int i = 0; i < 6; i++)
                {
                    yield return Frames(1);
                    if (Coins > b0) break;
                }
                gain += Coins - b0;
                Place(new Vector2(FarX - 100f, FarY + 30f));
                yield return Frames(2);
            }
            float mx = 0f, my = 0f, wx = 0f;
            if (n > 0)
            {
                Vector3 c0 = ch.transform.position;
                mx = dropped.Where(d => d != null).Average(d => d.transform.position.x - c0.x);
                my = dropped.Where(d => d != null).Average(d => d.transform.position.y - c0.y);
                wx = dropped.Where(d => d != null).Max(d => d.transform.position.x) - dropped.Where(d => d != null).Min(d => d.transform.position.x);
            }
            EmitInj("Chest", block, path, ch, copy, "\"mx\":" + N(mx) + ",\"my\":" + N(my) + ",\"wx\":" + N(wx) + ",\"opened\":" + B(n > 0) + ",\"first_drop\":" + firstDrop + ",\"n\":" + n +
                ",\"min\":" + ch.MinimumCoins + ",\"max\":" + ch.MaximumCoins + ",\"collect_tried\":" + tried + ",\"collect_gain\":" + gain + ",\"rep\":" + rep);
            Body.gravityScale = gravity;
        }


        /// <summary>Outcome vector of a hazard: killed when the character is held in its collider (no gravity), and killed when dropped on it.</summary>
        IEnumerator HazardProbe(Enemy e, Action<string> done)
        {
            Collider2D col = e.Collider2D != null ? e.Collider2D : e.GetComponentInChildren<Collider2D>(true);
            if (col == null || !col.enabled) { done("\"collider\":false,\"inside\":false,\"above\":false,\"killed\":false"); yield break; }
            float gravity = Body.gravityScale;
            Bounds b = col.bounds;
            Body.gravityScale = 0f;
            Place(b.center);
            bool inside = false, above = false;
            int at = -1;
            for (int i = 1; i <= 25 && !inside; i++)
            {
                yield return Frames(1);
                if (Dead) { inside = true; at = i; }
            }
            if (Dead) yield return Revive();
            Body.gravityScale = gravity;
            Place(new Vector2(b.center.x, b.max.y + 0.9f));
            for (int i = 1; i <= 60 && !above; i++)
            {
                yield return Frames(1);
                if (Dead) above = true;
            }
            Body.gravityScale = gravity;
            done("\"collider\":true,\"inside\":" + B(inside) + ",\"above\":" + B(above) + ",\"killed\":" + B(inside || above) + ",\"frames\":" + at);
        }

        static bool HasPath(RedRunner.Utilities.PathFollower f)
        {
            var fld = typeof(RedRunner.Utilities.PathFollower).GetField("m_PathDefinition", System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Instance);
            if (fld == null) return true;
            object v = fld.GetValue(f);
            return v is Object o && o != null;
        }

        /// <summary>Path followers (moving hazards) of the block copy: how far each moves when released, far from the character.</summary>
        IEnumerator MoverProbe(string block, string path, GameObject copy, float gravity)
        {
            RedRunner.Utilities.PathFollower[] fs = copy.GetComponentsInChildren<RedRunner.Utilities.PathFollower>(false);
            var objs = copy.GetComponentsInChildren<Component>(false).Where(c => c is Enemy || c is Chest || (c is Coin && !(c is CoinRigidbody2D))).ToArray();
            if (fs.Length == 0 && objs.Length == 0) yield break;
            Vector3[] objStart = objs.Select(o => o.transform.position).ToArray();
            Body.gravityScale = 0f;
            Place(new Vector2(FarX - 800f, FarY));
            Vector3[] start = fs.Select(f => f.transform.position).ToArray();
            foreach (var f in fs) f.Stopped = false;
            yield return Frames(60);
            float[] d60 = fs.Select((f, i) => f == null ? 0f : (f.transform.position - start[i]).magnitude).ToArray();
            yield return Frames(340);
            for (int i = 0; i < objs.Length; i++)
            {
                if (objs[i] == null) continue;
                string fam = objs[i] is Enemy ? objs[i].GetType().Name : (objs[i] is Chest ? "Chest" : "Coin");
                bool onPath = objs[i].GetComponentInParent<RedRunner.Utilities.PathFollower>() != null;
                Emit("{\"k\":\"drift\",\"fam\":" + Q(fam) + ",\"path\":" + B(onPath) + ",\"block\":" + Q(block) + ",\"file\":" + Q(path) + ",\"obj\":" + Q(objs[i].gameObject.name) +
                     ",\"hier\":" + Q(Hier(objs[i].transform, copy.transform)) + ",\"d\":" + N((objs[i].transform.position - objStart[i]).magnitude) + "}");
            }
            for (int i = 0; i < fs.Length; i++)
            {
                if (fs[i] == null) continue;
                Enemy owner = fs[i].GetComponentInParent<Enemy>();
                string fam = owner != null ? owner.GetType().Name : "PathFollower";
                Emit("{\"k\":\"mover\",\"fam\":" + Q(fam) + ",\"block\":" + Q(block) + ",\"file\":" + Q(path) + ",\"obj\":" + Q(fs[i].gameObject.name) +
                     ",\"hier\":" + Q(Hier(fs[i].transform, copy.transform)) + ",\"d60\":" + N(d60[i]) +
                     ",\"dend\":" + N((fs[i].transform.position - start[i]).magnitude) + ",\"path\":" + B(HasPath(fs[i])) +
                     ",\"stopped\":" + B(fs[i].Stopped) + "}");
            }
            Body.gravityScale = gravity;
        }

        /// <summary>
        /// Can the character stand on every tile of the ground groups of the block (children of one parent, most of them on the
        /// Ground layer)? Tiles that differ from their group (other layer, trigger, disabled, switched off) are probed too.
        /// Rest height is relative to the tile top.
        /// </summary>
        IEnumerator SurfaceProbe(string block, string path, GameObject copy)
        {
            int ground = LayerMask.NameToLayer("Ground");
            if (ground < 0) yield break;
            var groups = new Dictionary<Transform, List<Collider2D>>();
            foreach (Collider2D col in copy.GetComponentsInChildren<Collider2D>(true))
            {
                if (col.transform.parent == null) continue;
                List<Collider2D> l;
                if (!groups.TryGetValue(col.transform.parent, out l)) groups[col.transform.parent] = l = new List<Collider2D>();
                l.Add(col);
            }
            var tiles = new List<(Collider2D col, float top, bool dev)>();
            foreach (var kv in groups)
            {
                if (kv.Value.Count < 4 || kv.Value.Count(c => c.gameObject.layer == ground && !c.isTrigger) * 5 < kv.Value.Count * 4) continue;
                foreach (Collider2D col in kv.Value)
                {
                    bool wasActive = col.gameObject.activeSelf, wasEnabled = col.enabled;
                    bool dev = !wasActive || !wasEnabled || col.isTrigger || col.gameObject.layer != ground || !col.gameObject.activeInHierarchy;
                    if (dev) { col.gameObject.SetActive(true); col.enabled = true; }
                    Bounds bb = col.bounds;
                    float top = bb.max.y;
                    bool skip = false;
                    if (!dev)
                    {
                        RaycastHit2D hit = Physics2D.Raycast(new Vector2(bb.center.x, bb.max.y + 20f), Vector2.down, 40f, 1 << ground);
                        if (hit.collider != col) skip = true;   // covered by another tile
                        else top = hit.point.y;
                    }
                    if (dev) { col.enabled = wasEnabled; col.gameObject.SetActive(wasActive); }
                    if (!skip) tiles.Add((col, top, dev));
                }
            }
            foreach (var t in tiles.OrderBy(t => t.col.bounds.center.x))
            {
                if (t.col == null) continue;
                Vector3 cx = t.col.bounds.center;
                if (t.dev) { Bounds tb = TempBounds(t.col); cx = tb.center; }
                Place(new Vector2(cx.x, t.top + 2f));
                int waited = 0;
                while (waited < 60 && !(Grounded && Mathf.Abs(Body.velocity.y) < 0.05f && Body.position.y - t.top < 1.2f))
                {
                    yield return Frames(1);
                    waited++;
                }
                yield return Frames(1);
                Emit("{\"k\":\"surf\",\"block\":" + Q(block) + ",\"file\":" + Q(path) + ",\"obj\":" + Q(t.col.gameObject.name) +
                     ",\"hier\":" + Q(Hier(t.col.transform, copy.transform)) + ",\"w\":" + N(t.col.bounds.size.x) +
                     ",\"rest\":" + N(Body.position.y - t.top) + ",\"grounded\":" + B(Grounded) + ",\"waited\":" + waited +
                     ",\"dead\":" + B(Dead) + ",\"dev\":" + B(t.dev) + ",\"layer\":" + t.col.gameObject.layer + ",\"trig\":" + B(t.col.isTrigger) +
                     ",\"en\":" + B(t.col.enabled) + ",\"act\":" + B(t.col.gameObject.activeSelf) + "}");
                if (Dead) yield return Revive();
            }
        }

        static Bounds TempBounds(Collider2D col)
        {
            bool a = col.gameObject.activeSelf, e = col.enabled;
            col.gameObject.SetActive(true); col.enabled = true;
            Bounds b = col.bounds;
            col.enabled = e; col.gameObject.SetActive(a);
            return b;
        }

        // ---------------------------------------------------------------- group D: terrain over a long run

        IEnumerator TerrainGroup()
        {
            yield return LoadGame(3);
            if (!Loaded) yield break;
            s_Scenario = "terrain";
            Recording = false;
            for (int step = 0; step < 150; step++)
            {
                float x = 7.24f + step * 10f;
                Place(new Vector2(x, 60f));
                yield return Frames(1);
                if (step % 5 == 0 || step > 140) EmitTerrain(step, x);
            }
            Meas("terrain_errors_before_restart", "0");
            RestartGame();
            yield return Frames(5);
            EmitTerrain(-1, Body.position.x);
            for (int step = 0; step < 100; step++)
            {
                Place(new Vector2(7.24f + step * 10f, 60f));
                yield return Frames(1);
            }
            RestartGame();
            yield return Frames(5);
            RestartGame();
            yield return Frames(5);
            EmitTerrain(-2, Body.position.x);
            Meas("alive_after_restarts", B(!Dead));
        }

        void EmitTerrain(int step, float x)
        {
            List<Block> blocks = Object.FindObjectsOfType<Block>().Where(b => !(b is BackgroundBlock) && b.transform.position.x > FarX / 2f)
                .OrderBy(b => b.transform.position.x).ToList();
            float end = blocks.Count == 0 ? 0f : blocks.Max(b => b.transform.position.x + b.Width);
            float first = blocks.Count == 0 ? 0f : blocks[0].transform.position.x;
            Emit("{\"k\":\"tr\",\"step\":" + step + ",\"x\":" + N(x) + ",\"ahead\":" + N(end - x) + ",\"blocks\":" + blocks.Count +
                 ",\"first_x\":" + N(first) + ",\"first\":" + Q(blocks.Count == 0 ? "" : blocks[0].name.Replace("(Clone)", "").Trim()) +
                 ",\"tr\":" + Object.FindObjectsOfType<Transform>().Length + "}");
        }
    }
}
