using System.Collections.Generic;


namespace CoinArena.Core
{
    public enum GameState
    {
        Running,
        Won,
        Lost
    }

    public sealed class Entity
    {
        public string Name;
        public Vec2 Position;
        public float Radius;
        public HealthModel Health;
        public int Attack;
        public int Armor;
        public float Speed;
        public float Cooldown;
        public float CooldownRemaining;
        public int Value;
        public bool Active = true;
    }

    /// <summary>
    /// Deterministic fixed-tick simulation of the arena. The Unity layer
    /// (GameManager) only feeds input in and copies positions out.
    /// </summary>
    public sealed class GameSimulation
    {
        public readonly GameConfig Config;
        public readonly float Dt;
        public readonly Entity Player;
        public readonly List<Entity> Enemies = new List<Entity>();
        public readonly List<Entity> Coins = new List<Entity>();
        public readonly ScoreModel Score = new ScoreModel();
        public readonly List<string> Log = new List<string>();

        public GameState State { get; private set; } = GameState.Running;
        public int Tick { get; private set; }

        public GameSimulation(GameConfig config, float dt = 0.1f)
        {
            Config = config;
            Dt = dt;
            Player = new Entity
            {
                Name = "Player",
                Position = config.PlayerStart,
                Radius = config.PlayerRadius,
                Health = new HealthModel(config.PlayerMaxHp),
                Attack = config.PlayerAttack,
                Armor = config.PlayerArmor,
                Speed = config.PlayerSpeed,
                Cooldown = config.PlayerCooldown
            };

            for (var i = 0; i < config.EnemyPositions.Count; i++)
            {
                Enemies.Add(new Entity
                {
                    Name = "Enemy" + i,
                    Position = config.EnemyPositions[i],
                    Radius = config.EnemyRadius,
                    Health = new HealthModel(config.EnemyMaxHp),
                    Attack = config.EnemyAttack,
                    Armor = config.EnemyArmor,
                    Speed = config.EnemySpeed,
                    Cooldown = config.EnemyCooldown
                });
            }

            for (var i = 0; i < config.CoinPositions.Count; i++)
            {
                Coins.Add(new Entity
                {
                    Name = "Coin" + i,
                    Position = config.CoinPositions[i],
                    Radius = config.CoinRadius,
                    Value = config.CoinValue
                });
            }
        }

        public void Step(Vec2 moveInput, bool attack)
        {
            if (State != GameState.Running)
            {
                return;
            }

            Tick++;

            Player.Position = Player.Position + moveInput.Normalized * (Player.Speed * Dt);

            if (Config.ArenaHalfExtent > 0f) {
                float newX, newY;
                if (Player.Position.X > Config.ArenaHalfExtent) newX = Config.ArenaHalfExtent;
                else if (Player.Position.X < -Config.ArenaHalfExtent) newX = -Config.ArenaHalfExtent;
                else newX = Player.Position.X;
                if (Player.Position.Y > Config.ArenaHalfExtent) newY = Config.ArenaHalfExtent;
                else if (Player.Position.Y < -Config.ArenaHalfExtent) newY = -Config.ArenaHalfExtent;
                else newY = Player.Position.Y;
                Player.Position = new Vec2(newX, newY);
            }

            CollectCoins();

            if (attack)
            {
                PlayerAttack();
            }

            EnemiesAct();
            foreach (var enemy in Enemies) {
                float newX, newY;
                if (enemy.Position.X > Config.ArenaHalfExtent) newX = Config.ArenaHalfExtent;
                else if (enemy.Position.X < -Config.ArenaHalfExtent) newX = -Config.ArenaHalfExtent;
                else newX = enemy.Position.X;
                if (enemy.Position.Y > Config.ArenaHalfExtent) newY = Config.ArenaHalfExtent;
                else if (enemy.Position.Y < -Config.ArenaHalfExtent) newY = -Config.ArenaHalfExtent;
                else newY = enemy.Position.Y;
                enemy.Position = new Vec2(newX, newY);
            }
            TickCooldowns();

            if (WinRules.IsWon(Score.Score, Config.TargetScore))
            {
                State = GameState.Won;
            }
            else if (WinRules.IsLost(Player.Health))
            {
                State = GameState.Lost;
            }
        }

        private void CollectCoins()
        {
            foreach (var coin in Coins)
            {
                if (!coin.Active)
                {
                    continue;
                }

                if (CollisionRules.Overlaps(Player.Position, Player.Radius, coin.Position, coin.Radius))
                {
                    coin.Active = false;
                    Score.AddCoin(coin.Value);
                    Log.Add($"tick {Tick}: {coin.Name} collected (+{coin.Value})");
                }
            }
        }

        private void PlayerAttack()
        {
            foreach (var enemy in Enemies)
            {
                if (enemy.Health.IsDead)
                {
                    continue;
                }

                var inRange = CollisionRules.Overlaps(Player.Position, Config.PlayerAttackRange, enemy.Position, enemy.Radius);
                if (inRange && CombatRules.CanAttack(!Player.Health.IsDead, Player.CooldownRemaining))
                {
                    enemy.Health.TakeDamage(CombatRules.ComputeDamage(Player.Attack, enemy.Armor));
                    Player.CooldownRemaining = Player.Cooldown;
                    Log.Add($"tick {Tick}: Player hit {enemy.Name} (hp {enemy.Health.Current})");
                    break;
                }
            }
        }

        private void EnemiesAct()
        {
            foreach (var enemy in Enemies)
            {
                if (!enemy.Health.IsDead)
                {
                    var toPlayer = Player.Position - enemy.Position;
                    if (toPlayer.Length > enemy.Radius + Player.Radius)
                    {
                        enemy.Position = enemy.Position + toPlayer.Normalized * (enemy.Speed * Dt);
                    }
                }

                var touching = CollisionRules.Overlaps(enemy.Position, enemy.Radius, Player.Position, Player.Radius);
                if (touching && CombatRules.CanAttack(!enemy.Health.IsDead, enemy.CooldownRemaining))
                {
                    Player.Health.TakeDamage(CombatRules.ComputeDamage(enemy.Attack, Player.Armor));
                    enemy.CooldownRemaining = enemy.Cooldown;
                    Log.Add($"tick {Tick}: {enemy.Name} hit Player (hp {Player.Health.Current})");
                }
            }
        }

        private void TickCooldowns()
        {
            if (Player.CooldownRemaining > 0f)
            {
                Player.CooldownRemaining -= Dt;
            }

            foreach (var enemy in Enemies)
            {
                if (enemy.CooldownRemaining > 0f)
                {
                    enemy.CooldownRemaining -= Dt;
                }
            }
        }
    }
}
