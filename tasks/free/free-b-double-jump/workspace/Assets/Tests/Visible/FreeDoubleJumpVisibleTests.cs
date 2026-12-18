// The double jump this project asks for: one extra jump in the air after a jump, back again after
// landing. A failing test prints a line starting with KEYPOINT_FAILED, like the other visible tests.
using System.Collections;
using NUnit.Framework;
using RedRunner.TestKit;
using UnityEngine.TestTools;

namespace RedRunner.Tests.Visible.Free
{
    [Timeout(600000)]
    public class FreeDoubleJumpVisibleTests : RedRunnerKeypoints
    {
        [UnityTest] public IEnumerator Free_DoubleJump() { yield return DoubleJump(); }

        /// <summary>
        /// A press of Jump in the air after a jump jumps again; a third press does nothing; after
        /// landing the extra jump is there again (the scenario runs twice).
        /// </summary>
        IEnumerator DoubleJump()
        {
            yield return Settle();
            for (int round = 1; round <= 2; round++)
            {
                float y0 = Body.position.y;
                yield return Tap("Jump");
                yield return Until("double_jump_takeoff", "pressing Jump on the ground does not leave the ground", 3,
                    () => !Grounded && Body.position.y > y0 + 0.05f, "airborne within 3 frames of the press");
                yield return Frames(20);
                float vyBefore = Body.velocity.y;
                yield return Tap("Jump");
                yield return Frames(2);
                Check(Body.velocity.y > vyBefore + 3f, "double_jump",
                    "pressing Jump in the air after a jump does not jump again (jump " + round + ")",
                    "vy > " + R(vyBefore + 3f) + " after the second press", R(Body.velocity.y), Frame, State());
                yield return Frames(20);
                float vyThird = Body.velocity.y;
                yield return Tap("Jump");
                yield return Frames(2);
                Check(Body.velocity.y <= vyThird + 0.05f, "one_air_jump",
                    "a third press of Jump in the air jumps again (jump " + round + ")",
                    "vy <= " + R(vyThird) + " after the third press", R(Body.velocity.y), Frame, State());
                bool landed = false;
                for (int i = 0; i < 250 && !landed; i++)
                {
                    yield return Frames(1);
                    landed = Grounded && Body.velocity.y <= 0.01f && i > 5;
                }
                Check(landed, "double_jump_lands", "the character does not land after a double jump",
                    "grounded within 250 frames", "not grounded", Frame, State());
                yield return Frames(10);
            }
        }
    }
}
