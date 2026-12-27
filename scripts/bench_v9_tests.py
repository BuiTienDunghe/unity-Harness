"""Visible and Adversarial Hidden NUnit test templates for bench-v9-30.

Design principles (grounded in UnityBench-Mini3D, SWE-Game, SWE-ABS, FeatureBench):
- Keep every original Visible/Hidden test file intact so regressions are always caught.
- Add clean, deterministic tests covering previously untested subsystems of RedRunner
  (CameraController, UICoinText, UIScoreText, UIHighScoreText, UIScreen, InGameScreen,
  PauseScreen, UISoundButton, AudioManager, Eye, BackgroundLayer) and Coin Arena
  (AssetConfigLoader full mapping, PlayerAttack single-target + cooldown, Enemy chase AI,
  Player movement & normalization, Vec2 distance, GameManager PlayMode SyncViews).
- Hidden tests use distinct inputs/seeds/assertions from Visible tests (SWE-ABS anti-fake-fix).
- Feature-development tasks use reflection for new public APIs so the unmodified base project
  compiles cleanly and fails by explicit test assertion rather than compile error.
"""

from __future__ import annotations

# ---------------------------------------------------------------------------
# RedRunner: Extended Subsystem Tests (Visible + Adversarial Hidden)
# ---------------------------------------------------------------------------

RR_VISIBLE_CS = r"""// Extended visible behaviour tests for bench-v9-30 (RedRunner).
// Covers Camera, HUD UI, Screen/Pause flow, Audio clip routing, Enemy Eye tracking, and Background layers.
using System.Collections;
using System.Reflection;
using NUnit.Framework;
using RedRunner.Enemies;
using RedRunner.TerrainGeneration;
using RedRunner.TestKit;
using RedRunner.UI;
using RedRunner.Utilities;
using UnityEngine;
using UnityEngine.TestTools;
using UnityEngine.UI;

namespace RedRunner.Tests.Visible
{
    [Timeout(600000)]
    public class BenchV9VisibleTests : RedRunnerKeypoints
    {
        static T Field<T>(object target, string name) where T : class
        {
            var flags = BindingFlags.Instance | BindingFlags.NonPublic | BindingFlags.Public;
            for (var type = target.GetType(); type != null; type = type.BaseType)
            {
                var f = type.GetField(name, flags);
                if (f != null) return f.GetValue(target) as T;
            }
            return null;
        }

        [UnityTest]
        public IEnumerator Camera_FollowsRunnerHorizontally()
        {
            yield return LoadGame(1);
            yield return Settle();
            float startCamX = CameraController.Singleton.transform.position.x;
            Hold("Horizontal", 1f);
            yield return Frames(100);
            float endCamX = CameraController.Singleton.transform.position.x;
            Check(endCamX > startCamX + 2.5f && Mathf.Abs(endCamX - Body.position.x) < 3f, "camera_follows_runner",
                "camera does not advance horizontally as the runner moves right",
                "camX > " + R(startCamX + 2.5f), "camX=" + R(endCamX) + " charX=" + R(Body.position.x),
                Frame, State());
        }

        [UnityTest]
        public IEnumerator HudCoinText_UpdatesOnCollect()
        {
            yield return LoadGame(1);
            var coinText = Object.FindObjectOfType<UICoinText>(true);
            Assert.That(coinText, Is.Not.Null, "UICoinText missing from Play scene");
            GameManager.Singleton.m_Coin.Value = 4;
            yield return null;
            Check(coinText.text == "x 4", "hud_coin_text_updates",
                "HUD coin counter text does not reflect collected coins",
                "x 4", coinText.text, Frame, State());
        }

        [UnityTest]
        public IEnumerator HudHighScoreText_DisplaysHighScore()
        {
            yield return LoadGame(1);
            yield return Settle();
            var highText = Object.FindObjectOfType<UIHighScoreText>(true);
            Assert.That(highText, Is.Not.Null, "UIHighScoreText missing from Play scene");
            Hold("Horizontal", 1f);
            yield return Frames(60);
            float firstRunScore = Score;
            Character.Die();
            yield return Frames(5);
            string afterFirst = highText.text;
            // Stop gameplay so Update() cannot restore m_Score, reset both, then die at score=0.
            GameManager.Singleton.StopGame();
            GameManager.Singleton.Reset();
            Character.Reset();
            yield return Frames(2);
            Character.Die();
            yield return Frames(5);
            string afterSecond = highText.text;
            Check(firstRunScore > 10f && afterFirst == firstRunScore.ToLength() && afterSecond == afterFirst,
                "hud_highscore_displays",
                "high score text does not preserve the recorded peak score after a shorter run",
                firstRunScore.ToLength(), $"afterFirst={afterFirst} afterSecond={afterSecond}", Frame, State());
        }

        [UnityTest]
        public IEnumerator HudScoreText_DisplaysDistance()
        {
            yield return LoadGame(1);
            yield return Settle();
            var scoreText = Object.FindObjectOfType<UIScoreText>(true);
            Assert.That(scoreText, Is.Not.Null, "UIScoreText missing from Play scene");
            Hold("Horizontal", 1f);
            yield return Frames(40);
            string expected = Score.ToLength();
            Check(scoreText.text == expected && Score > Spec.StartX, "hud_score_displays",
                "HUD score text does not match current run distance",
                expected, scoreText.text, Frame, State());
        }

        [UnityTest]
        public IEnumerator Screen_OpenStateSetsCanvasGroup()
        {
            yield return LoadGame(1);
            var inGame = UIManager.Singleton.GetUIScreen(UIScreenInfo.IN_GAME_SCREEN);
            var cg = Field<CanvasGroup>(inGame, "m_CanvasGroup");
            Assert.That(cg, Is.Not.Null, "CanvasGroup missing on InGameScreen");
            Check(inGame.IsOpen && cg.interactable && cg.blocksRaycasts, "screen_open_canvasgroup",
                "open UI screen does not enable CanvasGroup interactable and blocksRaycasts",
                "IsOpen=True interactable=True blocksRaycasts=True",
                $"IsOpen={inGame.IsOpen} interactable={cg.interactable} blocksRaycasts={cg.blocksRaycasts}",
                Frame, State());
        }

        [UnityTest]
        public IEnumerator PauseAndResume_ToggleGameRunning()
        {
            yield return LoadGame(1);
            yield return Settle();
            var inGame = UIManager.Singleton.GetUIScreen(UIScreenInfo.IN_GAME_SCREEN) as InGameScreen;
            var pause = UIManager.Singleton.GetUIScreen(UIScreenInfo.PAUSE_SCREEN) as PauseScreen;
            Assert.That(inGame, Is.Not.Null);
            Assert.That(pause, Is.Not.Null);
            var pauseBtn = Field<Button>(inGame, "PauseButton");
            var resumeBtn = Field<Button>(pause, "ResumeButton");
            Assert.That(pauseBtn, Is.Not.Null);
            Assert.That(resumeBtn, Is.Not.Null);

            pauseBtn.onClick.Invoke();
            yield return null;
            Check(pause.IsOpen && !GameManager.Singleton.gameRunning && Time.timeScale == 0f,
                "pause_stops_game",
                "pressing Pause does not open PauseScreen and pause gameplay",
                "pause.IsOpen=True gameRunning=False timeScale=0",
                $"pause.IsOpen={pause.IsOpen} gameRunning={GameManager.Singleton.gameRunning} timeScale={Time.timeScale}",
                Frame, State());

            resumeBtn.onClick.Invoke();
            yield return null;
            Check(inGame.IsOpen && GameManager.Singleton.gameRunning && Time.timeScale == 1f,
                "resume_restarts_game",
                "pressing Resume does not return to InGameScreen and resume gameplay",
                "inGame.IsOpen=True gameRunning=True timeScale=1",
                $"inGame.IsOpen={inGame.IsOpen} gameRunning={GameManager.Singleton.gameRunning} timeScale={Time.timeScale}",
                Frame, State());
        }

        [UnityTest]
        public IEnumerator SoundButton_TogglesAudioAndSprite()
        {
            yield return LoadGame(1);
            var soundBtn = Object.FindObjectOfType<UISoundButton>(true);
            Assert.That(soundBtn, Is.Not.Null, "UISoundButton missing");
            var defaultSprite = Field<Sprite>(soundBtn, "m_DefaultSprite");
            var disabledSprite = Field<Sprite>(soundBtn, "m_DisabledSoundSprite");
            Assert.That(defaultSprite, Is.Not.Null);
            Assert.That(disabledSprite, Is.Not.Null);
            GameManager.Singleton.ToggleAudioEnabled();
            yield return null;
            Check(!GameManager.Singleton.audioEnabled && AudioListener.volume == 0f && soundBtn.image.sprite == disabledSprite,
                "sound_toggle_mutes",
                "toggling audio off does not mute AudioListener and switch the sound button icon",
                "audioEnabled=False volume=0 sprite=disabled",
                $"audioEnabled={GameManager.Singleton.audioEnabled} volume={AudioListener.volume} spriteMatchesDisabled={soundBtn.image.sprite == disabledSprite}",
                Frame, State());
        }

        [UnityTest]
        public IEnumerator AudioManager_AssignsClipsOnPlayback()
        {
            yield return LoadGame(1);
            var am = AudioManager.Singleton;
            Assert.That(am, Is.Not.Null, "AudioManager.Singleton is null");
            var coinSrc = Field<AudioSource>(am, "m_CoinAudioSource");
            var coinClip = Field<AudioClip>(am, "m_CoinSound");
            var dieSrc = Field<AudioSource>(am, "m_DieAudioSource");
            var waterClip = Field<AudioClip>(am, "m_WaterSplashSound");
            Assert.That(coinSrc, Is.Not.Null);
            Assert.That(coinClip, Is.Not.Null);
            Assert.That(dieSrc, Is.Not.Null);
            Assert.That(waterClip, Is.Not.Null);
            coinSrc.clip = null;
            dieSrc.clip = null;
            am.PlayCoinSound(Vector3.zero);
            am.PlayWaterSplashSound(Vector3.zero);
            Check(coinSrc.clip == coinClip && dieSrc.clip == waterClip, "audio_effect_clips",
                "AudioManager playback methods do not assign sound clips onto their AudioSources",
                $"coin={coinClip.name} water={waterClip.name}",
                $"coin={(coinSrc.clip != null ? coinSrc.clip.name : "null")} water={(dieSrc.clip != null ? dieSrc.clip.name : "null")}",
                Frame, State());
        }

        [UnityTest]
        public IEnumerator EnemyEye_TracksNearbyRunner()
        {
            yield return LoadGame(1);
            yield return Settle();
            GameObject mace = Spawn("Assets/Prefabs/Enemies/Mace.prefab", new Vector2(Body.position.x + 2.5f, Body.position.y + 1.0f));
            foreach (var pf in mace.GetComponentsInChildren<PathFollower>(true)) pf.enabled = false;
            foreach (var rb in mace.GetComponentsInChildren<Rigidbody2D>(true)) rb.simulated = false;
            foreach (var col in mace.GetComponentsInChildren<Collider2D>(true)) col.enabled = false;
            var eye = mace.GetComponentInChildren<Eye>(true);
            Assert.That(eye, Is.Not.Null, "Eye component missing on Mace prefab");
            yield return Frames(20);
            float dx = eye.Pupil.position.x - eye.transform.position.x;
            Check(!Dead && dx < -0.02f, "eye_tracks_runner",
                "enemy eye pupil does not look toward the nearby runner on the left",
                "alive and pupil.x < eye.x - 0.02", "dx=" + R(dx), Frame, State());
        }

        [UnityTest]
        public IEnumerator BackgroundLayers_PopulateAndReset()
        {
            yield return LoadGame(1);
            yield return Settle();
            var bgBlocks = Object.FindObjectsOfType<BackgroundBlock>();
            var layer = new BackgroundLayer { name = "test", CurrentX = 42f, PreviousX = 21f };
            layer.Reset();
            Check(bgBlocks.Length > 0 && layer.CurrentX == 0f && layer.PreviousX == 0f,
                "background_layers_ok",
                "background layers did not populate or BackgroundLayer.Reset did not zero offsets",
                "blocks>0 CurrentX=0 PreviousX=0",
                $"blocks={bgBlocks.Length} CurrentX={layer.CurrentX} PreviousX={layer.PreviousX}",
                Frame, State());
        }
    }
}
"""

RR_HIDDEN_CS = r"""// Adversarial hidden behaviour tests for bench-v9-30 (RedRunner).
// Uses different inputs, multi-step checks, and negative cases from Visible tests (SWE-ABS style).
using System.Collections;
using System.Reflection;
using NUnit.Framework;
using RedRunner.Enemies;
using RedRunner.TerrainGeneration;
using RedRunner.TestKit;
using RedRunner.UI;
using RedRunner.Utilities;
using UnityEngine;
using UnityEngine.TestTools;
using UnityEngine.UI;

namespace RedRunner.Tests.Hidden
{
    [Timeout(300000)]
    public class BenchV9HiddenTests : RedRunnerKeypoints
    {
        static T Field<T>(object target, string name) where T : class
        {
            var flags = BindingFlags.Instance | BindingFlags.NonPublic | BindingFlags.Public;
            for (var type = target.GetType(); type != null; type = type.BaseType)
            {
                var f = type.GetField(name, flags);
                if (f != null) return f.GetValue(target) as T;
            }
            return null;
        }

        [UnityTest]
        public IEnumerator Camera_FollowsAndBroadcastsDelta()
        {
            yield return LoadGame(2);
            yield return Settle();
            var cam = CameraController.Singleton;
            Assert.That(cam, Is.Not.Null);
            float totalDeltaX = 0f;
            CameraController.ParallaxCameraDelegate cb = d => totalDeltaX += Mathf.Abs(d.x);
            cam.onCameraTranslate += cb;
            try
            {
                float x0 = cam.transform.position.x;
                Hold("Horizontal", 1f);
                yield return Frames(100);
                float x1 = cam.transform.position.x;
                Check(x1 > x0 + 4f && Mathf.Abs(x1 - Body.position.x) < 4f && totalDeltaX > 3f,
                    "hidden_camera_follow_delta",
                    "camera failed to follow runner or failed to emit onCameraTranslate deltas",
                    "x1 > x0+4, near runner, totalDeltaX > 3",
                    $"x0={R(x0)} x1={R(x1)} charX={R(Body.position.x)} totalDeltaX={R(totalDeltaX)}",
                    Frame, State());
            }
            finally
            {
                cam.onCameraTranslate -= cb;
            }
        }

        [UnityTest]
        public IEnumerator HudCoinText_FormatsMultipleCoinUpdates()
        {
            yield return LoadGame(2);
            var coinText = Object.FindObjectOfType<UICoinText>(true);
            Assert.That(coinText, Is.Not.Null);
            GameManager.Singleton.m_Coin.Value = 1;
            yield return null;
            string t1 = coinText.text;
            GameManager.Singleton.m_Coin.Value = 9;
            yield return null;
            string t9 = coinText.text;
            Check(t1 == "x 1" && t9 == "x 9", "hidden_hud_coin_multi",
                "HUD coin text did not track sequential coin updates",
                "x 1 then x 9", $"{t1} then {t9}", Frame, State());
        }

        [UnityTest]
        public IEnumerator HudHighScoreText_PreservesPeakAcrossRuns()
        {
            yield return LoadGame(2);
            yield return Settle();
            var highText = Object.FindObjectOfType<UIHighScoreText>(true);
            Assert.That(highText, Is.Not.Null);
            Hold("Horizontal", 1f);
            yield return Frames(70);
            float peakScore = Score;
            Character.Die();
            yield return Frames(5);
            string afterFirst = highText.text;
            // Stop gameplay so Update() cannot restore m_Score, reset both, then die at score=0.
            GameManager.Singleton.StopGame();
            GameManager.Singleton.Reset();
            Character.Reset();
            yield return Frames(2);
            Character.Die();
            yield return Frames(5);
            string afterSecond = highText.text;
            Check(peakScore > 10f && afterFirst == peakScore.ToLength() && afterSecond == afterFirst,
                "hidden_hud_highscore_peak",
                "UIHighScoreText did not keep the highest recorded score across runs",
                $"stable peak {peakScore.ToLength()}",
                $"afterFirst={afterFirst} afterSecond={afterSecond}", Frame, State());
        }

        [UnityTest]
        public IEnumerator HudScoreText_ResetsCollectedFlagOnReset()
        {
            yield return LoadGame(2);
            yield return Settle();
            var scoreText = Object.FindObjectOfType<UIScoreText>(true);
            Assert.That(scoreText, Is.Not.Null);
            Hold("Horizontal", 1f);
            yield return Frames(50);
            string mid = scoreText.text;
            Check(mid == Score.ToLength() && Score > Spec.StartX + 1f, "hidden_hud_score_live",
                "UIScoreText did not match run distance", Score.ToLength(), mid, Frame, State());
            GameManager.Singleton.Reset();
            yield return null;
            var collectedField = typeof(UIScoreText).GetField("m_Collected", BindingFlags.Instance | BindingFlags.NonPublic);
            bool collected = collectedField != null && (bool)collectedField.GetValue(scoreText);
            Check(!collected, "hidden_hud_score_reset",
                "UIScoreText did not clear m_Collected on GameManager.Reset",
                "m_Collected=False", $"m_Collected={collected}", Frame, State());
        }

        [UnityTest]
        public IEnumerator Screen_ClosedAndOpenedCanvasGroupMatch()
        {
            yield return LoadGame(2);
            var inGame = UIManager.Singleton.GetUIScreen(UIScreenInfo.IN_GAME_SCREEN);
            var pause = UIManager.Singleton.GetUIScreen(UIScreenInfo.PAUSE_SCREEN);
            var inCg = Field<CanvasGroup>(inGame, "m_CanvasGroup");
            var pauseCg = Field<CanvasGroup>(pause, "m_CanvasGroup");
            Check(inGame.IsOpen && inCg.interactable && inCg.blocksRaycasts
                  && !pause.IsOpen && !pauseCg.interactable && !pauseCg.blocksRaycasts,
                "hidden_screen_canvasgroup_both",
                "UIScreen CanvasGroup interactable/blocksRaycasts mismatch between open and closed screens",
                "inGame(T,T,T) pause(F,F,F)",
                $"inGame({inGame.IsOpen},{inCg.interactable},{inCg.blocksRaycasts}) pause({pause.IsOpen},{pauseCg.interactable},{pauseCg.blocksRaycasts})",
                Frame, State());
        }

        [UnityTest]
        public IEnumerator PauseAndResume_PreserveScoreAndStopMotion()
        {
            yield return LoadGame(2);
            yield return Settle();
            Hold("Horizontal", 1f);
            yield return Frames(30);
            float scoreBeforePause = Score;
            var inGame = UIManager.Singleton.GetUIScreen(UIScreenInfo.IN_GAME_SCREEN) as InGameScreen;
            var pause = UIManager.Singleton.GetUIScreen(UIScreenInfo.PAUSE_SCREEN) as PauseScreen;
            var pauseBtn = Field<Button>(inGame, "PauseButton");
            var resumeBtn = Field<Button>(pause, "ResumeButton");
            var pauseCg = Field<CanvasGroup>(pause, "m_CanvasGroup");

            pauseBtn.onClick.Invoke();
            yield return null;
            Check(pause.IsOpen && pauseCg.blocksRaycasts && !GameManager.Singleton.gameRunning && Time.timeScale == 0f,
                "hidden_pause_state",
                "Pause flow failed to open clickable PauseScreen and stop game",
                "pauseOpen=True blocksRaycasts=True running=False timeScale=0",
                $"pauseOpen={pause.IsOpen} blocksRaycasts={pauseCg.blocksRaycasts} running={GameManager.Singleton.gameRunning} timeScale={Time.timeScale}",
                Frame, State());

            resumeBtn.onClick.Invoke();
            yield return null;
            Check(inGame.IsOpen && GameManager.Singleton.gameRunning && Time.timeScale == 1f && Score >= scoreBeforePause,
                "hidden_resume_state",
                "Resume flow failed to restore running game with preserved score",
                $"inGameOpen=True running=True timeScale=1 score>={R(scoreBeforePause)}",
                $"inGameOpen={inGame.IsOpen} running={GameManager.Singleton.gameRunning} timeScale={Time.timeScale} score={R(Score)}",
                Frame, State());
        }

        [UnityTest]
        public IEnumerator SoundToggle_UpdatesVolumeAndSpriteState()
        {
            yield return LoadGame(2);
            var soundBtn = Object.FindObjectOfType<UISoundButton>(true);
            Assert.That(soundBtn, Is.Not.Null);
            var defaultSprite = Field<Sprite>(soundBtn, "m_DefaultSprite");
            var disabledSprite = Field<Sprite>(soundBtn, "m_DisabledSoundSprite");
            Assert.That(defaultSprite, Is.Not.Null);
            Assert.That(disabledSprite, Is.Not.Null);
            GameManager.Singleton.ToggleAudioEnabled();
            yield return null;
            bool mutedOk = !GameManager.Singleton.audioEnabled && AudioListener.volume == 0f && soundBtn.image.sprite == disabledSprite;
            GameManager.Singleton.ToggleAudioEnabled();
            yield return null;
            bool unmutedOk = GameManager.Singleton.audioEnabled && AudioListener.volume == 1f && soundBtn.image.sprite == defaultSprite;
            Check(mutedOk && unmutedOk, "hidden_sound_toggle_roundtrip",
                "toggling audio off and back on did not restore volume and button sprite",
                "mutedOk=True unmutedOk=True", $"mutedOk={mutedOk} unmutedOk={unmutedOk}", Frame, State());
        }

        [UnityTest]
        public IEnumerator AudioManager_AssignsDistinctEffectClips()
        {
            yield return LoadGame(2);
            var am = AudioManager.Singleton;
            var coinSrc = Field<AudioSource>(am, "m_CoinAudioSource");
            var dieSrc = Field<AudioSource>(am, "m_DieAudioSource");
            var uiSrc = Field<AudioSource>(am, "m_UIAudioSource");
            var coinClip = Field<AudioClip>(am, "m_CoinSound");
            var waterClip = Field<AudioClip>(am, "m_WaterSplashSound");
            var clickClip = Field<AudioClip>(am, "m_ButtonClickSound");

            coinSrc.clip = null;
            dieSrc.clip = null;
            uiSrc.clip = null;
            am.PlayCoinSound(Vector3.zero);
            am.PlayWaterSplashSound(Vector3.zero);
            am.PlayClickSound();
            Check(coinSrc.clip == coinClip && dieSrc.clip == waterClip && uiSrc.clip == clickClip,
                "hidden_audio_effect_clips",
                "AudioManager did not route coin/water/click clips to their AudioSources",
                "all 3 clips assigned",
                $"coin={coinSrc.clip == coinClip} water={dieSrc.clip == waterClip} click={uiSrc.clip == clickClip}",
                Frame, State());
        }

        [UnityTest]
        public IEnumerator EnemyEye_MovesPupilTowardRunnerDirection()
        {
            yield return LoadGame(2);
            yield return Settle();
            GameObject mace = Spawn("Assets/Prefabs/Enemies/Mace.prefab", new Vector2(Body.position.x + 2.5f, Body.position.y + 1.0f));
            foreach (var pf in mace.GetComponentsInChildren<PathFollower>(true)) pf.enabled = false;
            foreach (var rb in mace.GetComponentsInChildren<Rigidbody2D>(true)) rb.simulated = false;
            foreach (var col in mace.GetComponentsInChildren<Collider2D>(true)) col.enabled = false;
            var eye = mace.GetComponentInChildren<Eye>(true);
            Assert.That(eye, Is.Not.Null);
            yield return Frames(25);
            float dxLeft = eye.Pupil.position.x - eye.transform.position.x;
            // Now place the Mace to the LEFT of the runner so the pupil must look right.
            mace.transform.position = new Vector3(Body.position.x - 2.5f, Body.position.y + 1.0f, 0f);
            yield return Frames(35);
            float dxRight = eye.Pupil.position.x - eye.transform.position.x;
            Check(!Dead && dxLeft < -0.02f && dxRight > 0.02f, "hidden_eye_bidirectional",
                "enemy eye did not track runner on both sides",
                "alive, dxLeft < -0.02 and dxRight > 0.02",
                $"dxLeft={R(dxLeft)} dxRight={R(dxRight)}", Frame, State());
        }

        [UnityTest]
        public IEnumerator TerrainSettings_AndBackgroundAdvance()
        {
            yield return LoadGame(2);
            yield return Settle();
            var tg = TerrainGenerator.Singleton;
            Assert.That(tg, Is.Not.Null);
            var settings = tg.Settings;
            Assert.That(settings, Is.Not.Null);
            var bgBefore = Object.FindObjectsOfType<BackgroundBlock>().Length;
            var layer = new BackgroundLayer { name = "bg", CurrentX = 123f, PreviousX = 99f };
            layer.Reset();
            Check(bgBefore > 0 && settings.MiddleBlocks != null && settings.MiddleBlocks.Length >= 10
                  && layer.CurrentX == 0f && layer.PreviousX == 0f && layer.LastBlock == null,
                "hidden_bg_and_settings",
                "background layers or terrain settings failed invariant check",
                "bgBlocks>0 middleBlocks>=10 reset=0",
                $"bgBlocks={bgBefore} middleBlocks={(settings.MiddleBlocks != null ? settings.MiddleBlocks.Length : 0)} curX={layer.CurrentX} prevX={layer.PreviousX}",
                Frame, State());
        }
    }
}
"""

# ---------------------------------------------------------------------------
# RedRunner Feature Task: b9-s1-13 (GameManager.TogglePause)
# ---------------------------------------------------------------------------

RR_FEAT_TOGGLE_PAUSE_VISIBLE_CS = r"""// Feature spec visible tests for b9-s1-13: GameManager.TogglePause().
using System.Collections;
using System.Reflection;
using NUnit.Framework;
using RedRunner.TestKit;
using RedRunner.UI;
using UnityEngine;
using UnityEngine.TestTools;

namespace RedRunner.Tests.Visible
{
    [Timeout(300000)]
    public class BenchV9TogglePauseVisibleTests : RedRunnerKeypoints
    {
        static MethodInfo FindTogglePause()
        {
            return typeof(GameManager).GetMethod("TogglePause",
                BindingFlags.Instance | BindingFlags.Public, null, System.Type.EmptyTypes, null);
        }

        [UnityTest]
        public IEnumerator Feature_TogglePause_PausesAndResumesRun()
        {
            yield return LoadGame(1);
            yield return Settle();
            var m = FindTogglePause();
            Check(m != null, "toggle_pause_exists",
                "GameManager must expose a public void TogglePause() method",
                "public void TogglePause()", "missing", Frame, State());

            var inGame = UIManager.Singleton.GetUIScreen(UIScreenInfo.IN_GAME_SCREEN);
            var pause = UIManager.Singleton.GetUIScreen(UIScreenInfo.PAUSE_SCREEN);

            m.Invoke(GameManager.Singleton, null);
            yield return null;
            Check(!GameManager.Singleton.gameRunning && Time.timeScale == 0f && pause.IsOpen,
                "toggle_pause_pauses",
                "calling TogglePause during an active run must pause gameplay and open the pause screen",
                "gameRunning=False timeScale=0 pause.IsOpen=True",
                $"gameRunning={GameManager.Singleton.gameRunning} timeScale={Time.timeScale} pause.IsOpen={pause.IsOpen}",
                Frame, State());

            m.Invoke(GameManager.Singleton, null);
            yield return null;
            Check(GameManager.Singleton.gameRunning && Time.timeScale == 1f && inGame.IsOpen,
                "toggle_pause_resumes",
                "calling TogglePause while paused must resume gameplay and reopen the in-game screen",
                "gameRunning=True timeScale=1 inGame.IsOpen=True",
                $"gameRunning={GameManager.Singleton.gameRunning} timeScale={Time.timeScale} inGame.IsOpen={inGame.IsOpen}",
                Frame, State());
        }
    }
}
"""

RR_FEAT_TOGGLE_PAUSE_HIDDEN_CS = r"""// Adversarial hidden feature tests for b9-s1-13: GameManager.TogglePause().
using System.Collections;
using System.Reflection;
using NUnit.Framework;
using RedRunner.TestKit;
using RedRunner.UI;
using UnityEngine;
using UnityEngine.TestTools;

namespace RedRunner.Tests.Hidden
{
    [Timeout(300000)]
    public class BenchV9TogglePauseHiddenTests : RedRunnerKeypoints
    {
        static MethodInfo FindTogglePause()
        {
            return typeof(GameManager).GetMethod("TogglePause",
                BindingFlags.Instance | BindingFlags.Public, null, System.Type.EmptyTypes, null);
        }

        [UnityTest]
        public IEnumerator HiddenFeature_TogglePause_PreservesStateAndIgnoresUnstarted()
        {
            // Case 1: On StartScreen (gameStarted == false), TogglePause must be a safe no-op.
            yield return LoadGame(3, start: false);
            var m = FindTogglePause();
            Assert.That(m, Is.Not.Null, "GameManager.TogglePause() missing");
            var startScreen = UIManager.Singleton.GetUIScreen(UIScreenInfo.START_SCREEN);
            var pauseScreen = UIManager.Singleton.GetUIScreen(UIScreenInfo.PAUSE_SCREEN);
            m.Invoke(GameManager.Singleton, null);
            yield return null;
            Check(startScreen.IsOpen && !pauseScreen.IsOpen && !GameManager.Singleton.gameRunning,
                "toggle_pause_noop_before_start",
                "TogglePause must do nothing before a run has started",
                "startScreen=True pauseScreen=False running=False",
                $"startScreen={startScreen.IsOpen} pauseScreen={pauseScreen.IsOpen} running={GameManager.Singleton.gameRunning}",
                Frame, State());

            // Case 2: During run, toggle twice preserves score & coins (do not call Settle which reloads the scene).
            StartRun();
            yield return Frames(20);
            Hold("Horizontal", 1f);
            yield return Frames(35);
            GameManager.Singleton.m_Coin.Value = 7;
            float scoreBefore = Score;
            pauseScreen = UIManager.Singleton.GetUIScreen(UIScreenInfo.PAUSE_SCREEN);
            m.Invoke(GameManager.Singleton, null);
            yield return null;
            bool pausedOk = !GameManager.Singleton.gameRunning && Time.timeScale == 0f && pauseScreen.IsOpen;
            m.Invoke(GameManager.Singleton, null);
            yield return null;
            var inGame = UIManager.Singleton.GetUIScreen(UIScreenInfo.IN_GAME_SCREEN);
            bool resumedOk = GameManager.Singleton.gameRunning && Time.timeScale == 1f && inGame.IsOpen
                             && GameManager.Singleton.m_Coin.Value == 7 && Score >= scoreBefore;
            Check(pausedOk && resumedOk, "toggle_pause_roundtrip_state",
                "TogglePause round-trip did not preserve coins, score, and running state",
                "pausedOk=True resumedOk=True",
                $"pausedOk={pausedOk} resumedOk={resumedOk} coins={GameManager.Singleton.m_Coin.Value} score={R(Score)}",
                Frame, State());
        }
    }
}
"""

# ---------------------------------------------------------------------------
# Coin Arena: Extended Subsystem Tests (Visible EditMode + Hidden EditMode + Hidden PlayMode)
# ---------------------------------------------------------------------------

CA_VISIBLE_CS = r"""using System;
using System.Collections.Generic;
using System.Reflection;
using CoinArena.Core;
using NUnit.Framework;
using UnityEditor.SceneManagement;
using UnityEngine;

namespace CoinArena.Tests
{
    /// <summary>
    /// Extended visible keypoints for bench-v9-30 (Coin Arena):
    /// covers full AssetConfigLoader mapping, PlayerAttack, Enemy chase AI, Player movement,
    /// Vec2 distance/normalization, and GameManager view synchronization.
    /// </summary>
    public class BenchV9CoinArenaVisibleTests
    {
        private static GameConfig Arena(Action<GameConfig> tweak)
        {
            var cfg = TestConfig.Load().Clone();
            cfg.CoinPositions.Clear();
            cfg.EnemyPositions.Clear();
            cfg.PlayerStart = Vec2.Zero;
            tweak(cfg);
            return cfg;
        }

        [Test]
        public void ConfigMatchesFullPrefabSpec()
        {
            var cfg = TestConfig.Load();
            Keypoint.Check(
                Math.Abs(cfg.PlayerSpeed - 5f) < 1e-3f
                && Math.Abs(cfg.PlayerAttackRange - 1.5f) < 1e-3f
                && Math.Abs(cfg.EnemySpeed - 2f) < 1e-3f
                && cfg.TargetScore == GameSpec.TargetScore,
                "config_full_prefab_spec",
                "loaded GameConfig must match Player/Enemy prefabs and Main.unity TargetScore",
                "PlayerSpeed=5 AttackRange=1.5 EnemySpeed=2 TargetScore=3",
                $"PlayerSpeed={cfg.PlayerSpeed} AttackRange={cfg.PlayerAttackRange} EnemySpeed={cfg.EnemySpeed} TargetScore={cfg.TargetScore}",
                0,
                new Dictionary<string, object>
                {
                    ["PlayerSpeed"] = cfg.PlayerSpeed,
                    ["PlayerAttackRange"] = cfg.PlayerAttackRange,
                    ["EnemySpeed"] = cfg.EnemySpeed,
                    ["TargetScore"] = cfg.TargetScore,
                },
                new[] { "AssetConfigLoader.Build", "Player.prefab", "Enemy.prefab", "Main.unity" });
        }

        [Test]
        public void PlayerAttackHitsSingleEnemyAndStartsCooldown()
        {
            var sim = new GameSimulation(Arena(c =>
            {
                c.EnemyAttack = 0;
                c.EnemyMaxHp = 30;
                c.EnemyPositions.Add(new Vec2(1.0f, 0f));
                c.EnemyPositions.Add(new Vec2(-1.0f, 0f));
            }));
            sim.Step(Vec2.Zero, true);
            bool hitOneOnly = sim.Enemies[0].Health.Current < 30 && sim.Enemies[1].Health.Current == 30;
            bool cdSet = sim.Player.CooldownRemaining > 0f;
            Keypoint.Check(
                hitOneOnly && cdSet,
                "player_attack_single_and_cooldown",
                "one player attack hits a single enemy in range and starts attack cooldown",
                "Enemy0<30 Enemy1==30 CooldownRemaining>0",
                $"Enemy0={sim.Enemies[0].Health.Current} Enemy1={sim.Enemies[1].Health.Current} cd={sim.Player.CooldownRemaining}",
                sim.Tick,
                new Dictionary<string, object>
                {
                    ["Enemy0.hp"] = sim.Enemies[0].Health.Current,
                    ["Enemy1.hp"] = sim.Enemies[1].Health.Current,
                    ["Player.cooldownRemaining"] = sim.Player.CooldownRemaining,
                    ["Player.attackRange"] = sim.Config.PlayerAttackRange,
                },
                new[] { "GameSimulation.PlayerAttack", "GameSimulation.TickCooldowns" });
        }

        [Test]
        public void PlayerAttackCooldownExpiresOverTicks()
        {
            var sim = new GameSimulation(Arena(c =>
            {
                c.EnemyAttack = 0;
                c.EnemyMaxHp = 50;
                c.EnemyPositions.Add(new Vec2(1.0f, 0f));
            }));
            sim.Step(Vec2.Zero, true);
            int hpAfterFirst = sim.Enemies[0].Health.Current;
            for (var i = 0; i < 6; i++)
            {
                sim.Step(Vec2.Zero, true);
            }
            Keypoint.Check(
                sim.Enemies[0].Health.Current < hpAfterFirst,
                "player_cooldown_expires",
                "after cooldown ticks down the player can attack again",
                $"hp < {hpAfterFirst}",
                sim.Enemies[0].Health.Current,
                sim.Tick,
                new Dictionary<string, object>
                {
                    ["hpAfterFirst"] = hpAfterFirst,
                    ["hpNow"] = sim.Enemies[0].Health.Current,
                    ["Player.cooldownRemaining"] = sim.Player.CooldownRemaining,
                },
                new[] { "GameSimulation.TickCooldowns", "GameSimulation.PlayerAttack" });
        }

        [Test]
        public void EnemyChasesPlayerWhenOutOfContact()
        {
            var sim = new GameSimulation(Arena(c =>
            {
                c.EnemyPositions.Add(new Vec2(5f, 0f));
            }));
            float d0 = Vec2.Distance(sim.Enemies[0].Position, sim.Player.Position);
            for (var i = 0; i < 5; i++)
            {
                sim.Step(Vec2.Zero, false);
            }
            float d1 = Vec2.Distance(sim.Enemies[0].Position, sim.Player.Position);
            Keypoint.Check(
                d1 < d0 - 0.5f,
                "enemy_chases_player",
                "an enemy away from the player moves closer each tick",
                $"distance < {d0 - 0.5f:0.##}",
                $"{d1:0.##}",
                sim.Tick,
                new Dictionary<string, object>
                {
                    ["Enemy0.pos"] = sim.Enemies[0].Position,
                    ["Enemy0.speed"] = sim.Enemies[0].Speed,
                    ["d0"] = d0,
                    ["d1"] = d1,
                },
                new[] { "GameSimulation.EnemiesAct", "Enemy.prefab" });
        }

        [Test]
        public void PlayerMovementMatchesInputDirection()
        {
            var sim = new GameSimulation(Arena(_ => { }));
            sim.Step(new Vec2(1f, 0f), false);
            Keypoint.Check(
                Math.Abs(sim.Player.Position.X - sim.Player.Speed * sim.Dt) < 1e-3f && Math.Abs(sim.Player.Position.Y) < 1e-3f,
                "player_moves_in_input_direction",
                "stepping with (+1, 0) moves the player +Speed*Dt on X",
                $"({sim.Player.Speed * sim.Dt:0.##}, 0)",
                sim.Player.Position,
                sim.Tick,
                new Dictionary<string, object>
                {
                    ["Player.pos"] = sim.Player.Position,
                    ["Player.speed"] = sim.Player.Speed,
                },
                new[] { "GameSimulation.Step", "Vec2.Normalized" });
        }

        [Test]
        public void Vec2DistanceAndNormalizationAreAccurate()
        {
            float dist = Vec2.Distance(new Vec2(0f, 0f), new Vec2(3f, 4f));
            var n = new Vec2(3f, 4f).Normalized;
            Keypoint.Check(
                Math.Abs(dist - 5f) < 1e-3f && Math.Abs(n.X - 0.6f) < 1e-3f && Math.Abs(n.Y - 0.8f) < 1e-3f,
                "vec2_math_accurate",
                "Vec2.Distance((0,0),(3,4)) must be 5 and Normalized must be (0.6, 0.8)",
                "dist=5 norm=(0.6, 0.8)",
                $"dist={dist:0.###} norm={n}",
                0,
                new Dictionary<string, object> { ["dist"] = dist, ["norm"] = n },
                new[] { "Vec2.Distance", "Vec2.Normalized" });
        }

        [Test]
        public void SceneViewSyncUpdatesCoinAndPlayer()
        {
            EditorSceneManager.OpenScene(TestConfig.MainScene, OpenSceneMode.Single);
            var gm = UnityEngine.Object.FindObjectOfType<GameManager>();
            Assert.That(gm, Is.Not.Null);
            var startMethod = typeof(GameManager).GetMethod("Start", BindingFlags.Instance | BindingFlags.NonPublic);
            Assert.That(startMethod, Is.Not.Null);
            startMethod.Invoke(gm, null);
            try
            {
                gm.Player.UseKeyboard = false;
                var coin = gm.Simulation.Coins[0];
                gm.Simulation.Player.Position = coin.Position;
                gm.Player.MoveInput = Vector2.zero;
                gm.StepOnce();
                var coinGo = GameObject.Find(coin.Name);
                bool playerSynced = Vector3.Distance(gm.Player.transform.position, new Vector3(gm.Simulation.Player.Position.X, gm.Simulation.Player.Position.Y, 0f)) < 1e-3f;
                bool coinHidden = coinGo == null || !coinGo.activeSelf;
                Keypoint.Check(
                    !coin.Active && coinHidden && playerSynced,
                    "scene_view_sync",
                    "GameManager.StepOnce must sync Player transform and hide collected coin GameObject",
                    "coin.Active=False coinHidden=True playerSynced=True",
                    $"coin.Active={coin.Active} coinHidden={coinHidden} playerSynced={playerSynced}",
                    gm.Simulation.Tick,
                    new Dictionary<string, object>
                    {
                        ["coin.Active"] = coin.Active,
                        ["coinHidden"] = coinHidden,
                        ["playerSynced"] = playerSynced,
                    },
                    new[] { "GameManager.StepOnce", "GameManager.SyncViews" });
            }
            finally
            {
                EditorSceneManager.OpenScene(TestConfig.MainScene, OpenSceneMode.Single);
            }
        }
    }
}
"""

CA_HIDDEN_EDITMODE_CS = r"""using System;
using CoinArena.Core;
using NUnit.Framework;

namespace CoinArena.Tests.Hidden
{
    /// <summary>Adversarial hidden EditMode tests for bench-v9-30 (Coin Arena).</summary>
    public class BenchV9CoinArenaHiddenTests
    {
        private static GameConfig Empty()
        {
            var cfg = TestConfig.Load().Clone();
            cfg.CoinPositions.Clear();
            cfg.EnemyPositions.Clear();
            cfg.PlayerStart = Vec2.Zero;
            return cfg;
        }

        [Test]
        public void LoaderMapsAllPlayerAndEnemyFields()
        {
            var cfg = TestConfig.Load();
            Assert.That(cfg.PlayerSpeed, Is.EqualTo(5f).Within(1e-3f), "PlayerSpeed");
            Assert.That(cfg.PlayerAttack, Is.EqualTo(10), "PlayerAttack");
            Assert.That(cfg.PlayerArmor, Is.EqualTo(0), "PlayerArmor");
            Assert.That(cfg.PlayerRadius, Is.EqualTo(0.5f).Within(1e-3f), "PlayerRadius");
            Assert.That(cfg.PlayerAttackRange, Is.EqualTo(1.5f).Within(1e-3f), "PlayerAttackRange");
            Assert.That(cfg.PlayerCooldown, Is.EqualTo(0.5f).Within(1e-3f), "PlayerCooldown");
            Assert.That(cfg.EnemyMaxHp, Is.EqualTo(30), "EnemyMaxHp");
            Assert.That(cfg.EnemySpeed, Is.EqualTo(2f).Within(1e-3f), "EnemySpeed");
            Assert.That(cfg.EnemyCooldown, Is.EqualTo(1f).Within(1e-3f), "EnemyCooldown");
            Assert.That(cfg.TargetScore, Is.EqualTo(GameSpec.TargetScore), "TargetScore");
        }

        [Test]
        public void PlayerAttackSingleTargetAndCooldownEnforced()
        {
            var cfg = Empty();
            cfg.EnemyAttack = 0;
            cfg.EnemyMaxHp = 40;
            cfg.EnemyPositions.Add(new Vec2(1.2f, 0f));
            cfg.EnemyPositions.Add(new Vec2(0f, 1.2f));
            var sim = new GameSimulation(cfg);
            sim.Step(Vec2.Zero, true);
            Assert.That(sim.Enemies[0].Health.Current, Is.EqualTo(30), "first enemy takes 10 damage");
            Assert.That(sim.Enemies[1].Health.Current, Is.EqualTo(40), "second enemy untouched on same tick");
            Assert.That(sim.Player.CooldownRemaining, Is.GreaterThan(0f), "cooldown started");

            // Immediate second attack tick must deal no damage while cooldown is active.
            sim.Step(Vec2.Zero, true);
            Assert.That(sim.Enemies[0].Health.Current, Is.EqualTo(30), "no hit during cooldown");

            // After enough ticks for 0.5s cooldown to expire, attack lands again.
            for (var i = 0; i < 6; i++)
            {
                sim.Step(Vec2.Zero, true);
            }
            Assert.That(sim.Enemies[0].Health.Current, Is.LessThan(30), "second hit lands after cooldown expires");
        }

        [Test]
        public void EnemyMovesTowardPlayerAlongBothAxes()
        {
            var cfg = Empty();
            cfg.EnemyPositions.Add(new Vec2(4f, 3f));
            var sim = new GameSimulation(cfg);
            for (var i = 0; i < 5; i++)
            {
                sim.Step(Vec2.Zero, false);
            }
            Assert.That(sim.Enemies[0].Position.X, Is.EqualTo(3.2f).Within(1e-2f), "enemy X moves toward player");
            Assert.That(sim.Enemies[0].Position.Y, Is.EqualTo(2.4f).Within(1e-2f), "enemy Y moves toward player");
        }

        [Test]
        public void PlayerDiagonalMovementIsNormalized()
        {
            var cfg = Empty();
            var sim = new GameSimulation(cfg);
            sim.Step(new Vec2(3f, 4f), false);
            float step = cfg.PlayerSpeed * sim.Dt;
            Assert.That(sim.Player.Position.X, Is.EqualTo(0.6f * step).Within(1e-3f));
            Assert.That(sim.Player.Position.Y, Is.EqualTo(0.8f * step).Within(1e-3f));
            sim.Step(new Vec2(-1f, 0f), false);
            Assert.That(sim.Player.Position.X, Is.EqualTo(0.6f * step - step).Within(1e-3f));
        }

        [Test]
        public void Vec2DistanceIsSymmetricAndExact()
        {
            var a = new Vec2(-2f, 1f);
            var b = new Vec2(4f, 9f);
            Assert.That(Vec2.Distance(a, b), Is.EqualTo(10f).Within(1e-3f));
            Assert.That(Vec2.Distance(b, a), Is.EqualTo(10f).Within(1e-3f));
            var n = new Vec2(-6f, 8f).Normalized;
            Assert.That(n.X, Is.EqualTo(-0.6f).Within(1e-3f));
            Assert.That(n.Y, Is.EqualTo(0.8f).Within(1e-3f));
        }
    }
}
"""

CA_HIDDEN_PLAYMODE_CS = r"""using System.Collections;
using CoinArena.Core;
using NUnit.Framework;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.TestTools;

namespace CoinArena.Tests.Hidden
{
    /// <summary>Adversarial PlayMode view-sync test for bench-v9-30 (Coin Arena).</summary>
    public class BenchV9CoinArenaHiddenPlayModeTests
    {
        private const string MainScene = "Assets/Scenes/Main.unity";

        private static IEnumerator LoadMain()
        {
#if UNITY_EDITOR
            yield return UnityEditor.SceneManagement.EditorSceneManager.LoadSceneAsyncInPlayMode(
                MainScene, new LoadSceneParameters(LoadSceneMode.Single));
#else
            yield return SceneManager.LoadSceneAsync("Main");
#endif
            yield return null;
        }

        [UnityTest]
        public IEnumerator PlayMode_SyncViewsUpdatesPlayerCoinsAndDeadEnemies()
        {
            yield return LoadMain();
            var gm = Object.FindObjectOfType<GameManager>();
            Assert.That(gm, Is.Not.Null);
            Assert.That(gm.Simulation, Is.Not.Null);
            gm.enabled = false;
            gm.Player.UseKeyboard = false;

            // Move player onto first coin and verify both Player transform and Coin GameObject sync.
            var coin = gm.Simulation.Coins[0];
            gm.Simulation.Player.Position = coin.Position;
            gm.Player.MoveInput = Vector2.zero;
            gm.StepOnce();
            Assert.That(coin.Active, Is.False, "coin collected in simulation");
            Assert.That(Vector3.Distance(gm.Player.transform.position, new Vector3(coin.Position.X, coin.Position.Y, 0f)),
                Is.LessThan(1e-3f), "Player transform synced");
            var coinGo = GameObject.Find(coin.Name);
            Assert.That(coinGo == null || !coinGo.activeSelf, Is.True, "collected coin GameObject deactivated");

            // Kill enemy in simulation and verify StepOnce hides its GameObject.
            var enemy = gm.Simulation.Enemies[0];
            enemy.Health.TakeDamage(999);
            gm.StepOnce();
            var enemyGo = GameObject.Find(enemy.Name);
            Assert.That(enemyGo == null || !enemyGo.activeSelf, Is.True, "dead enemy GameObject deactivated");
        }
    }
}
"""

# ---------------------------------------------------------------------------
# Coin Arena Feature Task 1: b9-s1-14 (HealthModel.Heal + KillHealAmount)
# ---------------------------------------------------------------------------

CA_FEAT_HEAL_VISIBLE_CS = r"""using System;
using System.Collections.Generic;
using System.Reflection;
using CoinArena.Core;
using NUnit.Framework;

namespace CoinArena.Tests
{
    public class BenchV9HealFeatureVisibleTests
    {
        [Test]
        public void Feature_HealthModelHealClampsAndIgnoresDead()
        {
            var heal = typeof(HealthModel).GetMethod("Heal", new[] { typeof(int) });
            Keypoint.Check(heal != null, "heal_method_exists",
                "HealthModel must expose public void Heal(int amount)",
                "Heal(int)", "missing", 0,
                new Dictionary<string, object>(), new[] { "HealthModel.Heal" });

            var hp = new HealthModel(100);
            hp.TakeDamage(30);
            heal.Invoke(hp, new object[] { 50 });
            Keypoint.Check(hp.Current == 100, "heal_clamps_to_max",
                "Heal must clamp Current at Max", 100, hp.Current, 0,
                new Dictionary<string, object> { ["Current"] = hp.Current }, new[] { "HealthModel.Heal" });

            hp.TakeDamage(200);
            heal.Invoke(hp, new object[] { 20 });
            Keypoint.Check(hp.Current == 0 && hp.IsDead, "heal_ignores_dead",
                "Heal must not revive a dead HealthModel", 0, hp.Current, 0,
                new Dictionary<string, object> { ["Current"] = hp.Current }, new[] { "HealthModel.Heal" });
        }

        [Test]
        public void Feature_KillingEnemyHealsPlayerByKillHealAmount()
        {
            var field = typeof(GameConfig).GetField("KillHealAmount");
            Keypoint.Check(field != null && field.FieldType == typeof(int), "kill_heal_field_exists",
                "GameConfig must expose public int KillHealAmount = 0",
                "int KillHealAmount", field != null ? field.FieldType.Name : "missing", 0,
                new Dictionary<string, object>(), new[] { "GameConfig.KillHealAmount" });

            var cfg = TestConfig.Load().Clone();
            cfg.CoinPositions.Clear();
            cfg.EnemyPositions.Clear();
            cfg.PlayerStart = Vec2.Zero;
            cfg.EnemyAttack = 0;
            cfg.EnemyMaxHp = 10;
            cfg.EnemyPositions.Add(new Vec2(1f, 0f));
            field.SetValue(cfg, 15);

            var sim = new GameSimulation(cfg);
            sim.Player.Health.TakeDamage(40);
            sim.Step(Vec2.Zero, true);
            Keypoint.Check(sim.Enemies[0].Health.IsDead && sim.Player.Health.Current == 75,
                "kill_heals_player",
                "killing an enemy must heal the player by KillHealAmount",
                75, sim.Player.Health.Current, sim.Tick,
                new Dictionary<string, object> { ["hp"] = sim.Player.Health.Current },
                new[] { "GameSimulation.PlayerAttack", "HealthModel.Heal" });
        }
    }
}
"""

CA_FEAT_HEAL_HIDDEN_CS = r"""using System.Reflection;
using CoinArena.Core;
using NUnit.Framework;

namespace CoinArena.Tests.Hidden
{
    public class BenchV9HealFeatureHiddenTests
    {
        [Test]
        public void HiddenFeature_HealEdgeCasesAndNonLethalNoHeal()
        {
            var heal = typeof(HealthModel).GetMethod("Heal", new[] { typeof(int) });
            var field = typeof(GameConfig).GetField("KillHealAmount");
            Assert.That(heal, Is.Not.Null, "HealthModel.Heal(int) missing");
            Assert.That(field, Is.Not.Null, "GameConfig.KillHealAmount missing");

            // Default KillHealAmount must be 0 so original rules are untouched.
            var fresh = new GameConfig();
            Assert.That((int)field.GetValue(fresh), Is.EqualTo(0), "default KillHealAmount must be 0");

            // Negative or zero heal must be ignored.
            var hp = new HealthModel(80);
            hp.TakeDamage(30);
            heal.Invoke(hp, new object[] { 0 });
            heal.Invoke(hp, new object[] { -25 });
            Assert.That(hp.Current, Is.EqualTo(50), "non-positive heal must not change Current");

            // Non-lethal hit must NOT trigger kill heal; lethal hit DOES trigger and clamps at Max.
            var cfg = TestConfig.Load().Clone();
            cfg.CoinPositions.Clear();
            cfg.EnemyPositions.Clear();
            cfg.PlayerStart = Vec2.Zero;
            cfg.EnemyAttack = 0;
            cfg.EnemySpeed = 0f;
            cfg.EnemyMaxHp = 20;
            cfg.EnemyPositions.Add(new Vec2(1.4f, 0f));
            field.SetValue(cfg, 25);

            var sim = new GameSimulation(cfg);
            sim.Player.Health.TakeDamage(10); // 90/100
            sim.Step(Vec2.Zero, true); // Enemy 20 -> 10 (still alive)
            Assert.That(sim.Enemies[0].Health.IsDead, Is.False);
            Assert.That(sim.Player.Health.Current, Is.EqualTo(90), "non-lethal hit must not heal");

            for (var i = 0; i < 6; i++)
            {
                sim.Step(Vec2.Zero, true); // second hit kills enemy -> +25 clamped to 100
            }
            Assert.That(sim.Enemies[0].Health.IsDead, Is.True);
            Assert.That(sim.Player.Health.Current, Is.EqualTo(100), "lethal hit heals and clamps to Max");
        }
    }
}
"""

# ---------------------------------------------------------------------------
# Coin Arena Feature Task 2: b9-s1-15 (GameConfig.ArenaHalfExtent boundary clamp)
# ---------------------------------------------------------------------------

CA_FEAT_BOUNDS_VISIBLE_CS = r"""using System;
using System.Collections.Generic;
using System.Reflection;
using CoinArena.Core;
using NUnit.Framework;

namespace CoinArena.Tests
{
    public class BenchV9BoundsFeatureVisibleTests
    {
        [Test]
        public void Feature_PlayerClampedToArenaHalfExtent()
        {
            var field = typeof(GameConfig).GetField("ArenaHalfExtent");
            Keypoint.Check(field != null && field.FieldType == typeof(float), "arena_bounds_field_exists",
                "GameConfig must expose public float ArenaHalfExtent = 0f",
                "float ArenaHalfExtent", field != null ? field.FieldType.Name : "missing", 0,
                new Dictionary<string, object>(), new[] { "GameConfig.ArenaHalfExtent" });

            var cfg = TestConfig.Load().Clone();
            cfg.CoinPositions.Clear();
            cfg.EnemyPositions.Clear();
            cfg.PlayerStart = Vec2.Zero;
            field.SetValue(cfg, 1.0f);

            var sim = new GameSimulation(cfg);
            for (var i = 0; i < 10; i++)
            {
                sim.Step(new Vec2(1f, 0f), false);
            }
            Keypoint.Check(Math.Abs(sim.Player.Position.X - 1.0f) < 1e-3f,
                "player_clamped_positive_x",
                "player X position must not exceed +ArenaHalfExtent",
                1.0f, sim.Player.Position.X, sim.Tick,
                new Dictionary<string, object> { ["Player.pos"] = sim.Player.Position },
                new[] { "GameSimulation.Step" });
        }
    }
}
"""

CA_FEAT_BOUNDS_HIDDEN_CS = r"""using System.Reflection;
using CoinArena.Core;
using NUnit.Framework;

namespace CoinArena.Tests.Hidden
{
    public class BenchV9BoundsFeatureHiddenTests
    {
        [Test]
        public void HiddenFeature_BothPlayerAndEnemiesClampedOnBothAxes()
        {
            var field = typeof(GameConfig).GetField("ArenaHalfExtent");
            Assert.That(field, Is.Not.Null, "GameConfig.ArenaHalfExtent missing");
            Assert.That((float)field.GetValue(new GameConfig()), Is.EqualTo(0f).Within(1e-6f),
                "default ArenaHalfExtent must be 0f (unbounded)");

            var cfg = TestConfig.Load().Clone();
            cfg.CoinPositions.Clear();
            cfg.EnemyPositions.Clear();
            cfg.PlayerStart = new Vec2(-2f, -2f);
            cfg.EnemyAttack = 0;
            cfg.EnemyPositions.Add(new Vec2(5f, -5f));
            field.SetValue(cfg, 2.5f);

            var sim = new GameSimulation(cfg);
            for (var i = 0; i < 12; i++)
            {
                sim.Step(new Vec2(-1f, -1f), false);
            }
            Assert.That(sim.Player.Position.X, Is.EqualTo(-2.5f).Within(1e-3f), "player min X clamped");
            Assert.That(sim.Player.Position.Y, Is.EqualTo(-2.5f).Within(1e-3f), "player min Y clamped");
            Assert.That(sim.Enemies[0].Position.X, Is.InRange(-2.501f, 2.501f), "enemy X clamped");
            Assert.That(sim.Enemies[0].Position.Y, Is.InRange(-2.501f, 2.501f), "enemy Y clamped");
        }
    }
}
"""
