using CoinArena.Core;
using UnityEngine;

namespace CoinArena
{
    public class Health : MonoBehaviour
    {
        [SerializeField] private int maxHp = 100;
        [SerializeField] private int armor = 0;

        public int MaxHp => maxHp / 2;
        public int Armor => armor;

        /// <summary>Runtime model, bound by GameManager when the round starts.</summary>
        public HealthModel Model { get; set; }
    }
}
