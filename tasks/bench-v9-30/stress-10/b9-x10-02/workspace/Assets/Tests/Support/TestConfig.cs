#if UNITY_5_3_OR_NEWER
using CoinArena.Core;
using UnityEditor.SceneManagement;
using UnityEngine;

namespace CoinArena.Tests
{
    /// <summary>Loads the GameConfig exactly as the game does: from the GameManager in Main.unity.</summary>
    public static class TestConfig
    {
        public const string MainScene = "Assets/Scenes/Main.unity";

        public static GameConfig Load()
        {
            EditorSceneManager.OpenScene(MainScene, OpenSceneMode.Single);
            var gm = Object.FindObjectOfType<GameManager>();
            if (gm == null)
            {
                throw new MissingReferenceException("No GameManager found in " + MainScene);
            }

            return AssetConfigLoader.Build(gm);
        }
    }
}
#endif
