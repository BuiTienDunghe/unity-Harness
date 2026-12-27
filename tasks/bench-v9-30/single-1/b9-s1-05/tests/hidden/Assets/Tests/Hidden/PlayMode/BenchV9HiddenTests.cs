// Adversarial hidden behaviour tests for bench-v9-30 (RedRunner).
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
