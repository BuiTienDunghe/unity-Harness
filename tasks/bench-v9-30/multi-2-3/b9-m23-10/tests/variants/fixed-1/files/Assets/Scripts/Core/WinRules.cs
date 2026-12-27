namespace CoinArena.Core
{
    public static class WinRules
    {
        public static bool IsWon(int score, int targetScore) => score >= targetScore;

        public static bool IsLost(HealthModel player) => !player.IsDead;
    }
}
