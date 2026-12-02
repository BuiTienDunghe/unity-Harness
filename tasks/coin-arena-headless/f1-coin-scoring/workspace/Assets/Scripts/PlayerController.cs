using CoinArena.Core;
using UnityEngine;

namespace CoinArena
{
    public class PlayerController : MonoBehaviour
    {
        [SerializeField] private float speed = 5f;
        [SerializeField] private int attack = 10;
        [SerializeField] private float radius = 0.5f;
        [SerializeField] private float attackRange = 1.5f;
        [SerializeField] private float attackCooldown = 0.5f;
        [SerializeField] private bool useKeyboard = true;

        public float Speed => speed;
        public int Attack => attack;
        public float Radius => radius;
        public float AttackRange => attackRange;
        public float AttackCooldown => attackCooldown;

        /// <summary>Tests drive the player through these instead of the keyboard.</summary>
        public Vector2 MoveInput { get; set; }
        public bool AttackPressed { get; set; }

        public bool UseKeyboard
        {
            get => useKeyboard;
            set => useKeyboard = value;
        }

        private void Update()
        {
            if (!useKeyboard)
            {
                return;
            }

            MoveInput = new Vector2(Input.GetAxisRaw("Horizontal"), Input.GetAxisRaw("Vertical"));
            AttackPressed = Input.GetKey(KeyCode.Space);
        }

        public Vec2 ReadMove() => new Vec2(MoveInput.x, MoveInput.y);
    }
}
