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

		protected bool m_Collected;

		protected override void Awake ()
		{
			base.Awake ();
			text = "0";
			m_Collected = false;
		}

        protected override void Start()
        {
			text = "0";
			m_Collected = false;
        }

        void GameManager_OnScoreChanged (int newCoinValue, int highCoinValue, int lastCoinValue)
		{
			text = string.Format(m_CoinTextFormat, newCoinValue);
			if (newCoinValue > highCoinValue && !m_Collected)
			{
				m_Collected = true;
				Invoke("ResetNewRecord", 30f);
			}
		}

        private void UpdateCoinsText(int newCoinValue)
        {
            GetComponent<Animator>().SetTrigger("Collect");
            text = string.Format(m_CoinTextFormat, newCoinValue);
            if (newCoinValue > 0 && !m_Collected)
            {
                m_Collected = true;
                Invoke("ResetNewRecord", 30f);
            }
        }

		private void ResetNewRecord()
		{
			m_Collected = false;
		}
	}
}
