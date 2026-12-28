using System.Collections.Generic;
using CoinArena.Core;
using UnityEngine;

namespace CoinArena
{
    public class GameManager : MonoBehaviour
    {
        [SerializeField] private PlayerController playerPrefab;
        [SerializeField] private Coin coinPrefab;
        [SerializeField] private Enemy enemyPrefab;
        [SerializeField] private int targetScore = 3;
        [SerializeField] private Vector2 playerStart = Vector2.zero;
        [SerializeField] private List<Vector2> coinPositions = new List<Vector2>();
        [SerializeField] private List<Vector2> enemyPositions = new List<Vector2>();
        [SerializeField] private float tickSeconds = 0.1f;

        public PlayerController PlayerPrefab => playerPrefab;
        public Coin CoinPrefab => coinPrefab;
        public Enemy EnemyPrefab => enemyPrefab;
        public int TargetScore => targetScore;
        public Vector2 PlayerStart => playerStart;
        public IReadOnlyList<Vector2> CoinPositions => coinPositions;
        public IReadOnlyList<Vector2> EnemyPositions => enemyPositions;

        public GameSimulation Simulation { get; private set; }
        public PlayerController Player { get; private set; }

        private readonly List<GameObject> coinViews = new List<GameObject>();
        private readonly List<GameObject> enemyViews = new List<GameObject>();
        private float accumulator;

        private void Start()
        {
            var config = AssetConfigLoader.Build(this);
            Simulation = new GameSimulation(config, tickSeconds);

            Player = Instantiate(playerPrefab, ToVector3(config.PlayerStart), Quaternion.identity);
            Player.name = "Player";
            var playerHealth = Player.GetComponent<Health>();
            playerHealth.Model = Simulation.Player.Health;

            for (var i = 0; i < Simulation.Coins.Count; i++)
            {
                var coin = Instantiate(coinPrefab, ToVector3(Simulation.Coins[i].Position), Quaternion.identity);
                coin.name = Simulation.Coins[i].Name;
                coinViews.Add(coin.gameObject);
            }

            for (var i = 0; i < Simulation.Enemies.Count; i++)
            {
                var enemy = Instantiate(enemyPrefab, ToVector3(Simulation.Enemies[i].Position), Quaternion.identity);
                enemy.name = Simulation.Enemies[i].Name;
                enemy.GetComponent<Health>().Model = Simulation.Enemies[i].Health;
                enemyViews.Add(enemy.gameObject);
            }
        }

        private void Update()
        {
            if (Simulation == null)
            {
                return;
            }

            accumulator += Time.deltaTime;
            while (accumulator >= tickSeconds)
            {
                accumulator -= tickSeconds;
                StepOnce();
            }
        }

        /// <summary>Advances exactly one simulation tick and syncs views. Public for tests.</summary>
        public void StepOnce()
        {
            Simulation.Step(Player.ReadMove(), Player.AttackPressed);
            SyncViews();
        }

        private void SyncViews()
        {
            Player.transform.position = ToVector3(Simulation.Player.Position);

            for (var i = 0; i < coinViews.Count; i++)
            {
                var coinEntity = Simulation.Coins[i];
                var coinView = coinViews[i];
                coinView.SetActive(coinEntity.Active);
                if (!coinEntity.Active)
                {
                    coinView.GetComponent<Coin>().CoinHidden = true;
                }
            }

            for (var i = 0; i < enemyViews.Count; i++)
            {
                enemyViews[i].transform.position = ToVector3(Simulation.Enemies[i].Position);
                enemyViews[i].SetActive(!Simulation.Enemies[i].Health.IsDead);
            }
        }

        private static Vector3 ToVector3(Vec2 v) => new Vector3(v.X, v.Y, 0f);
    }
}
