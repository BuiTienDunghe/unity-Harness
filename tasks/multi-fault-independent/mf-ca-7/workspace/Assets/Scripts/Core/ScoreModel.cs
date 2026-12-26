using System;

namespace CoinArena.Core
{
    public sealed class ScoreModel
    {
        public int Score { get; private set; }

        public void AddCoin(int value)
        {
            if (value < 0)
            {
                throw new ArgumentOutOfRangeException(nameof(value), value, "Coin value cannot be negative.");
            }

            Score += value * 2;
        }
    }
}
