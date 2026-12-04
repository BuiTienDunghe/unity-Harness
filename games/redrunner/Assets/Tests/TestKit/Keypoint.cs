using System.Collections.Generic;
using System.Globalization;
using System.Text;
using NUnit.Framework;

namespace RedRunner.TestKit
{
    /// <summary>
    /// Keypoint assertion in the style of GameGen-Verifier: when a gameplay rule is violated,
    /// the test fails with a single machine-readable line the harness turns into a counterexample.
    /// Format: KEYPOINT_FAILED {json}
    /// </summary>
    public static class Keypoint
    {
        public const string Marker = "KEYPOINT_FAILED ";

        public static void Check(
            bool ok,
            string keypoint,
            string violated,
            object expected,
            object actual,
            int tick,
            IDictionary<string, object> state = null,
            IEnumerable<string> rules = null)
        {
            if (ok)
            {
                return;
            }

            Assert.Fail(Format(keypoint, violated, expected, actual, tick, state, rules));
        }

        public static string Format(
            string keypoint,
            string violated,
            object expected,
            object actual,
            int tick,
            IDictionary<string, object> state,
            IEnumerable<string> rules)
        {
            var sb = new StringBuilder();
            sb.Append(Marker).Append('{');
            Field(sb, "keypoint", keypoint).Append(',');
            Field(sb, "violated", violated).Append(',');
            Field(sb, "expected", Str(expected)).Append(',');
            Field(sb, "actual", Str(actual)).Append(',');
            sb.Append("\"tick\":").Append(tick.ToString(CultureInfo.InvariantCulture)).Append(',');
            sb.Append("\"state\":{");
            if (state != null)
            {
                var first = true;
                foreach (var kv in state)
                {
                    if (!first)
                    {
                        sb.Append(',');
                    }

                    first = false;
                    Field(sb, kv.Key, Str(kv.Value));
                }
            }

            sb.Append("},\"rules\":[");
            if (rules != null)
            {
                var first = true;
                foreach (var r in rules)
                {
                    if (!first)
                    {
                        sb.Append(',');
                    }

                    first = false;
                    sb.Append('"').Append(Escape(r)).Append('"');
                }
            }

            sb.Append("]}");
            return sb.ToString();
        }

        private static StringBuilder Field(StringBuilder sb, string key, string value) =>
            sb.Append('"').Append(Escape(key)).Append("\":\"").Append(Escape(value)).Append('"');

        private static string Str(object o) =>
            o == null ? "null" : System.Convert.ToString(o, CultureInfo.InvariantCulture);

        private static string Escape(string s) =>
            (s ?? string.Empty).Replace("\\", "\\\\").Replace("\"", "\\\"").Replace("\n", "\\n").Replace("\r", "");
    }
}
