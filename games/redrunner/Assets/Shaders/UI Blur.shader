// PLACEHOLDER shader, added when this project became a benchmark base. The original was a GrabPass
// background blur of unknown licence. This replacement keeps the shader name, the property
// and the asset GUID, so Materials/Blur.mat and the menu Image that uses it stay valid. It
// draws nothing: the menu background is simply not blurred. No gameplay code depends on it.
Shader "Unlit/UI_BGBlur"
{
	Properties
	{
		_Size("Size", float) = 1
	}
	SubShader
	{
		Tags { "Queue" = "Transparent" "IgnoreProjector" = "True" "RenderType" = "Transparent" }
		Pass
		{
			ZWrite Off
			ColorMask 0
		}
	}
}
