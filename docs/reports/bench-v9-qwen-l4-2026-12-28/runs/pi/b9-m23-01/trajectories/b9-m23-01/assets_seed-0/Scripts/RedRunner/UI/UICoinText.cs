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
			GameManager.Singleton.m_Coin.AddEventAndFire(Coin_OnCoinCollected, this);
		}

        protected override void Start()
        {
        }

        private void Coin_OnCoinCollected (int coinValue)
        {
            text = "x " + coinValue;
        }
	}
}
