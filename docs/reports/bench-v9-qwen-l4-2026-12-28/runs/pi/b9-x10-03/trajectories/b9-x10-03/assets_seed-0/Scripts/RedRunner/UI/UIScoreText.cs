using System.Collections;
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.UI;

using RedRunner.Utilities;

namespace RedRunner.UI
{

	public class UIScoreText : Text
	{

		protected bool m_Collected;

		protected override void Awake ()
		{
			GameManager.OnScoreChanged += GameManager_OnScoreChanged;
			GameManager.OnReset += GameManager_OnReset;
			base.Awake ();
			text = "0";
			m_Collected = false;
		}

		void GameManager_OnReset ()
		{
			m_Collected = false;
			text = "0";
		}

		void GameManager_OnScoreChanged ( float newScore, float highScore, float lastScore )
		{
			text = newScore.ToLength ();
			if ( newScore > highScore && !m_Collected )
			{
				m_Collected = true;
				GetComponent<Animator> ().SetTrigger ( "Collect" );
				Invoke("ResetNewRecord", 30f);
			}
		}

		private void ResetNewRecord()
		{
			m_Collected = false;
		}

	}

}
