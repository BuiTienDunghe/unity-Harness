// PLACEHOLDER shader, added when this project became a benchmark base. The original was a GrabPass
// "frosted glass" blur of unknown licence. This replacement keeps the shader name, the
// property and the asset GUID. No material or scene in the project uses this shader. It draws
// nothing.
Shader "Unlit/FrostedGlass"
{
	Properties
	{
		_Radius("Radius", Range(1, 255)) = 1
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
