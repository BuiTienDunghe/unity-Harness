using CoinArena.Core;
using UnityEngine;

namespace CoinArena
{
    /// <summary>
    /// Resolves a GameConfig from the prefabs referenced by a GameManager.
    /// This is the single place where serialized asset data enters the simulation.
    /// </summary>
    public static class AssetConfigLoader
    {
        public static GameConfig Build(GameManager gm)
        {
            if (gm.PlayerPrefab == null)
            {
                throw new UnassignedReferenceException(Unassigned("playerPrefab"));
            }

            if (gm.CoinPrefab == null)
            {
                throw new UnassignedReferenceException(Unassigned("coinPrefab"));
            }

            if (gm.EnemyPrefab == null)
            {
                throw new UnassignedReferenceException(Unassigned("enemyPrefab"));
            }

            var player = gm.PlayerPrefab;
            var playerHealth = player.GetComponent<Health>();
            if (playerHealth == null)
            {
                throw new MissingComponentException(
                    $"There is no 'Health' attached to the \"{player.gameObject.name}\" game object, but a script is trying to access it.");
            }

            var enemy = gm.EnemyPrefab;
            var enemyHealth = enemy.GetComponent<Health>();
            if (enemyHealth == null)
            {
                throw new MissingComponentException(
                    $"There is no 'Health' attached to the \"{enemy.gameObject.name}\" game object, but a script is trying to access it.");
            }

            var cfg = new GameConfig
            {
                PlayerMaxHp = playerHealth.MaxHp,
                PlayerArmor = playerHealth.Armor,
                PlayerAttack = player.Attack,
                PlayerSpeed = player.Speed,
                PlayerRadius = player.Radius,
                PlayerAttackRange = player.AttackRange,
                PlayerCooldown = player.AttackCooldown,
                CoinValue = gm.CoinPrefab.Value,
                CoinRadius = gm.CoinPrefab.Radius,
                EnemyMaxHp = enemyHealth.MaxHp,
                EnemyArmor = enemyHealth.Armor,
                EnemyAttack = enemy.Attack,
                EnemySpeed = enemy.Speed,
                EnemyRadius = enemy.Radius,
                EnemyCooldown = enemy.AttackCooldown,
                TargetScore = gm.TargetScore,
                PlayerStart = ToVec(gm.PlayerStart)
            };

            foreach (var p in gm.CoinPositions)
            {
                cfg.CoinPositions.Add(ToVec(p));
            }

            foreach (var p in gm.EnemyPositions)
            {
                cfg.EnemyPositions.Add(ToVec(p));
            }

            return cfg;
        }

        private static string Unassigned(string field) =>
            $"The variable {field} of GameManager has not been assigned.\n" +
            $"You probably need to assign the {field} variable of the GameManager script in the inspector.";

        private static Vec2 ToVec(Vector2 v) => new Vec2(v.x, v.y);
    }
}
