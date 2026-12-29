using System;
using System.Collections;
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.Events;

using BayatGames.SaveGameFree;
using BayatGames.SaveGameFree.Serializers;

using RedRunner.Characters;
using RedRunner.Collectables;
using RedRunner.TerrainGeneration;

namespace RedRunner
{
    public sealed class GameManager : MonoBehaviour
    {
        public delegate void AudioEnabledHandler(bool active);

        public delegate void ScoreHandler(float newScore, float highScore, float lastScore);

        public delegate void ResetHandler();

        public static event ResetHandler OnReset;
        public static event ScoreHandler OnScoreChanged;
        public static event AudioEnabledHandler OnAudioEnabled;

        // Testability hooks (see TESTABILITY.md). The defaults keep the original behaviour.
        // RealtimeWaits = false: the start screen opens one frame after Start instead of after 3 s
        // of real time, and the end screen opens 1.5 s of game time after death instead of 1.5 s
        // of real time.
        public static bool RealtimeWaits = true;
        // SaveDirectory set: save files are read from and written to this folder instead of
        // Application.persistentDataPath.
        public static string SaveDirectory = null;

        private static GameManager m_Singleton;

        public static GameManager Singleton
        {
            get
            {
                return m_Singleton;
            }
        }

        [SerializeField]
        private Character m_MainCharacter;
        [SerializeField]
        [TextArea(3, 30)]
        private string m_ShareText;
        [SerializeField]
        private string m_ShareUrl;
        private float m_StartScoreX = 0f;
        private float m_HighScore = 0f;
        private float m_LastScore = 0f;
        private float m_Score = 0f;

        private bool m_GameStarted = false;
        private bool m_GameRunning = false;
        private bool m_AudioEnabled = true;

        /// <summary>
        /// This is my developed callbacks compoents, because callbacks are so dangerous to use we need something that automate the sub/unsub to functions
        /// with this in-house developed callbacks feature, we garantee that the callback will be removed when we don't need it.
        /// </summary>
        public Property<int> m_Coin = new Property<int>(0);


        #region Getters
        public bool gameStarted
        {
            get
            {
                return m_GameStarted;
            }
        }

        public bool gameRunning
        {
            get
            {
                return m_GameRunning;
            }
        }

        public bool audioEnabled
        {
            get
            {
                return m_AudioEnabled;
            }
        }
        #endregion

        void Awake()
        {
            if (m_Singleton != null)
            {
                Destroy(gameObject);
                return;
            }
            SaveGame.Serializer = new SaveGameBinarySerializer();
            m_Singleton = this;
            m_Score = 0f;

            if (SaveGame.Exists(SaveKey("coin")))
            {
                m_Coin.Value = SaveGame.Load<int>(SaveKey("coin"));
            }
            else
            {
                m_Coin.Value = 0;
            }
            if (SaveGame.Exists(SaveKey("audioEnabled")))
            {
                SetAudioEnabled(SaveGame.Load<bool>(SaveKey("audioEnabled")));
            }
            else
            {
                SetAudioEnabled(true);
            }
            if (SaveGame.Exists(SaveKey("lastScore")))
            {
                m_LastScore = SaveGame.Load<float>(SaveKey("lastScore"));
            }
            else
            {
                m_LastScore = 0f;
            }
            if (SaveGame.Exists(SaveKey("highScore")))
            {
                m_HighScore = SaveGame.Load<float>(SaveKey("highScore"));
            }
            else
            {
                m_HighScore = 0f;
            }

        }

        void UpdateDeathEvent(bool isDead)
        {
            if (isDead)
            {
                StartCoroutine(DeathCrt());
            }
            else
            {
                StopCoroutine("DeathCrt");
            }
        }

        IEnumerator DeathCrt()
        {
            m_LastScore = m_Score;
            if (m_Score > m_HighScore)
            {
                m_HighScore = m_Score;
            }
            if (OnScoreChanged != null)
            {
                OnScoreChanged(m_Score, m_HighScore, m_LastScore);
            }

            if (RealtimeWaits)
                yield return new WaitForSecondsRealtime(1.5f);
            else
                yield return new WaitForSeconds(1.5f);

            EndGame();
            var endScreen = UIManager.Singleton.UISCREENS.Find(el => el.ScreenInfo == UIScreenInfo.END_SCREEN);
            UIManager.Singleton.OpenScreen(endScreen);
        }

        private void Start()
        {
            m_MainCharacter.IsDead.AddEventAndFire(UpdateDeathEvent, this);
            m_StartScoreX = m_MainCharacter.transform.position.x;
            Init();
        }

        public void Init()
        {
            EndGame();
            UIManager.Singleton.Init();
            StartCoroutine(Load());
        }

        void Update()
        {
            if (m_GameRunning)
            {
                if (m_MainCharacter.transform.position.x > m_StartScoreX && m_MainCharacter.transform.position.x > m_Score)
                {
                    m_Score = m_MainCharacter.transform.position.x;
                    if (OnScoreChanged != null)
                    {
                        OnScoreChanged(m_Score, m_HighScore, m_LastScore);
                    }
                }
            }
        }

        IEnumerator Load()
        {
            var startScreen = UIManager.Singleton.UISCREENS.Find(el => el.ScreenInfo == UIScreenInfo.START_SCREEN);
            if (RealtimeWaits)
                yield return new WaitForSecondsRealtime(3f);
            else
                yield return null; // one frame, so UIManager.Start (loading screen) has run
            UIManager.Singleton.OpenScreen(startScreen);
        }

        void OnApplicationQuit()
        {
            if (m_Score > m_HighScore)
            {
                m_HighScore = m_Score;
            }
            SaveGame.Save<int>(SaveKey("coin"), m_Coin.Value);
            SaveGame.Save<float>(SaveKey("lastScore"), m_Score);
            SaveGame.Save<float>(SaveKey("highScore"), m_HighScore);
        }

        // Testability hook: a rooted SaveGame identifier is used as the file path.
        static string SaveKey(string key)
        {
            return string.IsNullOrEmpty(SaveDirectory) ? key : System.IO.Path.Combine(SaveDirectory, key);
        }

        // Testability hook: static events, the singleton and timeScale outlive the scene, so a
        // later load of the scene would call into destroyed objects. Clear them when the live
        // GameManager goes away (duplicates destroyed in Awake leave the state alone).
        void OnDestroy()
        {
            if (m_Singleton == this)
            {
                m_Singleton = null;
                OnReset = null;
                OnScoreChanged = null;
                OnAudioEnabled = null;
                Time.timeScale = 1f;
            }
        }

        public void ExitGame()
        {
            Application.Quit();
        }

        public void ToggleAudioEnabled()
        {
            SetAudioEnabled(!m_AudioEnabled);
        }

        public void SetAudioEnabled(bool active)
        {
            m_AudioEnabled = active;
            AudioListener.volume = active ? 1f : 0f;
            if (OnAudioEnabled != null)
            {
                OnAudioEnabled(active);
            }
        }

        public void TogglePause()
        {
            if (m_GameStarted && m_MainCharacter != null && !m_MainCharacter.IsDead.Value && m_GameRunning)
            {
                // Pause the active run: stop gameplay, open pause screen
                Time.timeScale = 0f;
                m_GameRunning = false;
                UIManager.Singleton.OpenScreen(UIManager.Singleton.GetUIScreen(UIScreenInfo.PAUSE_SCREEN));
                GameManager.Singleton.StopGame();
            }
            else if (m_GameStarted && m_MainCharacter != null && !m_MainCharacter.IsDead.Value && !m_GameRunning)
            {
                // Resume the run: reopen in-game screen and resume gameplay
                Time.timeScale = 1f;
                m_GameRunning = true;
                UIManager.Singleton.CloseScreen(UIManager.Singleton.GetUIScreen(UIScreenInfo.PAUSE_SCREEN));
                UIManager.Singleton.OpenScreen(UIManager.Singleton.GetUIScreen(UIScreenInfo.IN_GAME_SCREEN));
                GameManager.Singleton.StartGame();
            }
        }

        public void StartGame()
        {
            m_GameStarted = true;
            ResumeGame();
        }

        public void StopGame()
        {
            m_GameRunning = false;
            Time.timeScale = 0f;
        }

        public void ResumeGame()
        {
            m_GameRunning = true;
            Time.timeScale = 1f;
        }

        public void EndGame()
        {
            m_GameStarted = false;
            StopGame();
        }

        public void RespawnMainCharacter()
        {
            RespawnCharacter(m_MainCharacter);
        }

        public void RespawnCharacter(Character character)
        {
            Block block = TerrainGenerator.Singleton.GetCharacterBlock();
            if (block != null)
            {
                Vector3 position = block.transform.position;
                position.y += 2.56f;
                position.x += 1.28f;
                character.transform.position = position;
                character.Reset();
            }
        }

        public void Reset()
        {
            m_Score = 0f;
            if (OnReset != null)
            {
                OnReset();
            }
        }

        public void ShareOnTwitter()
        {
            Share("https://twitter.com/intent/tweet?text={0}&url={1}");
        }

        public void ShareOnGooglePlus()
        {
            Share("https://plus.google.com/share?text={0}&href={1}");
        }

        public void ShareOnFacebook()
        {
            Share("https://www.facebook.com/sharer/sharer.php?u={1}");
        }

        public void Share(string url)
        {
            Application.OpenURL(string.Format(url, m_ShareText, m_ShareUrl));
        }

        [System.Serializable]
        public class LoadEvent : UnityEvent
        {

        }

    }

}