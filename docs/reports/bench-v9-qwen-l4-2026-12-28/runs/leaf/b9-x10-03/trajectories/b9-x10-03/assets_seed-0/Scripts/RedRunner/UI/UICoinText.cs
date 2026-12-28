using System.Collections;
using System.Collections.Generic;
using UnityEngine;
using RedRunner.Collectables;
using System;

namespace RedRunner.UI
{
    public class UICoinText : UIText
    {
        [SerializeField]
        protected string m_CoinTextFormat = "x {0}";

        protected override void Awake()
        {
            GameManager.OnCoinChanged += GameManager_OnCoinChanged;
            base.Awake();
        }

        protected override void Start()
        {
            UpdateCoinsText(GameManager.Singleton.m_Coin.Value);
        }

        private void GameManager_OnCoinChanged(int newCoinValue)
        {
            UpdateCoinsText(newCoinValue);
        }

        private void UpdateCoinsText(int newCoinValue)
        {
            GetComponent<Animator>().SetTrigger("Collect");
            text = string.Format(m_CoinTextFormat, newCoinValue);
        }
    }
}
