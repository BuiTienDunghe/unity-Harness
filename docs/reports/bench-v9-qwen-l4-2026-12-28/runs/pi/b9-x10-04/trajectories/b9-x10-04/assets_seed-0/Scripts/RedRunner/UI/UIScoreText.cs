using System.Collections;
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.UI;

using RedRunner.Utilities;

namespace RedRunner.UI
{

	public class UIScoreText : Text
	{

		protected bool m_Collected = false;

		protected override void Awake ()
		{
			GameManager.OnScoreChanged += GameManager_OnScoreChanged;
			GameManager.OnReset += GameManager_OnReset;
			base.Awake ();
		}

		void GameManager_OnReset ()
		{
			m_Collected = false;
		}

		void GameManager_OnScoreChanged ( float newScore, float highScore, float lastScore )
		{
			text = newScore.ToString ( "F1" ) + "m";
			if ( newScore > highScore && !m_Collected )
			{
				m_Collected = true;
				GetComponent<Animator> ().SetTrigger ( "Collect" );
			}
		}

	}

}