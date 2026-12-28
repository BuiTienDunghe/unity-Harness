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

        private static UICoinText m_Singleton;

        public static UICoinText Singleton
        {
            get
            {
                if (m_Singleton == null)
                {
                    m_Singleton = FindObjectOfType<UICoinText>();
                }
                return m_Singleton;
            }
        }

        protected override void Awake ()
        {
            base.Awake ();
            GameManager.OnCoinChanged += UpdateCoinsText;
        }

        protected override void Start()
        {
        }

        private void UpdateCoinsText(int newCoinValue)
        {
            GetComponent<Animator>().SetTrigger("Collect");
            text = string.Format(m_CoinTextFormat, newCoinValue);
        }
    }
}
