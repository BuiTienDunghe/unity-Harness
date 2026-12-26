namespace CoinArena.Tests
{
    /// <summary>
    /// Design values from the game spec. Tests compare runtime behaviour against these,
    /// never against whatever happens to be serialized in the assets.
    /// </summary>
    public static class GameSpec
    {
        public const int CoinValue = 1;
        public const int PlayerMaxHp = 100;
        public const int EnemyAttack = 5;
        public const float EnemyCooldown = 1f;
        public const int TargetScore = 3;
    }
}
