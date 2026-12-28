using UnityEngine;

namespace CoinArena
{
    public class Coin : MonoBehaviour
    {
        [SerializeField] private int value = 1;
        [SerializeField] private float radius = 0.3f;

        public int Value => value;
        public float Radius => radius;
        public bool Active { get; set; }
        public bool CoinHidden { get; set; }
    }
}
