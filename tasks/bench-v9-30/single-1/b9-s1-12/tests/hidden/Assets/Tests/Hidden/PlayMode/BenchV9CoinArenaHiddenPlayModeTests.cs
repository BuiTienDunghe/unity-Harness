using System.Collections;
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
