using System.Collections;
using System.Collections.Generic;
using UnityEngine;

namespace RedRunner.UI
{

	public class UISoundButton : UIButton
	{

		[SerializeField]
		protected Sprite m_UnmutedSprite;
		protected Sprite m_MutedSprite;

		protected override void Awake ()
		{
			m_UnmutedSprite = image.sprite;
			GameManager.OnAudioEnabled += GameManager_OnAudioEnabled;
			base.Awake ();
		}

		public override void OnPointerDown ( UnityEngine.EventSystems.PointerEventData eventData )
		{
			GameManager.Singleton.ToggleAudioEnabled ();
			base.OnPointerDown ( eventData );
		}

		void GameManager_OnAudioEnabled ( bool active )
		{
			image.sprite = active ? m_UnmutedSprite : m_MutedSprite;
		}

	}

}
