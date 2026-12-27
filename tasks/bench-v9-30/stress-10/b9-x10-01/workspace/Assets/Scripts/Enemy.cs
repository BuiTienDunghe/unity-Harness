using UnityEngine;

namespace CoinArena
{
    public class Enemy : MonoBehaviour
    {
        [SerializeField] private int attack = 5;
        [SerializeField] private float speed = 2f;
        [SerializeField] private float radius = 0.5f;
        [SerializeField] private float attackCooldown = 1f;

        public int Attack => attack;
        public float Speed => speed;
        public float Radius => radius;
        public float AttackCooldown => attackCooldown;
    }
}
