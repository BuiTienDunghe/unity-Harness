// Extended visible behaviour tests for bench-v9-30 (RedRunner).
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
