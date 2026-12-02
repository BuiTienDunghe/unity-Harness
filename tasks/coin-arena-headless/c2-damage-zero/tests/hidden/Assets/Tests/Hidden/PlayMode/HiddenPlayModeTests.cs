using System.Collections;
using CoinArena.Core;
using NUnit.Framework;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.TestTools;

namespace CoinArena.Tests.Hidden
{
    /// <summary>Runs the real scene: GameManager.Start, prefab instantiation, view sync.</summary>
    public class HiddenPlayModeTests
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
        public IEnumerator SceneStartsAndSpawnsPlayerWithHealth()
        {
            yield return LoadMain();
            var gm = Object.FindObjectOfType<GameManager>();
            Assert.That(gm, Is.Not.Null, "GameManager in scene");
            Assert.That(gm.Simulation, Is.Not.Null, "GameManager.Start completed");
            var health = gm.Player.GetComponent<Health>();
            Assert.That(health, Is.Not.Null, "Player has Health");
            Assert.That(health.Model, Is.Not.Null, "Health bound to simulation");
        }

        [UnityTest]
        public IEnumerator WalkingOntoCoinScoresInScene()
        {
            yield return LoadMain();
            var gm = Object.FindObjectOfType<GameManager>();
            Assert.That(gm.Simulation, Is.Not.Null);
            gm.enabled = false;
            gm.Player.UseKeyboard = false;
            var coin = gm.Simulation.Coins[0];
            gm.Simulation.Player.Position = coin.Position;
            gm.StepOnce();
            Assert.That(coin.Active, Is.False, "coin collected");
            Assert.That(gm.Simulation.Score.Score, Is.EqualTo(1), "score after one coin");
        }
    }
}
