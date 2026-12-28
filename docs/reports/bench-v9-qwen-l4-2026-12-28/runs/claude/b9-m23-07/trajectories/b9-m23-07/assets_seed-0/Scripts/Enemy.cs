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

        private HealthModel Model { get; set; }

        private void Start()
        {
            Model = GetComponent<Health>().Model;
        }

        private void Update()
        {
            // Enemy chasing logic - move toward player when not touching
            PlayerController player = FindObjectOfType<PlayerController>();
            if (player == null)
            {
                return;
            }

            if (Model != null && !Model.Health.IsDead)
            {
                var toPlayer = player.transform.position - transform.position;
                float distance = toPlayer.magnitude;
                float minDistance = (Model.Radius + player.Radius);

                if (distance > minDistance)
                {
                    transform.position += toPlayer.normalized * (Model.Speed * Time.deltaTime);
                }
            }
        }
    }
}
