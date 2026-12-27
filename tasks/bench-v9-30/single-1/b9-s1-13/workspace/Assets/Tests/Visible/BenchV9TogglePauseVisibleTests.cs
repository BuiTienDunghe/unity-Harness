// Feature spec visible tests for b9-s1-13: GameManager.TogglePause().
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
