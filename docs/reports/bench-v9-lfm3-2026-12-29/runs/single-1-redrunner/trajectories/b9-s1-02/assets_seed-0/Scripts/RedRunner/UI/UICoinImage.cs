using System.Collections;
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.UI;

using RedRunner.Collectables;

namespace RedRunner.UI
{

	public class UICoinImage : Image
	{

		[SerializeField]
		protected ParticleSystem m_ParticleSystem;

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
			GetComponent<Animator> ().SetTrigger ("Collect");
			// Update the HUD coin counter text
			UICoinText coinText = FindObjectOfType<UICoinText>(this.gameObject);
			if (coinText != null)
			{
				coinText.text = "x " + coinValue;
			}
		}

		public virtual void PlayParticleSystem ()
		{
			m_ParticleSystem.Play ();
		}
	}
}