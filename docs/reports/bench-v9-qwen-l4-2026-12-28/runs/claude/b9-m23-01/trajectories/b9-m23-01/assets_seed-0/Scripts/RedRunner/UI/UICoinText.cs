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

		protected override void Awake ()
		{
			base.Awake ();
		}

        protected override void Start()
        {
            GameManager.Singleton.m_Coin.AddEventAndFire(Coin_OnCoinCollected, this);
        }

        void Coin_OnCoinCollected (int coinValue)
        {
            GetComponent<Animator>().SetTrigger("Collect");
            UpdateCoinsText(coinValue);
        }

        private void UpdateCoinsText(int newCoinValue)
        {
            text = string.Format(m_CoinTextFormat, newCoinValue);
        }
	}
}