// Base class for RedRunner PlayMode tests: loads the Play scene in a fixed, repeatable state and
// drives the game only through its public API, the CrossPlatformInput virtual axes and buttons,
// and objects placed in the scene. The setup follows TESTABILITY.md:
//   - Time.captureDeltaTime = 0.02 (the fixed timestep), so one frame = one physics step;
//   - UnityEngine.Random seeded right before the scene load;
//   - GameManager.RealtimeWaits off, saves redirected to a temporary folder;
//   - interpolation off on the character's bodies (scene instance only), positions read from
//     Rigidbody2D.position.
// Everything changed here is restored in the tear-down, so tests do not depend on their order.
using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using NUnit.Framework;
using RedRunner.Characters;
using RedRunner.UI;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.TestTools;
using UnityStandardAssets.CrossPlatformInput;
using Object = UnityEngine.Object;

namespace RedRunner.TestKit
{
    public abstract class RedRunnerFixture
    {
        public const string PlayScene = "Assets/Scenes/Play.unity";
        public const float FrameTime = 0.02f;   // ProjectSettings/TimeManager Fixed Timestep
        const int LoadBudget = 100;              // frames for the Play scene to reach its start screen

        static int s_EmptySceneCounter;

        /// <summary>The main character of the loaded Play scene.</summary>
        protected RedCharacter Character { get; private set; }

        /// <summary>The character's root body.</summary>
        protected Rigidbody2D Body { get; private set; }

        /// <summary>Frames since the run started (StartGame), or since the load when not started.</summary>
        protected int Frame { get; private set; }

        /// <summary>Latest score sent by GameManager.OnScoreChanged since the load.</summary>
        protected float Score { get; private set; }

        /// <summary>Frames the last Until took before its condition held.</summary>
        protected int LastWait { get; private set; }

        string m_SaveDir;
        readonly HashSet<string> m_Buttons = new HashSet<string>();
        readonly HashSet<string> m_Axes = new HashSet<string>();
        readonly List<GameObject> m_Spawned = new List<GameObject>();

        [UnitySetUp]
        public IEnumerator FixtureSetUp()
        {
            m_SaveDir = Path.Combine(Path.GetTempPath(), "redrunner-test-saves-" + Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(m_SaveDir);
            GameManager.SaveDirectory = m_SaveDir;
            GameManager.RealtimeWaits = false;
            CrossPlatformInputManager.SwitchActiveInputMethod(CrossPlatformInputManager.ActiveInputMethod.Touch);
            Time.timeScale = 1f;
            Time.captureDeltaTime = FrameTime;
            yield return null;
        }

        [UnityTearDown]
        public IEnumerator FixtureTearDown()
        {
            foreach (string axis in m_Axes)
            {
                CrossPlatformInputManager.SetAxisZero(axis);
            }
            foreach (string button in m_Buttons)
            {
                CrossPlatformInputManager.SetButtonUp(button);
            }
            m_Axes.Clear();
            m_Buttons.Clear();
            CrossPlatformInputManager.SwitchActiveInputMethod(CrossPlatformInputManager.ActiveInputMethod.Hardware);
            GameManager.OnScoreChanged -= OnScoreChanged;
            yield return UnloadAll();
            m_Spawned.Clear();
            Time.captureDeltaTime = 0f;
            Time.timeScale = 1f;
            GameManager.RealtimeWaits = true;
            GameManager.SaveDirectory = null;
            if (Directory.Exists(m_SaveDir))
            {
                Directory.Delete(m_SaveDir, true);
            }
        }

        // --- loading -------------------------------------------------------------------------

        /// <summary>
        /// Loads the Play scene with `seed` and waits for its start screen. With `start` the run
        /// begins at once, as the Play button would start it.
        /// </summary>
        protected IEnumerator LoadGame(int seed, bool start = true)
        {
            // The frame that loads the scene runs physics with the timeScale left by the previous
            // load (0 after a game over), so reset it first.
            Time.timeScale = 1f;
            GameManager.OnScoreChanged -= OnScoreChanged;
            UnityEngine.Random.InitState(seed);
            SceneManager.LoadScene(PlayScene, LoadSceneMode.Single);
            int frames = 0;
            while (true)
            {
                yield return null;
                frames++;
                if (frames > LoadBudget)
                {
                    Assert.Fail($"The Play scene did not reach its start screen within {LoadBudget} frames.");
                }
                if (GameManager.Singleton == null || UIManager.Singleton == null)
                {
                    continue;
                }
                UIScreen startScreen = UIManager.Singleton.GetUIScreen(UIScreenInfo.START_SCREEN);
                if (startScreen != null && startScreen.IsOpen)
                {
                    break;
                }
            }
            Character = Object.FindObjectOfType<RedCharacter>();
            Assert.That(Character, Is.Not.Null, "The Play scene has no RedCharacter.");
            Body = Character.Rigidbody2D;
            Assert.That(Body, Is.Not.Null, "The character has no Rigidbody2D reference.");
            foreach (Rigidbody2D body in Character.GetComponentsInChildren<Rigidbody2D>(true))
            {
                body.interpolation = RigidbodyInterpolation2D.None;
            }
            Score = 0f;
            GameManager.OnScoreChanged += OnScoreChanged;
            Frame = 0;
            if (start)
            {
                StartRun();
            }
        }

        /// <summary>What the start screen's Play button does.</summary>
        protected void StartRun()
        {
            UIScreen inGame = UIManager.Singleton.GetUIScreen(UIScreenInfo.IN_GAME_SCREEN);
            if (inGame != null)
            {
                UIManager.Singleton.OpenScreen(inGame);
            }
            GameManager.Singleton.StartGame();
            Frame = 0;
        }

        void OnScoreChanged(float score, float highScore, float lastScore)
        {
            Score = score;
        }

        static IEnumerator UnloadAll()
        {
            Scene empty = SceneManager.CreateScene("RedRunnerTestEmpty" + (++s_EmptySceneCounter));
            SceneManager.SetActiveScene(empty);
            var toUnload = new List<Scene>();
            for (int i = 0; i < SceneManager.sceneCount; i++)
            {
                Scene scene = SceneManager.GetSceneAt(i);
                if (scene != empty)
                {
                    toUnload.Add(scene);
                }
            }
            foreach (Scene scene in toUnload)
            {
                yield return SceneManager.UnloadSceneAsync(scene);
            }
        }

        // --- time and input ------------------------------------------------------------------

        /// <summary>Lets `n` frames pass (n × 0.02 s of game time).</summary>
        protected IEnumerator Frames(int n)
        {
            for (int i = 0; i < n; i++)
            {
                yield return null;
                Frame++;
            }
        }

        protected void Hold(string axis, float value)
        {
            m_Axes.Add(axis);
            CrossPlatformInputManager.SetAxis(axis, value);
        }

        protected void Release(string axis)
        {
            CrossPlatformInputManager.SetAxisZero(axis);
        }

        /// <summary>
        /// Presses and releases a button. CrossPlatformInput reports GetButtonDown on the frame
        /// after the press, so the button stays down across one frame boundary.
        /// </summary>
        protected IEnumerator Tap(string button)
        {
            m_Buttons.Add(button);
            CrossPlatformInputManager.SetButtonDown(button);
            yield return null;
            Frame++;
            CrossPlatformInputManager.SetButtonUp(button);
        }

        // --- waiting and checking --------------------------------------------------------------

        /// <summary>
        /// Waits up to `maxFrames` frames for `condition`. If it never holds, fails with a
        /// KEYPOINT_FAILED line carrying the last observed state.
        /// </summary>
        protected IEnumerator Until(
            string keypoint, string violated, int maxFrames, Func<bool> condition, object expected,
            Func<object> actual = null, IEnumerable<string> rules = null)
        {
            for (int waited = 0; waited <= maxFrames; waited++)
            {
                if (condition())
                {
                    LastWait = waited;
                    yield break;
                }
                if (waited == maxFrames)
                {
                    break;
                }
                yield return null;
                Frame++;
            }
            Keypoint.Check(false, keypoint, violated, expected, actual == null ? "not within " + maxFrames + " frames" : actual(),
                Frame, State(), rules);
        }

        /// <summary>Checks `invariant` on each of the next `frames` frames.</summary>
        protected IEnumerator Always(
            string keypoint, string violated, int frames, Func<bool> invariant, object expected,
            Func<object> actual, IEnumerable<string> rules = null)
        {
            for (int i = 0; i < frames; i++)
            {
                yield return null;
                Frame++;
                if (!invariant())
                {
                    Keypoint.Check(false, keypoint, violated, expected, actual(), Frame, State(), rules);
                }
            }
        }

        protected static void Check(bool ok, string keypoint, string violated, object expected, object actual,
            int frame, IDictionary<string, object> state, IEnumerable<string> rules = null)
        {
            Keypoint.Check(ok, keypoint, violated, expected, actual, frame, state, rules);
        }

        /// <summary>Observable state of the run, for KEYPOINT_FAILED lines.</summary>
        protected Dictionary<string, object> State()
        {
            var state = new Dictionary<string, object>();
            if (Character != null)
            {
                Vector2 p = Body != null ? Body.position : (Vector2)Character.transform.position;
                Vector2 v = Body != null ? Body.velocity : Vector2.zero;
                state["x"] = R(p.x);
                state["y"] = R(p.y);
                state["vx"] = R(v.x);
                state["vy"] = R(v.y);
                state["grounded"] = Character.GroundCheck != null && Character.GroundCheck.IsGrounded;
                state["dead"] = Character.IsDead != null && Character.IsDead.Value;
            }
            if (GameManager.Singleton != null)
            {
                state["coins"] = GameManager.Singleton.m_Coin.Value;
                state["running"] = GameManager.Singleton.gameRunning;
            }
            state["score"] = R(Score);
            state["frame"] = Frame;
            return state;
        }

        protected static string R(float value)
        {
            return value.ToString("0.###", CultureInfo.InvariantCulture);
        }

        // --- scene objects -----------------------------------------------------------------------

        protected int Coins => GameManager.Singleton.m_Coin.Value;

        protected bool Dead => Character.IsDead.Value;

        protected bool Grounded => Character.GroundCheck.IsGrounded;

        /// <summary>Moves the character (both the body and the transform) to `position`, at rest.</summary>
        protected void Place(Vector2 position)
        {
            Body.position = position;
            Character.transform.position = new Vector3(position.x, position.y, Character.transform.position.z);
            Body.velocity = Vector2.zero;
        }

        /// <summary>Instantiates the prefab asset at `path` (e.g. "Assets/Prefabs/Collectables/Coin.prefab").</summary>
        protected GameObject Spawn(string path, Vector2 position)
        {
            GameObject prefab = LoadPrefab(path);
            GameObject instance = Object.Instantiate(prefab, new Vector3(position.x, position.y, prefab.transform.position.z),
                prefab.transform.rotation);
            m_Spawned.Add(instance);
            return instance;
        }

        protected static GameObject LoadPrefab(string path)
        {
#if UNITY_EDITOR
            GameObject prefab = UnityEditor.AssetDatabase.LoadAssetAtPath<GameObject>(path);
            Assert.That(prefab, Is.Not.Null, "Prefab not found: " + path);
            return prefab;
#else
            Assert.Fail("Prefab assets can only be loaded in the Editor: " + path);
            return null;
#endif
        }

        protected static T LoadAsset<T>(string path) where T : Object
        {
#if UNITY_EDITOR
            T asset = UnityEditor.AssetDatabase.LoadAssetAtPath<T>(path);
            Assert.That(asset, Is.Not.Null, "Asset not found: " + path);
            return asset;
#else
            Assert.Fail("Assets can only be loaded in the Editor: " + path);
            return null;
#endif
        }

        /// <summary>Top of the ground under x (highest collider on the Ground layer), or NaN if none.</summary>
        protected static float GroundTop(float x, float fromY = 50f)
        {
            RaycastHit2D hit = Physics2D.Raycast(new Vector2(x, fromY), Vector2.down, 200f, LayerMask.GetMask("Ground"));
            return hit.collider == null ? float.NaN : hit.point.y;
        }

        protected static IEnumerable<T> All<T>() where T : Object
        {
            return Object.FindObjectsOfType<T>().OrderBy(o => o.GetInstanceID());
        }
    }
}
