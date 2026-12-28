// Editor bridge used by the harness's Unity backend (harness/backends/unity.py).
// Invoked in batchmode:  Unity -batchmode -nographics -projectPath <ws>
//   -executeMethod CoinArena.HarnessBridge.HarnessAssetOps.Run -harnessCmd <cmd.json> -quit
// The agent cannot edit this folder (the write/edit tools refuse Assets/Editor/Harness).
using System;
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;

namespace CoinArena.HarnessBridge
{
    [Serializable]
    public class AssetCommand
    {
        public string op;
        public string asset;
        public string @object;
        public string component;
        public string field;
        public string value;
        public string target_asset;
        public string target_object;
        public string target_component;
        public string result_path;
    }

    public static class HarnessAssetOps
    {
        public static void Run()
        {
            var args = Environment.GetCommandLineArgs();
            var i = Array.IndexOf(args, "-harnessCmd");
            var cmd = JsonUtility.FromJson<AssetCommand>(File.ReadAllText(args[i + 1]));
            string result;
            var ok = true;
            try
            {
                result = Execute(cmd);
            }
            catch (Exception e)
            {
                ok = false;
                result = e.GetType().Name + ": " + e.Message;
            }

            File.WriteAllText(cmd.result_path, (ok ? "OK " : "ERROR ") + result);
        }

        private static string Execute(AssetCommand c)
        {
            var isScene = c.asset.EndsWith(".unity", StringComparison.Ordinal);
            GameObject root = null;
            if (isScene)
            {
                EditorSceneManager.OpenScene(c.asset, OpenSceneMode.Single);
            }
            else
            {
                root = PrefabUtility.LoadPrefabContents(c.asset);
            }

            try
            {
                var go = FindObject(root, c.@object) ?? throw new ArgumentException($"no GameObject '{c.@object}' in {c.asset}");
                string msg;
                switch (c.op)
                {
                    case "add_component":
                    {
                        var type = FindType(c.component);
                        if (go.GetComponent(type) != null)
                        {
                            return $"'{c.@object}' already has {c.component}; nothing changed";
                        }

                        Undo.AddComponent(go, type);
                        msg = $"added {c.component} to '{c.@object}' in {c.asset}";
                        break;
                    }
                    case "remove_component":
                    {
                        var comp = go.GetComponent(FindType(c.component)) ?? throw new ArgumentException($"'{c.@object}' has no {c.component}");
                        UnityEngine.Object.DestroyImmediate(comp, true);
                        msg = $"removed {c.component} from '{c.@object}' in {c.asset}";
                        break;
                    }
                    case "set_field":
                    case "set_reference":
                    {
                        var comp = go.GetComponent(FindType(c.component)) ?? throw new ArgumentException($"'{c.@object}' has no {c.component}");
                        var so = new SerializedObject(comp);
                        var prop = so.FindProperty(c.field) ?? throw new ArgumentException($"{c.component} has no serialized field '{c.field}'");
                        var old = Describe(prop);
                        if (c.op == "set_field")
                        {
                            SetValue(prop, c.value);
                        }
                        else
                        {
                            prop.objectReferenceValue = LoadTarget(c);
                        }

                        so.ApplyModifiedPropertiesWithoutUndo();
                        msg = $"{c.asset}: {c.@object}.{c.component}.{c.field} {old} -> {Describe(prop)}";
                        break;
                    }
                    default:
                        throw new ArgumentException("unknown op " + c.op);
                }

                if (isScene)
                {
                    EditorSceneManager.SaveScene(EditorSceneManager.GetActiveScene());
                }
                else
                {
                    PrefabUtility.SaveAsPrefabAsset(root, c.asset);
                }

                AssetDatabase.SaveAssets();
                return msg;
            }
            finally
            {
                if (root != null)
                {
                    PrefabUtility.UnloadPrefabContents(root);
                }
            }
        }

        private static GameObject FindObject(GameObject prefabRoot, string name)
        {
            if (prefabRoot != null)
            {
                return prefabRoot.GetComponentsInChildren<Transform>(true).Select(t => t.gameObject).FirstOrDefault(g => g.name == name);
            }

            return UnityEngine.Object.FindObjectsOfType<Transform>(true).Select(t => t.gameObject).FirstOrDefault(g => g.name == name);
        }

        private static Type FindType(string name)
        {
            var t = AppDomain.CurrentDomain.GetAssemblies()
                .SelectMany(a => { try { return a.GetTypes(); } catch { return Type.EmptyTypes; } })
                .FirstOrDefault(x => (x.Name == name || x.FullName == name) && typeof(Component).IsAssignableFrom(x));
            return t ?? throw new ArgumentException("no Component type named " + name);
        }

        private static UnityEngine.Object LoadTarget(AssetCommand c)
        {
            var go = AssetDatabase.LoadAssetAtPath<GameObject>(c.target_asset) ?? throw new ArgumentException("cannot load " + c.target_asset);
            if (!string.IsNullOrEmpty(c.target_component))
            {
                return go.GetComponent(FindType(c.target_component)) ?? throw new ArgumentException($"{c.target_asset} has no {c.target_component}");
            }

            return go;
        }

        private static void SetValue(SerializedProperty p, string v)
        {
            switch (p.propertyType)
            {
                case SerializedPropertyType.Integer: p.intValue = int.Parse(v); break;
                case SerializedPropertyType.Float: p.floatValue = float.Parse(v, System.Globalization.CultureInfo.InvariantCulture); break;
                case SerializedPropertyType.Boolean: p.boolValue = v == "1" || v.Equals("true", StringComparison.OrdinalIgnoreCase); break;
                case SerializedPropertyType.String: p.stringValue = v; break;
                default: throw new ArgumentException($"set_field does not support {p.propertyType}; use set_reference for object fields");
            }
        }

        private static string Describe(SerializedProperty p)
        {
            switch (p.propertyType)
            {
                case SerializedPropertyType.Integer: return p.intValue.ToString();
                case SerializedPropertyType.Float: return p.floatValue.ToString(System.Globalization.CultureInfo.InvariantCulture);
                case SerializedPropertyType.Boolean: return p.boolValue.ToString();
                case SerializedPropertyType.String: return p.stringValue;
                case SerializedPropertyType.ObjectReference: return p.objectReferenceValue == null ? "None" : AssetDatabase.GetAssetPath(p.objectReferenceValue) + ":" + p.objectReferenceValue.name;
                default: return p.propertyType.ToString();
            }
        }
    }
}
