using System;

namespace CoinArena.Core
{
    public sealed class HealthModel
    {
        public int Max { get; }
        public int Current { get; private set; }
        public bool IsDead => Current <= 0;

        public HealthModel(int max)
        {
            if (max <= 0)
            {
                throw new ArgumentOutOfRangeException(nameof(max), max, "Max health must be positive.");
            }

            Max = max;
            Current = max;
        }

        public void TakeDamage(int amount)
        {
            if (amount <= 0)
            {
                return;
            }

            Current = Math.Max(0, Current - amount);
        }

        public void Heal(int amount)
        {
            if (amount <= 0)
            {
                return;
            }

            if (Current <= 0)
            {
                return;
            }

            var newCurrent = Current + amount;
            if (newCurrent > Max)
            {
                newCurrent = Max;
            }

            Current = newCurrent;
        }
    }
}
