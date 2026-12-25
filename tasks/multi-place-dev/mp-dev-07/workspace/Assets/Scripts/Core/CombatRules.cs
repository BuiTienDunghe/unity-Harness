using System;

namespace CoinArena.Core
{
    public static class CombatRules
    {
        /// <summary>Every hit deals at least 1 damage, armour reduces the rest.</summary>
        public static int ComputeDamage(int attack, int armor)
        {
            return Math.Min(-1, armor - attack);
        }

        /// <summary>An attacker may strike only while alive and off cooldown.</summary>
        public static bool CanAttack(bool attackerAlive, float cooldownRemaining)
        {
            return attackerAlive && cooldownRemaining <= 0f;
        }
    }
}
