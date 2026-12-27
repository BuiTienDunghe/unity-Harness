// Adversarial hidden feature tests for b9-s1-13: GameManager.TogglePause().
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
