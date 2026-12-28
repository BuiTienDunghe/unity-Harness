using System.Collections.Generic;

namespace CoinArena.Core
{
    /// <summary>
    /// Everything the simulation needs, resolved from serialized assets
    /// (see AssetConfigLoader on the Unity side).
    /// </summary>
    public sealed class GameConfig
    {
        public int PlayerMaxHp = 100;
        public int PlayerAttack = 10;
        public int PlayerArmor = 0;
        public float PlayerSpeed = 5f;
        public float PlayerRadius = 0.5f;
        public float PlayerAttackRange = 1.5f;
        public float PlayerCooldown = 0.5f;
        public float EnemyAttackRange = 0.5f;

        public int CoinValue = 1;
        public float CoinRadius = 0.3f;

        public int EnemyMaxHp = 30;
        public int EnemyAttack = 5;
        public int EnemyArmor = 0;
        public float EnemySpeed = 2f;
        public float EnemyRadius = 0.5f;
        public float EnemyCooldown = 1f;

        public int TargetScore = 3;

        public Vec2 PlayerStart = Vec2.Zero;
        public List<Vec2> CoinPositions = new List<Vec2>();
        public List<Vec2> EnemyPositions = new List<Vec2>();

        public GameConfig Clone()
        {
            var c = (GameConfig)MemberwiseClone();
            c.CoinPositions = new List<Vec2>(CoinPositions);
            c.EnemyPositions = new List<Vec2>(EnemyPositions);
            return c;
        }
    }
}
