"""unity.line_runs (v7): which lines of the game's scripts ran during the visible tests.

A 4B model reads a method by its name: asked about `Awake` with an inverted singleton check it
describes the check the way it should be, and calls it correct (phase0/runs/v7-review-2026-12-23:
2 of 14 faulty methods recognised when shown alone). What it can use is a fact: "this line never
ran". The Editor can record that itself (UnityEngine.TestTools.Coverage). With the flag on, the
session's Editor starts with line coverage on, and a small Editor script of the harness's own
package (not under Assets/, not visible to the agent) writes, per test, how often each line ran.

This module holds that script and reads what it wrote. Nothing here knows a game. Off by default.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

EDITOR_FLAG = "-enableCodeCoverage"
RECORD = "Library/LeafUnityLines.jsonl"
ASMDEF_NAME = "FrogNano.LeafUnity.Lines"
ASMDEF: dict[str, Any] = {
    "name": ASMDEF_NAME,
    "references": ["UnityEngine.TestRunner", "UnityEditor.TestRunner"],
    "includePlatforms": ["Editor"],
    "overrideReferences": True,
    "precompiledReferences": ["nunit.framework.dll"],
    "autoReferenced": False,
}
SOURCE = """\
using System;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
using System.Text;
using UnityEditor;
using UnityEditor.Compilation;
using UnityEditor.TestTools.TestRunner.Api;
using UnityEngine;
using UnityEngine.TestTools;

namespace FrogNano.LeafUnity
{
    [InitializeOnLoad]
    public static class LineRuns
    {
        const string Record = "Library/LeafUnityLines.jsonl";

        static LineRuns()
        {
            Coverage.enabled = true;
            EditorApplication.update += Sample;
            ScriptableObject.CreateInstance<TestRunnerApi>().RegisterCallbacks(new Recorder());
        }

        // The game clock as the last played frames of the test had it (a test's clean-up can set it back).
        static int s_Frames, s_Stopped, s_StoppedInARow;

        static void Sample()
        {
            if (!EditorApplication.isPlaying) return;
            s_Frames++;
            if (Time.timeScale == 0f) { s_Stopped++; s_StoppedInARow++; } else s_StoppedInARow = 0;
        }

        class Recorder : ICallbacks
        {
            public void RunStarted(ITestAdaptor tests)
            {
                try { File.Delete(Record); Coverage.ResetAll(); } catch (Exception) { }
            }

            public void TestStarted(ITestAdaptor test) { }

            public void TestFinished(ITestResultAdaptor result)
            {
                if (result.HasChildren) return;
                try
                {
                    File.AppendAllText(Record, Row(result) + "\\n");
                    Coverage.ResetAll();
                    s_Frames = s_Stopped = s_StoppedInARow = 0;
                }
                catch (Exception e)
                {
                    try { File.AppendAllText(Record, "{\\"error\\":" + Quote(e.GetType().Name + ": " + e.Message) + "}\\n"); } catch (Exception) { }
                }
            }

            public void RunFinished(ITestResultAdaptor result) { }
        }

        static List<MethodBase> s_Methods;

        static List<MethodBase> Methods()
        {
            if (s_Methods != null) return s_Methods;
            var names = new HashSet<string>();
            foreach (var assembly in CompilationPipeline.GetAssemblies())
                foreach (var file in assembly.sourceFiles)
                    if (file.StartsWith("Assets/") && !file.StartsWith("Assets/Tests/")) { names.Add(assembly.name); break; }
            var all = new List<MethodBase>();
            var closed = new HashSet<Type>();
            const BindingFlags flags = BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.Instance | BindingFlags.Static | BindingFlags.DeclaredOnly;
            foreach (var assembly in AppDomain.CurrentDomain.GetAssemblies())
            {
                if (!names.Contains(assembly.GetName().Name)) continue;
                foreach (var type in assembly.GetTypes())
                {
                    if (type.ContainsGenericParameters) continue;
                    all.AddRange(type.GetMethods(flags));
                    all.AddRange(type.GetConstructors(flags));
                    // A generic class of the game is recorded in the forms the game's fields and base classes use.
                    try
                    {
                        foreach (var field in type.GetFields(flags)) Close(field.FieldType, names, closed);
                        Close(type.BaseType, names, closed);
                    }
                    catch (Exception) { }
                }
            }
            foreach (var type in closed)
            {
                all.AddRange(type.GetMethods(flags));
                all.AddRange(type.GetConstructors(flags));
            }
            all.RemoveAll(m => m.IsAbstract || m.ContainsGenericParameters);
            s_Methods = all;
            return all;
        }

        static void Close(Type type, HashSet<string> names, HashSet<Type> closed)
        {
            for (; type != null; type = type.BaseType)
            {
                if (type.IsArray) { Close(type.GetElementType(), names, closed); return; }
                if (!type.IsGenericType || type.ContainsGenericParameters) continue;
                foreach (var argument in type.GetGenericArguments()) Close(argument, names, closed);
                if (names.Contains(type.Assembly.GetName().Name)) Add(type, closed);
            }
        }

        static void Add(Type type, HashSet<Type> closed)
        {
            if (!closed.Add(type)) return;
            var arguments = type.GetGenericArguments();
            // Lambdas and coroutines live in nested classes that take the same type arguments.
            foreach (var nested in type.GetGenericTypeDefinition().GetNestedTypes(BindingFlags.Public | BindingFlags.NonPublic))
            {
                if (nested.IsEnum || nested.GetGenericArguments().Length != arguments.Length) continue;
                try { Add(nested.MakeGenericType(arguments), closed); } catch (Exception) { }
            }
        }

        // `Game.Box`1[[System.Int32, ...]]+<>c` -> `Game.Box+<>c`: every form of a generic class under one name.
        static string NameOf(Type type)
        {
            if (!type.IsGenericType) return type.FullName;
            return System.Text.RegularExpressions.Regex.Replace(type.GetGenericTypeDefinition().FullName, "`[0-9]+", "");
        }

        static string Row(ITestResultAdaptor result)
        {
            var root = Directory.GetCurrentDirectory().Replace('\\\\', '/').TrimEnd('/') + "/";
            var text = new StringBuilder();
            text.Append("{\\"test\\":").Append(Quote(result.Test.Name)).Append(",\\"passed\\":")
                .Append(result.TestStatus == TestStatus.Passed ? "true" : "false")
                .Append(",\\"frames\\":").Append(s_Frames).Append(",\\"stopped\\":").Append(s_Stopped)
                .Append(",\\"stoppedAtEnd\\":").Append(s_StoppedInARow).Append(",\\"methods\\":[");
            var first = true;
            foreach (var method in Methods())
            {
                CoveredSequencePoint[] points;
                try { points = Coverage.GetSequencePointsFor(method); } catch (Exception) { continue; }
                if (points == null || points.Length == 0) continue;
                var file = (points[0].filename ?? "").Replace('\\\\', '/');
                if (file.StartsWith(root, StringComparison.OrdinalIgnoreCase)) file = file.Substring(root.Length);
                if (!file.StartsWith("Assets/") || file.StartsWith("Assets/Tests/")) continue;
                var type = method.DeclaringType;
                if (!first) text.Append(',');
                first = false;
                text.Append("[").Append(Quote(file)).Append(',').Append(Quote(NameOf(type) + "." + method.Name)).Append(",[");
                for (var i = 0; i < points.Length; i++)
                {
                    if (i > 0) text.Append(',');
                    text.Append(points[i].line).Append(',').Append(points[i].hitCount);
                }
                text.Append("]]");
            }
            return text.Append("]}").ToString();
        }

        static string Quote(string value)
        {
            var text = new StringBuilder("\\"");
            foreach (var c in value ?? "")
            {
                if (c == '"' || c == '\\\\') text.Append('\\\\').Append(c);
                else if (c < ' ') text.Append(' ');
                else text.Append(c);
            }
            return text.Append('"').ToString();
        }
    }
}
"""


def install(boot_package: Path) -> None:
    """Add the recorder to the harness's own Editor package of a session's project copy."""
    folder = boot_package / "Lines"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{ASMDEF_NAME}.asmdef").write_text(json.dumps(ASMDEF, indent=2) + "\n", encoding="utf-8")
    (folder / "LineRuns.cs").write_text(SOURCE, encoding="utf-8", newline="\n")
