// Dumps the public UnityEngine API of the installed Editor version to JSON, so the
// unity_api tool answers from the exact version used in the experiment, not from memory.
//   Unity -batchmode -nographics -projectPath <ws> -executeMethod CoinArena.HarnessBridge.HarnessApiDump.Run -apiOut <file.json> -quit
using System;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text;
using UnityEngine;

namespace CoinArena.HarnessBridge
{
    public static class HarnessApiDump
    {
        public static void Run()
        {
            var args = Environment.GetCommandLineArgs();
            var outPath = args[Array.IndexOf(args, "-apiOut") + 1];
            var sb = new StringBuilder();
            sb.Append("{\"unity_version\":\"").Append(Application.unityVersion).Append("\",\"types\":{");
            var first = true;
            var asms = AppDomain.CurrentDomain.GetAssemblies().Where(a => a.GetName().Name.StartsWith("UnityEngine"));
            foreach (var t in asms.SelectMany(a => { try { return a.GetExportedTypes(); } catch { return Type.EmptyTypes; } })
                         .Where(t => t.Namespace == "UnityEngine").OrderBy(t => t.Name))
            {
                if (!first) sb.Append(',');
                first = false;
                sb.Append('"').Append(t.Name).Append("\":[");
                var members = t.GetMembers(BindingFlags.Public | BindingFlags.Instance | BindingFlags.Static | BindingFlags.DeclaredOnly)
                    .Where(m => !(m is MethodInfo mi && mi.IsSpecialName))
                    .Select(Sig).Distinct().OrderBy(s => s);
                sb.Append(string.Join(",", members.Select(s => "\"" + s.Replace("\\", "\\\\").Replace("\"", "\\\"") + "\"")));
                sb.Append(']');
            }

            sb.Append("}}");
            File.WriteAllText(outPath, sb.ToString());
        }

        private static string Sig(MemberInfo m)
        {
            switch (m)
            {
                case MethodInfo mi:
                    var gen = mi.IsGenericMethodDefinition ? "<" + string.Join(",", mi.GetGenericArguments().Select(a => a.Name)) + ">" : "";
                    return (mi.IsStatic ? "static " : "") + mi.ReturnType.Name + " " + mi.Name + gen + "(" +
                           string.Join(", ", mi.GetParameters().Select(p => p.ParameterType.Name + " " + p.Name)) + ")";
                case PropertyInfo pi: return pi.PropertyType.Name + " " + pi.Name + " { get; }";
                case FieldInfo fi: return (fi.IsStatic ? "static " : "") + fi.FieldType.Name + " " + fi.Name;
                case ConstructorInfo ci: return "new(" + string.Join(", ", ci.GetParameters().Select(p => p.ParameterType.Name + " " + p.Name)) + ")";
                default: return m.MemberType + " " + m.Name;
            }
        }
    }
}
