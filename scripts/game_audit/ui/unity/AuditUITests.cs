// Reference-free UI audit of a uGUI game (RedRunner). One PlayMode test drives the game into its screen
// states (start, in-game, pause, end), inspects geometry at several resolutions, hit-tests the buttons,
// clicks every button of every state and compares displayed values with the game's own numbers.
// It never asserts: every observation becomes a JSON row in <project>/audit-ui-out/ for the Python side.
// No golden values, no original game: rules only (batchmode notes: docstring of scripts/game_audit/ui/run.py).
using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text;
using System.Text.RegularExpressions;
using NUnit.Framework;
using RedRunner.Characters;
using RedRunner.UI;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.SceneManagement;
using UnityEngine.TestTools;
using UnityEngine.UI;
using UnityStandardAssets.CrossPlatformInput;
using Object = UnityEngine.Object;

namespace RedRunner.Tests.Audit.UI
{
    public class AuditUITests
    {
        const string PlayScene = "Assets/Scenes/Play.unity";
        static readonly int[][] Resolutions = { new[] { 1920, 1080 }, new[] { 1280, 960 }, new[] { 2560, 1080 } };
        static readonly CultureInfo Inv = CultureInfo.InvariantCulture;
        const BindingFlags AnyInst = BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic;

        readonly List<string> rows = new List<string>();
        readonly List<string> edges = new List<string>();
        readonly List<string> meta = new List<string>();
        readonly HashSet<string> seen = new HashSet<string>();
        readonly List<string[]> pendingLogs = new List<string[]>();   // {type, message, stack}
        string curRes = "native";
        string curAction = "";
        string outDir;
        double ratio = -1;        // displayed meters per score unit, calibrated on the HUD
        bool textMetricsOk = true;
        readonly Dictionary<string, int> counts = new Dictionary<string, int>();

        // ------------------------------------------------------------------------------------------
        // json helpers
        sealed class Raw { public string s; public Raw(string s) { this.s = s; } }

        static string Q(string s)
        {
            if (s == null) return "null";
            var sb = new StringBuilder("\"");
            foreach (char c in s)
            {
                switch (c)
                {
                    case '"': sb.Append("\\\""); break;
                    case '\\': sb.Append("\\\\"); break;
                    case '\n': sb.Append("\\n"); break;
                    case '\r': sb.Append("\\r"); break;
                    case '\t': sb.Append("\\t"); break;
                    default:
                        if (c < 0x20) sb.Append("\\u" + ((int)c).ToString("x4")); else sb.Append(c);
                        break;
                }
            }
            return sb.Append('"').ToString();
        }

        static string V(object o)
        {
            if (o == null) return "null";
            if (o is string s) return Q(s);
            if (o is bool b) return b ? "true" : "false";
            if (o is int i) return i.ToString(Inv);
            if (o is float f) return float.IsNaN(f) || float.IsInfinity(f) ? Q(f.ToString(Inv)) : f.ToString("0.###", Inv);
            if (o is double d) return double.IsNaN(d) || double.IsInfinity(d) ? Q(d.ToString(Inv)) : d.ToString("0.###", Inv);
            if (o is Raw r) return r.s;
            if (o is IEnumerable<string> l) return "[" + string.Join(",", l.Select(Q)) + "]";
            return Q(o.ToString());
        }

        static string Obj(params object[] kv)
        {
            var sb = new StringBuilder("{");
            for (int i = 0; i + 1 < kv.Length; i += 2)
            {
                if (i > 0) sb.Append(',');
                sb.Append(Q((string)kv[i])).Append(':').Append(V(kv[i + 1]));
            }
            return sb.Append('}').ToString();
        }

        static string PathOf(Transform t)
        {
            var parts = new List<string>();
            for (var p = t; p != null; p = p.parent) parts.Add(p.name);
            parts.Reverse();
            return string.Join("/", parts);
        }

        void Count(string k) { counts[k] = (counts.TryGetValue(k, out int n) ? n : 0) + 1; }

        void Emit(string detector, string severity, Component c, string field, string message, string state, params object[] ev)
        {
            string path = c != null ? PathOf(c.transform) : null;
            string key = detector + "|" + path + "|" + state + "|" + curRes + "|" + message;
            if (!seen.Add(key)) return;
            var evJson = new Raw(Obj(ev));
            rows.Add(Obj("detector", detector, "severity", severity,
                "object", c != null ? c.gameObject.name : null, "path", path,
                "component", c != null ? c.GetType().Name : null, "field", field,
                "message", message, "state", state, "res", curRes, "evidence", evJson));
        }

        // ------------------------------------------------------------------------------------------
        // log capture: an exception raised while the audit drives the UI is a finding
        void OnLog(string condition, string stack, LogType type)
        {
            if (type == LogType.Exception || type == LogType.Error || type == LogType.Assert)
                pendingLogs.Add(new[] { curAction, condition, stack });
        }

        void DrainLogs(string state)
        {
            foreach (var l in pendingLogs)
            {
                var m = Regex.Match(l[2] ?? "", @"\(at (Assets/[^:)]+\.cs):(\d+)\)");
                string file = m.Success ? m.Groups[1].Value : null;
                int line = m.Success ? int.Parse(m.Groups[2].Value, Inv) : 0;
                string key = "ui.exception|" + file + "|" + line + "|" + l[1];
                if (!seen.Add(key)) continue;
                rows.Add(Obj("detector", "ui.exception_during_action", "severity", "error", "object", null, "path", null,
                    "component", null, "field", null, "message",
                    "An exception is raised while the audit does '" + l[0] + "': " + Trunc(l[1], 120),
                    "state", state, "res", curRes, "file", file, "line", line,
                    "evidence", new Raw(Obj("action", l[0], "log", Trunc(l[1], 300), "stack", Trunc(l[2], 600)))));
            }
            pendingLogs.Clear();
        }

        static string Trunc(string s, int n) { return s == null ? "" : (s.Length <= n ? s : s.Substring(0, n)); }

        void ProbeError(string phase, Exception e)
        {
            rows.Add(Obj("detector", "ui.probe_error", "severity", "info", "object", null, "path", null, "component", null,
                "field", null, "message", "The UI audit stopped in phase '" + phase + "': " + e.GetType().Name,
                "state", phase, "res", curRes, "evidence", new Raw(Obj("exception", Trunc(e.ToString(), 800)))));
        }

        IEnumerator Safe(string phase, IEnumerator inner)
        {
            while (true)
            {
                bool more;
                object cur = null;
                try { more = inner.MoveNext(); if (more) cur = inner.Current; }
                catch (Exception e) { ProbeError(phase, e); yield break; }
                if (!more) yield break;
                if (cur is IEnumerator sub) yield return Safe(phase, sub); else yield return cur;
            }
        }

        static IEnumerator Frames(int n) { for (int i = 0; i < n; i++) yield return null; }

        // ------------------------------------------------------------------------------------------
        // scene and game access
        static readonly UIScreenInfo[] AllScreens = (UIScreenInfo[])Enum.GetValues(typeof(UIScreenInfo));

        static UIScreen Screen_(UIScreenInfo si)
        {
            var um = UIManager.Singleton;
            return um == null ? null : um.GetUIScreen(si);
        }

        static string StateName()
        {
            var open = new List<string>();
            foreach (var si in AllScreens)
            {
                var s = Screen_(si);
                if (s != null && s.IsOpen) open.Add(si.ToString().Replace("_SCREEN", ""));
            }
            return open.Count == 0 ? "NONE" : string.Join("+", open);
        }

        static float ModelFloat(string field)
        {
            var gm = GameManager.Singleton;
            if (gm == null) return float.NaN;
            var f = typeof(GameManager).GetField(field, AnyInst);
            return f == null ? float.NaN : (float)f.GetValue(gm);
        }

        static RedCharacter Char() { return Object.FindObjectOfType<RedCharacter>(); }

        static void Place(Vector2 p)
        {
            var c = Char();
            if (c == null) return;
            var body = c.Rigidbody2D;
            if (body != null) { body.position = p; body.velocity = Vector2.zero; }
            c.transform.position = new Vector3(p.x, p.y, c.transform.position.z);
        }

        string saveDir;

        IEnumerator Boot(int seed, Action<bool> done)
        {
            curAction = "load the Play scene";
            Time.timeScale = 1f;
            UnityEngine.Random.InitState(seed);
            SceneManager.LoadScene(PlayScene, LoadSceneMode.Single);
            bool ok = false;
            for (int f = 0; f < 200; f++)
            {
                yield return null;
                if (GameManager.Singleton == null || UIManager.Singleton == null) continue;
                var s = Screen_(UIScreenInfo.START_SCREEN);
                if (s != null && s.IsOpen) { ok = true; break; }
            }
            if (ok)
            {
                yield return Settle();
            }
            else
            {
                var s = Screen_(UIScreenInfo.START_SCREEN);
                Emit("ui.start_screen_never_opens", "error", s != null ? (Component)s : (Component)(UIManager.Singleton), null,
                    "The start screen does not open within 200 frames after the Play scene loads.", "BOOT",
                    "open_screens", StateName());
            }
            DrainLogs("BOOT");
            done(ok);
        }

        IEnumerator DriveIngame()
        {
            var ig = Screen_(UIScreenInfo.IN_GAME_SCREEN);
            if (ig != null) UIManager.Singleton.OpenScreen(ig);
            GameManager.Singleton.StartGame();
            yield return Settle();
        }

        IEnumerator DrivePause()
        {
            var ps = Screen_(UIScreenInfo.PAUSE_SCREEN);
            if (ps != null) UIManager.Singleton.OpenScreen(ps);
            GameManager.Singleton.StopGame();
            yield return Settle();
        }

        IEnumerator DriveEnd(Action<bool> done)
        {
            curAction = "kill the character";
            var c = Char();
            if (c != null && !c.IsDead.Value) c.Die();
            bool ok = false;
            for (int f = 0; f < 200; f++)
            {
                yield return null;
                var s = Screen_(UIScreenInfo.END_SCREEN);
                if (s != null && s.IsOpen) { ok = true; break; }
            }
            if (ok) yield return Settle();
            else
            {
                var s = Screen_(UIScreenInfo.END_SCREEN);
                Emit("ui.end_screen_never_opens", "error", s != null ? (Component)s : (Component)(UIManager.Singleton), null,
                    "The end screen does not open within 200 frames after the character dies.", "IN_GAME",
                    "open_screens", StateName());
            }
            DrainLogs("END");
            done(ok);
        }

        // ------------------------------------------------------------------------------------------
        // context helpers
        static bool InOpenContext(Component c)
        {
            var scr = c.GetComponentInParent<UIScreen>();
            if (scr != null && !scr.IsOpen) return false;
            return !HiddenByClosedAnimator(c);
        }

        // a window (or screen part) whose Animator has an 'Open' bool that is false is hidden by design
        static bool HiddenByClosedAnimator(Component c)
        {
            for (var t = c.transform; t != null; t = t.parent)
            {
                var a = t.GetComponent<Animator>();
                if (a == null || a.runtimeAnimatorController == null) continue;
                foreach (var p in a.parameters)
                    if (p.type == AnimatorControllerParameterType.Bool && p.name == "Open") { if (!a.GetBool("Open")) return true; break; }
            }
            return false;
        }

        bool fast;   // click phase: do not wait for animations to settle

        static string LayoutKey()
        {
            var sb = new StringBuilder();
            foreach (var g in Object.FindObjectsOfType<Graphic>().OrderBy(x => x.GetInstanceID()))
            {
                if (!InOpenContext(g)) continue;
                var p = g.transform.position;
                sb.Append(g.transform.lossyScale.x.ToString("0.00", Inv)).Append(',').Append(Mathf.Round(p.x / 2f)).Append(',').Append(Mathf.Round(p.y / 2f)).Append(';');
            }
            return sb.ToString();
        }

        // Animators run on unscaled time and batchmode frames are fast, so wait in real time until the layout stops moving.
        IEnumerator Settle()
        {
            if (fast) { yield return Frames(30); yield break; }
            string last = null;
            float t0 = Time.realtimeSinceStartup;
            while (Time.realtimeSinceStartup - t0 < 8f)
            {
                yield return new WaitForSecondsRealtime(0.3f);
                string k = LayoutKey();
                if (k == last && Time.realtimeSinceStartup - t0 > 0.8f) break;
                last = k;
            }
        }

        static float GroupAlpha(Transform t)
        {
            float a = 1f;
            for (var p = t; p != null; p = p.parent)
            {
                var g = p.GetComponent<CanvasGroup>();
                if (g != null && g.enabled) { a *= g.alpha; if (g.ignoreParentGroups) break; }
            }
            return a;
        }

        static bool GroupFlag(Transform t, bool interactable)
        {
            for (var p = t; p != null; p = p.parent)
            {
                var g = p.GetComponent<CanvasGroup>();
                if (g != null && g.enabled)
                {
                    if (interactable ? !g.interactable : !g.blocksRaycasts) return false;
                    if (g.ignoreParentGroups) break;
                }
            }
            return true;
        }

        static Rect ScreenRect(RectTransform rt)
        {
            var c = new Vector3[4];
            rt.GetWorldCorners(c);
            float x0 = c.Min(v => v.x), x1 = c.Max(v => v.x), y0 = c.Min(v => v.y), y1 = c.Max(v => v.y);
            return Rect.MinMaxRect(x0, y0, x1, y1);
        }

        static float Overlap(Rect a, Rect b)
        {
            float w = Mathf.Min(a.xMax, b.xMax) - Mathf.Max(a.xMin, b.xMin);
            float h = Mathf.Min(a.yMax, b.yMax) - Mathf.Max(a.yMin, b.yMin);
            return w <= 0 || h <= 0 ? 0f : w * h;
        }

        static int RuntimeCalls(UnityEngine.Events.UnityEventBase ev)
        {
            try
            {
                var f = typeof(UnityEngine.Events.UnityEventBase).GetField("m_Calls", AnyInst);
                var calls = f.GetValue(ev);
                var rc = calls.GetType().GetField("m_RuntimeCalls", AnyInst);
                return ((System.Collections.IList)rc.GetValue(calls)).Count;
            }
            catch { return -1; }
        }

        // a Selectable subclass that handles pointer events itself (e.g. toggles audio on pointer down)
        // has behaviour without an onClick listener
        static bool CustomHandlers(Type t)
        {
            foreach (string name in new[] { "OnPointerDown", "OnPointerClick", "OnSubmit" })
            {
                int depth = 0;
                for (var x = t; x != null && x != typeof(object); x = x.BaseType)
                {
                    if (x == typeof(Button) || x == typeof(Selectable)) break;
                    if (x.GetMethod(name, BindingFlags.DeclaredOnly | AnyInst) != null) depth++;
                }
                // a first override of OnPointerDown only plays a sound (UIButton); a second one has its own logic
                if (name == "OnPointerDown" ? depth >= 2 : depth >= 1) return true;
            }
            return false;
        }

        // ------------------------------------------------------------------------------------------
        // canvas emulation of a resolution (batchmode has no real window to resize)
        sealed class CanvasSave
        {
            public Canvas c; public RenderMode mode; public Camera cam; public CanvasScaler scaler; public bool scalerOn;
            public Vector2 pivot, aMin, aMax, sd; public Vector3 ls, pos; public Quaternion rot;
        }

        static float ScaleFor(CanvasScaler s, int w, int h)
        {
            if (s == null) return 1f;
            switch (s.uiScaleMode)
            {
                case CanvasScaler.ScaleMode.ConstantPixelSize: return s.scaleFactor;
                case CanvasScaler.ScaleMode.ScaleWithScreenSize:
                    var r = s.referenceResolution;
                    switch (s.screenMatchMode)
                    {
                        case CanvasScaler.ScreenMatchMode.MatchWidthOrHeight:
                            float lw = Mathf.Log(w / r.x, 2f), lh = Mathf.Log(h / r.y, 2f);
                            return Mathf.Pow(2f, Mathf.Lerp(lw, lh, s.matchWidthOrHeight));
                        case CanvasScaler.ScreenMatchMode.Expand: return Mathf.Min(w / r.x, h / r.y);
                        default: return Mathf.Max(w / r.x, h / r.y);
                    }
                default: return 1f;
            }
        }

        static List<CanvasSave> ApplyResolution(int w, int h)
        {
            var saved = new List<CanvasSave>();
            foreach (var c in Object.FindObjectsOfType<Canvas>())
            {
                if (c.transform.parent != null && c.transform.parent.GetComponentInParent<Canvas>() != null) continue;
                if (c.renderMode == RenderMode.WorldSpace) continue;
                var rt = (RectTransform)c.transform;
                var sc = c.GetComponent<CanvasScaler>();
                var sv = new CanvasSave
                {
                    c = c, mode = c.renderMode, cam = c.worldCamera, scaler = sc, scalerOn = sc != null && sc.enabled,
                    pivot = rt.pivot, aMin = rt.anchorMin, aMax = rt.anchorMax, sd = rt.sizeDelta, ls = rt.localScale,
                    pos = rt.position, rot = rt.rotation
                };
                saved.Add(sv);
                float s = ScaleFor(sc, w, h);
                if (sc != null) sc.enabled = false;
                c.renderMode = RenderMode.WorldSpace;
                rt.anchorMin = Vector2.zero; rt.anchorMax = Vector2.zero; rt.pivot = Vector2.zero;
                rt.sizeDelta = new Vector2(w / s, h / s);
                rt.localScale = Vector3.one * s;
                rt.rotation = Quaternion.identity;
                rt.position = Vector3.zero;
            }
            Canvas.ForceUpdateCanvases();
            var groups = Object.FindObjectsOfType<LayoutGroup>().OrderByDescending(g => Depth(g.transform)).ToList();
            foreach (var g in groups) LayoutRebuilder.ForceRebuildLayoutImmediate((RectTransform)g.transform);
            Canvas.ForceUpdateCanvases();
            return saved;
        }

        static int Depth(Transform t) { int d = 0; for (var p = t; p != null; p = p.parent) d++; return d; }

        static void RestoreResolution(List<CanvasSave> saved)
        {
            foreach (var sv in saved)
            {
                if (sv.c == null) continue;
                sv.c.renderMode = sv.mode;
                if (sv.mode == RenderMode.ScreenSpaceCamera) sv.c.worldCamera = sv.cam;
                if (sv.scaler != null) sv.scaler.enabled = sv.scalerOn;
                var rt = (RectTransform)sv.c.transform;
                if (sv.mode == RenderMode.ScreenSpaceCamera || sv.mode == RenderMode.ScreenSpaceOverlay)
                {
                    // driven by the canvas again; nothing to restore by hand
                }
            }
            Canvas.ForceUpdateCanvases();
        }

        // ------------------------------------------------------------------------------------------
        // check 1: geometry of everything visible in the current state
        void Geometry(string state)
        {
            foreach (var res in Resolutions)
            {
                curRes = res[0] + "x" + res[1];
                var saved = ApplyResolution(res[0], res[1]);
                try { GeometryAt(state, res[0], res[1]); }
                finally { RestoreResolution(saved); }
            }
            curRes = "native";
        }

        void GeometryAt(string state, int w, int h)
        {
            var screen = new Rect(0, 0, w, h);
            var buttons = new List<(Selectable s, Rect r)>();
            foreach (var sel in Object.FindObjectsOfType<Selectable>())
            {
                if (!sel.enabled || !InOpenContext(sel)) continue;
                var rt = sel.transform as RectTransform;
                if (rt == null) continue;
                Count("selectables_checked");
                var r = ScreenRect(rt);
                if (Environment.GetEnvironmentVariable("AUDIT_UI_DEBUG") == "1")
                {
                    string zero = null;
                    for (var q = rt.transform; q != null; q = q.parent) if (q.localScale.x == 0f || q.localScale.y == 0f) { zero = PathOf(q); break; }
                    meta.Add(Obj("dbg", PathOf(sel.transform), "state", state, "res", curRes, "x", r.x, "y", r.y, "w", r.width, "h", r.height,
                        "lossy", rt.lossyScale.x, "zeroScaleAt", zero, "anchored", rt.anchoredPosition.ToString(), "size", rt.rect.size.ToString()));
                }
                float area = r.width * r.height;
                string who = sel.gameObject.name;
                if (r.width <= 0.5f || r.height <= 0.5f || rt.lossyScale.x == 0f || rt.lossyScale.y == 0f)
                {
                    Emit("ui.zero_size", "error", sel, "m_SizeDelta",
                        who + " on the " + state + " screen has zero width or height (" + Mathf.RoundToInt(r.width) + "x" + Mathf.RoundToInt(r.height) + " px).",
                        state, "w_px", r.width, "h_px", r.height, "scale", rt.lossyScale.x);
                    continue;
                }
                float inside = Overlap(r, screen) / area;
                if (inside < 0.001f)
                    Emit("ui.offscreen", "error", sel, "m_AnchoredPosition",
                        who + " on the " + state + " screen is completely outside the screen at " + w + "x" + h + ".",
                        state, "rect", new Raw(Obj("x", r.x, "y", r.y, "w", r.width, "h", r.height)), "inside", inside);
                else if (inside < 0.95f)
                    Emit("ui.offscreen", "warning", sel, "m_AnchoredPosition",
                        who + " on the " + state + " screen is partly outside the screen at " + w + "x" + h + " (" + Mathf.RoundToInt(inside * 100) + "% visible).",
                        state, "rect", new Raw(Obj("x", r.x, "y", r.y, "w", r.width, "h", r.height)), "inside", inside);
                if (sel.interactable && !GroupFlag(sel.transform, true))
                    Emit("ui.group_not_interactable", "error", sel, "m_Interactable",
                        who + " is on the open " + state + " screen but a CanvasGroup above it is not interactable.", state);
                if (!GroupFlag(sel.transform, false))
                    Emit("ui.group_blocks_raycasts", "error", sel, "m_BlocksRaycasts",
                        who + " is on the open " + state + " screen but a CanvasGroup above it blocks no raycasts.", state);
                if (!sel.interactable)
                    Emit("ui.not_interactable", "warning", sel, "m_Interactable",
                        who + " is switched off (interactable is false) on the open " + state + " screen.", state);
                float alpha = GroupAlpha(sel.transform);
                if (alpha < 0.01f)
                    Emit("ui.invisible_interactable", "warning", sel, "m_Alpha",
                        who + " on the " + state + " screen is fully transparent (CanvasGroup alpha 0) but can be clicked.", state, "alpha", alpha);
                if (sel.interactable && alpha >= 0.01f && inside > 0.2f) buttons.Add((sel, r));
            }
            for (int i = 0; i < buttons.Count; i++)
                for (int j = i + 1; j < buttons.Count; j++)
                {
                    var a = buttons[i]; var b = buttons[j];
                    if (a.s.transform.IsChildOf(b.s.transform) || b.s.transform.IsChildOf(a.s.transform)) continue;
                    float ov = Overlap(a.r, b.r);
                    float small = Mathf.Min(a.r.width * a.r.height, b.r.width * b.r.height);
                    if (small > 0 && ov / small > 0.25f)
                        Emit("ui.overlap", "warning", a.s, "m_AnchoredPosition",
                            a.s.gameObject.name + " overlaps " + b.s.gameObject.name + " by " + Mathf.RoundToInt(100 * ov / small) + "% on the " + state + " screen at " + w + "x" + h + ".",
                            state, "other", PathOf(b.s.transform), "overlap", ov / small);
                }

            var siblingHasSprite = new Dictionary<Transform, bool>();
            foreach (var g in Object.FindObjectsOfType<Graphic>())
            {
                if (!g.enabled || !InOpenContext(g)) continue;
                Count("graphics_checked");
                var rt = g.rectTransform;
                var r = ScreenRect(rt);
                string who = g.gameObject.name;
                var text = g as Text;
                if (text != null)
                {
                    if (!string.IsNullOrEmpty(text.text))
                    {
                        if (text.font == null)
                            Emit("ui.missing_font", "error", text, "m_FontData.m_Font",
                                "Text " + who + " on the " + state + " screen has no font, so \"" + Trunc(text.text, 20) + "\" is not drawn.", state);
                        else TextChecks(text, state, r, screen, w, h);
                    }
                }
                else
                {
                    var img = g as Image;
                    if (img != null && img.sprite == null && img.overrideSprite == null && img.color.a > 0.01f && GroupAlpha(img.transform) > 0.01f
                        && img.transform.parent != null)
                    {
                        var parent = img.transform.parent;
                        if (!siblingHasSprite.TryGetValue(parent, out bool any))
                        {
                            any = false;
                            foreach (var other in parent.GetComponentsInChildren<Image>(false))
                                if (other != img && other.sprite != null && other.transform.parent == parent) { any = true; break; }
                            siblingHasSprite[parent] = any;
                        }
                        if (any)
                            Emit("ui.missing_sprite", "info", img, "m_Sprite",
                                "Image " + who + " on the " + state + " screen has no sprite while its siblings have one.", state);
                    }
                }
                TmpChecks(g, state);
            }
        }

        void TextChecks(Text t, string state, Rect sr, Rect screen, int w, int h)
        {
            var rect = t.rectTransform.rect;
            string who = t.gameObject.name;
            if (rect.width <= 0.5f || rect.height <= 0.5f)
            {
                if (GroupAlpha(t.transform) > 0.01f)
                    Emit("ui.zero_size", "warning", t, "m_SizeDelta",
                        "Text " + who + " (\"" + Trunc(t.text, 20) + "\") on the " + state + " screen has a zero-size box.", state);
                return;
            }
            if (GroupAlpha(t.transform) > 0.01f && Overlap(sr, screen) < 0.001f * sr.width * sr.height)
                Emit("ui.text_offscreen", "warning", t, "m_AnchoredPosition",
                    "Text " + who + " (\"" + Trunc(t.text, 20) + "\") on the " + state + " screen is outside the screen at " + w + "x" + h + ".", state);
            if (t.resizeTextForBestFit) return;
            try
            {
                var gen = t.cachedTextGeneratorForLayout;
                float ppu = t.pixelsPerUnit;
                float ph = gen.GetPreferredHeight(t.text, t.GetGenerationSettings(new Vector2(rect.width, 0f))) / ppu;
                float pw = gen.GetPreferredWidth(t.text, t.GetGenerationSettings(Vector2.zero)) / ppu;
                if (Environment.GetEnvironmentVariable("AUDIT_UI_DEBUG") == "1" && curRes == "1920x1080")
                    meta.Add(Obj("dbgtext", PathOf(t.transform), "state", state, "ph", ph, "pw", pw, "boxw", rect.width, "boxh", rect.height,
                        "hov", t.horizontalOverflow.ToString(), "best", t.resizeTextForBestFit, "len", t.text.Length, "ppu", ppu));
                if (ph <= 0f && pw <= 0f) { textMetricsOk = false; return; }
                if (t.horizontalOverflow == HorizontalWrapMode.Wrap && ph > rect.height * 1.05f + 1f)
                    Emit("ui.text_overflow", "warning", t, "m_Text",
                        "Text " + who + " (\"" + Trunc(t.text, 20) + "\") needs " + Mathf.RoundToInt(ph) + " px of height but its box is " + Mathf.RoundToInt(rect.height) + " px, so it is " +
                        (t.verticalOverflow == VerticalWrapMode.Truncate ? "cut off" : "overflowing") + " on the " + state + " screen.",
                        state, "preferred_h", ph, "box_h", rect.height, "font_size", t.fontSize);
                else if (t.horizontalOverflow == HorizontalWrapMode.Overflow && pw > rect.width * 1.05f + 1f)
                    Emit("ui.text_overflow", "warning", t, "m_Text",
                        "Text " + who + " (\"" + Trunc(t.text, 20) + "\") is " + Mathf.RoundToInt(pw) + " px wide but its box is " + Mathf.RoundToInt(rect.width) + " px on the " + state + " screen.",
                        state, "preferred_w", pw, "box_w", rect.width, "font_size", t.fontSize);
            }
            catch (Exception) { textMetricsOk = false; }
        }

        void TmpChecks(Graphic g, string state)
        {
            var type = g.GetType();
            if (type.Name != "TextMeshProUGUI") return;
            try
            {
                type.GetMethod("ForceMeshUpdate", new Type[0])?.Invoke(g, null);
                bool over = (bool)type.GetProperty("isTextOverflowing").GetValue(g);
                bool trunc = (bool)type.GetProperty("isTextTruncated").GetValue(g);
                if (over || trunc)
                    Emit("ui.text_overflow", "warning", g, "m_text", "TMP text " + g.gameObject.name + " on the " + state + " screen is " + (trunc ? "truncated" : "overflowing") + ".", state);
            }
            catch (Exception) { }
        }

        // ------------------------------------------------------------------------------------------
        // check 2a: hit testing at the native screen
        void RaycastChecks(string state)
        {
            curRes = "native";
            var es = EventSystem.current;
            if (es == null)
            {
                var any = Object.FindObjectsOfType<Selectable>().FirstOrDefault(s => InOpenContext(s));
                if (any != null)
                    Emit("ui.no_event_system", "error", any, null, "The scene has buttons but no active EventSystem, so no click can reach them.", state);
                return;
            }
            meta.Add(Obj("screen_w", UnityEngine.Screen.width, "screen_h", UnityEngine.Screen.height, "state", state));
            foreach (var sel in Object.FindObjectsOfType<Selectable>())
            {
                if (!sel.enabled || !sel.interactable || !InOpenContext(sel)) continue;
                var rt = sel.transform as RectTransform;
                if (rt == null || GroupAlpha(sel.transform) < 0.01f) continue;
                var canvas = sel.GetComponentInParent<Canvas>();
                if (canvas == null) continue;
                var root = canvas.rootCanvas;
                var cam = root.renderMode == RenderMode.ScreenSpaceOverlay ? null : root.worldCamera;
                var corners = new Vector3[4];
                rt.GetWorldCorners(corners);
                Vector3 centre = (corners[0] + corners[2]) * 0.5f;
                Vector2 sp = RectTransformUtility.WorldToScreenPoint(cam, centre);
                if (sp.x < 0 || sp.y < 0 || sp.x > UnityEngine.Screen.width || sp.y > UnityEngine.Screen.height) { Count("raycast_skipped_offscreen"); continue; }
                var ped = new PointerEventData(es) { position = sp };
                var results = new List<RaycastResult>();
                es.RaycastAll(ped, results);
                Count("raycast_checked");
                var top = results.FirstOrDefault(r => r.gameObject != null);
                if (top.gameObject == null)
                    Emit("ui.not_hittable", "error", sel, "m_RaycastTarget",
                        sel.gameObject.name + " on the " + state + " screen cannot be hit: nothing under its centre accepts a pointer.", state);
                else if (!top.gameObject.transform.IsChildOf(sel.transform))
                    Emit("ui.raycast_blocked", "error", sel, "m_RaycastTarget",
                        sel.gameObject.name + " on the " + state + " screen is covered at its centre by " + top.gameObject.name + ", so a click does not reach it.",
                        state, "blocker", PathOf(top.gameObject.transform));
            }
            DrainLogs(state);
        }

        // ------------------------------------------------------------------------------------------
        // check 2b: listeners, canvases (static to the scene)
        void SceneScan(string state)
        {
            curRes = "native";
            foreach (var b in Object.FindObjectsOfType<Button>(true))
            {
                var ev = b.onClick;
                int pers = ev.GetPersistentEventCount();
                int live = 0;
                for (int i = 0; i < pers; i++)
                {
                    if (ev.GetPersistentListenerState(i) == UnityEngine.Events.UnityEventCallState.Off) continue;
                    var tgt = ev.GetPersistentTarget(i);
                    string m = ev.GetPersistentMethodName(i);
                    if (tgt == null)
                    {
                        Emit("ui.listener_target_missing", "error", b, "m_OnClick",
                            "Button " + b.name + " has an onClick entry whose target object is missing.", state, "method", m);
                        continue;
                    }
                    if (string.IsNullOrEmpty(m) || !tgt.GetType().GetMethods(AnyInst | BindingFlags.Static).Any(x => x.Name == m))
                    {
                        Emit("ui.listener_method_missing", "error", b, "m_OnClick",
                            "Button " + b.name + " calls " + tgt.GetType().Name + "." + m + " but that method does not exist.", state, "method", m);
                        continue;
                    }
                    live++;
                }
                int rt = RuntimeCalls(ev);
                if (rt < 0) continue;
                if (live + rt == 0 && !CustomHandlers(b.GetType()))
                    Emit("ui.button_no_listener", b.gameObject.activeInHierarchy ? "warning" : "info", b, "m_OnClick",
                        "Button " + b.name + " has no onClick action at all (no inspector entry and no code listener).", state,
                        "active", b.gameObject.activeInHierarchy, "type", b.GetType().Name);
            }
            foreach (var c in Object.FindObjectsOfType<Canvas>())
            {
                if (!c.isRootCanvas) continue;
                bool hasSel = c.GetComponentsInChildren<Selectable>(true).Length > 0;
                if (hasSel && c.GetComponent<GraphicRaycaster>() == null)
                    Emit("ui.canvas_no_raycaster", "error", c, null, "Canvas " + c.name + " holds buttons but has no GraphicRaycaster, so they cannot be clicked.", state);
                if (c.renderMode == RenderMode.ScreenSpaceCamera && c.worldCamera == null)
                    Emit("ui.canvas_no_camera", "warning", c, "m_Camera", "Canvas " + c.name + " is Screen Space - Camera but has no camera.", state);
            }
            DrainLogs(state);
        }

        // ------------------------------------------------------------------------------------------
        // check 3: displayed value vs the game's own number
        static bool ParseMeters(string text, out double meters)
        {
            meters = 0;
            var m = Regex.Match(text ?? "", @"(-?\d+(?:[.,]\d+)?)\s*(km|m)?");
            if (!m.Success) return false;
            if (!double.TryParse(m.Groups[1].Value.Replace(',', '.'), NumberStyles.Float, Inv, out meters)) return false;
            if (m.Groups[2].Value == "km") meters *= 1000.0;
            return true;
        }

        static bool ParseInt(string text, out int value)
        {
            value = 0;
            var m = Regex.Match(text ?? "", @"-?\d+");
            return m.Success && int.TryParse(m.Value, NumberStyles.Integer, Inv, out value);
        }

        IEnumerator ScoreAndCoinChecks(string state)
        {
            curRes = "native";
            curAction = "run right and read the score text";
            var gm = GameManager.Singleton;
            var scoreTexts = Object.FindObjectsOfType<UIScoreText>(true);
            var samples = new Dictionary<UIScoreText, List<(float score, string text)>>();
            foreach (var t in scoreTexts) samples[t] = new List<(float, string)>();
            var ch0 = Char();
            float x0 = ch0 != null ? ch0.transform.position.x : 0f;
            foreach (float dx in new[] { 20f, 150f, 600f, 3000f, 11000f })
            {
                Place(new Vector2(x0 + dx, 60f));
                yield return Frames(3);
                float sc = ModelFloat("m_Score");
                foreach (var t in scoreTexts) samples[t].Add((sc, t.text));
            }
            DrainLogs(state);
            foreach (var t in scoreTexts)
            {
                var list = samples[t];
                float maxScore = list.Count == 0 ? 0 : list.Max(s => s.score);
                if (maxScore < 10f) { Count("score_run_too_short"); continue; }
                var ratios = new List<double>();
                foreach (var s in list)
                    if (s.score > 10f && ParseMeters(s.text, out double v)) ratios.Add(v / s.score);
                if (ratios.Count == 0)
                {
                    Emit("ui.score_not_updating", "error", t, "m_Text",
                        "Score text " + t.name + " still shows \"" + list.Last().text + "\" although the game score grew to " + Mathf.RoundToInt(maxScore) + ".", state,
                        "texts", list.Select(s => s.text).Distinct().Take(6).ToList());
                    continue;
                }
                ratios.Sort();
                double r = ratios[ratios.Count / 2];
                if (t.gameObject.activeInHierarchy && ratio < 0) ratio = r;
                if (r <= 0)
                    Emit("ui.score_mismatch", "error", t, "m_Text", "Score text " + t.name + " does not grow with the game score.", state, "ratio", r);
                foreach (var s in list)
                {
                    if (!ParseMeters(s.text, out double v)) { Emit("ui.score_mismatch", "error", t, "m_Text", "Score text " + t.name + " shows \"" + s.text + "\", which is not a distance.", state); break; }
                    double expect = r * s.score;
                    if (Math.Abs(v - expect) > Math.Max(1.0, 0.03 * expect))
                    {
                        Emit("ui.score_mismatch", "error", t, "m_Text",
                            "Score text " + t.name + " shows \"" + s.text + "\" but the game score " + Mathf.RoundToInt(s.score) + " implies about " + expect.ToString("0", Inv) + " m.", state,
                            "text", s.text, "score", s.score, "ratio", r);
                        break;
                    }
                }
            }
            // coins
            curAction = "change the coin count";
            var coinTexts = Object.FindObjectsOfType<UICoinText>(true);
            foreach (int k in new[] { 3, 12 })
            {
                gm.m_Coin.Value = k;
                yield return Frames(3);
                foreach (var t in coinTexts)
                {
                    if (!ParseInt(t.text, out int shown) || shown != k)
                        Emit("ui.coin_mismatch", "error", t, "m_Text",
                            "Coin text " + t.name + " shows \"" + t.text + "\" but the game has " + k + " coins.", state, "text", t.text, "coins", k);
                }
            }
            // a real pickup: put the character on a coin that the terrain spawned
            curAction = "pick up a coin";
            var coin = Object.FindObjectsOfType<RedRunner.Collectables.Coin>().FirstOrDefault();
            if (coin != null)
            {
                int before = gm.m_Coin.Value;
                Place(coin.transform.position);
                yield return Frames(8);
                if (gm.m_Coin.Value == before)
                {
                    var ch = Char();
                    var clone = Object.Instantiate(coin.gameObject, ch.transform.position + new Vector3(0f, 0.3f, 0f), Quaternion.identity);
                    clone.SetActive(true);
                    yield return Frames(8);
                }
                int after = gm.m_Coin.Value;
                foreach (var t in coinTexts)
                    if (!ParseInt(t.text, out int shown) || shown != after)
                        Emit("ui.coin_mismatch", "error", t, "m_Text",
                            "Coin text " + t.name + " shows \"" + t.text + "\" after a pickup but the game has " + after + " coins.", state,
                            "text", t.text, "coins", after, "before", before);
                meta.Add(Obj("coin_pickup_delta", after - before));
            }
            DrainLogs(state);
        }

        void EndScreenValueChecks(string state)
        {
            curRes = "native";
            if (ratio <= 0) return;
            float last = ModelFloat("m_LastScore"), high = ModelFloat("m_HighScore");
            foreach (var t in Object.FindObjectsOfType<UILastScoreText>(true))
                CompareScore(t, t.text, last, state, "last score");
            foreach (var t in Object.FindObjectsOfType<UIHighScoreText>(true))
                CompareScore(t, t.text, high, state, "high score");
            if (!float.IsNaN(last) && !float.IsNaN(high) && high + 0.01f < last)
                Emit("ui.high_score_below_last", "error", GameManager.Singleton, null,
                    "The game's high score (" + Mathf.RoundToInt(high) + ") is lower than the score just reached (" + Mathf.RoundToInt(last) + ").", state);
            foreach (var t in Object.FindObjectsOfType<UIScoreText>())
                CompareScore(t, t.text, ModelFloat("m_Score"), state, "score");
        }

        void CompareScore(Text t, string text, float model, string state, string what)
        {
            if (float.IsNaN(model) || model < 2f) return;
            if (!ParseMeters(text, out double v) || Math.Abs(v - ratio * model) > Math.Max(1.0, 0.03 * ratio * model))
                Emit("ui.score_mismatch", "error", t, "m_Text",
                    "Text " + t.name + " shows \"" + text + "\" for the " + what + " but the game says about " + (ratio * model).ToString("0", Inv) + " m.", state,
                    "text", text, "model", model, "ratio", ratio);
        }

        // ------------------------------------------------------------------------------------------
        // check 4: click everything, record the screen graph
        static Dictionary<string, string> Sig()
        {
            var d = new Dictionary<string, string>();
            foreach (var si in AllScreens) { var s = Screen_(si); d["screen:" + si] = s == null ? "missing" : s.IsOpen.ToString(); }
            d["timeScale"] = Time.timeScale.ToString("0.###", Inv);
            var gm = GameManager.Singleton;
            if (gm != null)
            {
                d["running"] = gm.gameRunning.ToString(); d["started"] = gm.gameStarted.ToString();
                d["audio"] = gm.audioEnabled.ToString(); d["coin"] = gm.m_Coin.Value.ToString(Inv);
                d["score"] = Mathf.Round(ModelFloat("m_Score")).ToString(Inv); d["gm_id"] = gm.GetInstanceID().ToString(Inv);
            }
            d["volume"] = AudioListener.volume.ToString("0.##", Inv);
            var ch = Char();
            d["dead"] = (ch != null && ch.IsDead.Value).ToString();
            d["rects"] = Object.FindObjectsOfType<RectTransform>().Length.ToString(Inv);
            foreach (var a in Object.FindObjectsOfType<Animator>())
            {
                if (a.runtimeAnimatorController == null || a.GetComponentInParent<Canvas>() == null) continue;
                foreach (var p in a.parameters)
                    if (p.type == AnimatorControllerParameterType.Bool) d["anim:" + PathOf(a.transform) + ":" + p.name] = a.GetBool(p.name).ToString();
            }
            foreach (var g in Object.FindObjectsOfType<CanvasGroup>())
                d["cg:" + PathOf(g.transform)] = g.interactable + "/" + g.blocksRaycasts;
            return d;
        }

        static List<string> Diff(Dictionary<string, string> a, Dictionary<string, string> b)
        {
            var keys = new HashSet<string>(a.Keys); keys.UnionWith(b.Keys);
            var r = new List<string>();
            foreach (var k in keys)
            {
                a.TryGetValue(k, out string x); b.TryGetValue(k, out string y);
                if (x != y) r.Add(k);
            }
            return r;
        }

        static bool SkipClick(Button b)
        {
            string n = b.name.ToLowerInvariant();
            if (n.Contains("share") || n.Contains("facebook") || n.Contains("twitter") || n.Contains("url") || n.Contains("link")) return true;
            var ev = b.onClick;
            for (int i = 0; i < ev.GetPersistentEventCount(); i++)
            {
                string m = (ev.GetPersistentMethodName(i) ?? "").ToLowerInvariant();
                if (m.Contains("share") || m.Contains("openurl")) return true;
            }
            return false;
        }

        static bool ExitLike(Button b)
        {
            string n = b.name.ToLowerInvariant();
            if (n.Contains("exit") || n.Contains("quit")) return true;
            var ev = b.onClick;
            for (int i = 0; i < ev.GetPersistentEventCount(); i++)
            {
                string m = (ev.GetPersistentMethodName(i) ?? "").ToLowerInvariant();
                if (m.Contains("exit") || m.Contains("quit")) return true;
            }
            return false;
        }

        static List<string> ClickableButtons()
        {
            var list = new List<string>();
            foreach (var b in Object.FindObjectsOfType<Button>())
            {
                if (!b.enabled || !InOpenContext(b)) continue;
                list.Add(PathOf(b.transform));
            }
            list.Sort(StringComparer.Ordinal);
            return list;
        }

        static Button FindButton(string path)
        {
            foreach (var b in Object.FindObjectsOfType<Button>())
                if (PathOf(b.transform) == path) return b;
            return null;
        }

        static IEnumerator ClickSequence(Button b)
        {
            var es = EventSystem.current;
            if (es == null) { b.onClick.Invoke(); yield break; }
            var rt = (RectTransform)b.transform;
            var corners = new Vector3[4]; rt.GetWorldCorners(corners);
            var canvas = b.GetComponentInParent<Canvas>();
            Camera cam = canvas != null && canvas.rootCanvas.renderMode != RenderMode.ScreenSpaceOverlay ? canvas.rootCanvas.worldCamera : null;
            var ped = new PointerEventData(es)
            {
                button = PointerEventData.InputButton.Left,
                position = RectTransformUtility.WorldToScreenPoint(cam, (corners[0] + corners[2]) * 0.5f),
                clickCount = 1
            };
            ped.pointerPress = b.gameObject; ped.rawPointerPress = b.gameObject; ped.pointerEnter = b.gameObject;
            ExecuteEvents.Execute(b.gameObject, ped, ExecuteEvents.pointerEnterHandler);
            ExecuteEvents.Execute(b.gameObject, ped, ExecuteEvents.pointerDownHandler);
            yield return null;
            ExecuteEvents.Execute(b.gameObject, ped, ExecuteEvents.pointerUpHandler);
            ExecuteEvents.Execute(b.gameObject, ped, ExecuteEvents.pointerClickHandler);
        }

        IEnumerator DriveTo(string state, Action<bool> done)
        {
            bool ok = false;
            yield return Boot(3, v => ok = v);
            if (!ok) { done(false); yield break; }
            if (state == "START") { done(true); yield break; }
            if (state == "IN_GAME") { yield return DriveIngame(); done(true); yield break; }
            if (state == "PAUSE") { yield return DriveIngame(); yield return DrivePause(); done(true); yield break; }
            if (state == "END") { bool e = false; yield return DriveIngame(); yield return DriveEnd(v => e = v); done(e); yield break; }
            done(false);
        }

        IEnumerator ClickAll(string state, List<string> buttonPaths)
        {
            foreach (string path in buttonPaths)
            {
                bool ok = false;
                yield return DriveTo(state, v => ok = v);
                if (!ok) continue;
                var b = FindButton(path);
                if (b == null) { Count("button_vanished"); continue; }
                string from = StateName();
                string label = b.name + " (" + state + ")";
                if (SkipClick(b))
                {
                    edges.Add(Obj("from", from, "to", from, "button", path, "name", b.name, "skipped", "opens a web page", "changed", new Raw("[]")));
                    continue;
                }
                bool interactable = b.IsInteractable();
                var sig0 = Sig();
                yield return Frames(12);
                var ctl = Sig();
                var drift = new HashSet<string>(Diff(sig0, ctl));
                b = FindButton(path);
                curAction = "click " + b.name + " on " + state;
                pendingLogs.Clear();
                yield return ClickSequence(b);
                yield return Frames(15);
                var sig1 = Sig();
                var changed = Diff(ctl, sig1).Where(k => !drift.Contains(k)).ToList();
                string to = StateName();
                DrainLogs(state);
                bool exit = ExitLike(b);
                edges.Add(Obj("from", from, "to", to, "button", path, "name", b.name, "interactable", interactable,
                    "exit_like", exit, "changed", changed.Take(12).ToList()));
                bool noListener = RuntimeCalls(b.onClick) == 0 && b.onClick.GetPersistentEventCount() == 0 && !CustomHandlers(b.GetType());
                if (changed.Count == 0 && !exit && !noListener)
                {
                    Emit("ui.dead_button", interactable ? "warning" : "info", b, "m_OnClick",
                        "Clicking " + b.name + " on the " + state + " screen changes nothing the game shows or stores.", state,
                        "interactable", interactable, "listeners_runtime", RuntimeCalls(b.onClick), "listeners_persistent", b.onClick.GetPersistentEventCount());
                }
                if (to == "IN_GAME" || to == "END")
                {
                    yield return Frames(30);
                    if (ratio > 0) EndScreenValueChecks(to);
                }
            }
        }

        // ------------------------------------------------------------------------------------------
        [UnityTest, Timeout(900000)]
        public IEnumerator Audit()
        {
            outDir = Path.Combine(Directory.GetParent(Application.dataPath).FullName, "audit-ui-out");
            Directory.CreateDirectory(outDir);
            saveDir = Path.Combine(Path.GetTempPath(), "audit-ui-saves-" + Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(saveDir);
            LogAssert.ignoreFailingMessages = true;
            Application.logMessageReceived += OnLog;
            GameManager.SaveDirectory = saveDir;
            GameManager.RealtimeWaits = false;
            Time.captureDeltaTime = 0.02f;
            var t0 = DateTime.UtcNow;
            var states = new Dictionary<string, List<string>>();
            try
            {
                // pass 1: one run through the states
                bool ok = false;
                yield return Safe("boot", Boot(3, v => ok = v));
                if (ok)
                {
                    yield return Safe("start", Pass("START", false));
                    states["START"] = ClickableButtons();
                    yield return Safe("ingame", DriveIngame());
                    yield return Safe("ingame", Pass("IN_GAME", false));
                    states["IN_GAME"] = ClickableButtons();
                    yield return Safe("pause", DrivePause());
                    yield return Safe("pause", Pass("PAUSE", false));
                    states["PAUSE"] = ClickableButtons();
                }
                bool okEnd = false;
                bool ok2 = false;
                yield return Safe("values", Boot(3, v => ok2 = v));
                if (ok2)
                {
                    yield return Safe("values", DriveIngame());
                    yield return Safe("values", ScoreAndCoinChecks("IN_GAME"));
                }
                yield return Safe("end", DriveEnd(v => okEnd = v));
                if (okEnd)
                {
                    yield return Safe("end", Pass("END", false));
                    states["END"] = ClickableButtons();
                    EndScreenValueChecks("END");
                    SceneScan("SCENE");
                }
                // pass 2: click every button from a fresh load of its state
                fast = true;
                foreach (var kv in states)
                    yield return Safe("click " + kv.Key, ClickAll(kv.Key, kv.Value));
            }
            finally
            {
                Application.logMessageReceived -= OnLog;
                try
                {
                    DrainLogs("END");
                    meta.Add(Obj("text_metrics_ok", textMetricsOk, "ratio", ratio, "seconds", (DateTime.UtcNow - t0).TotalSeconds,
                        "counts", new Raw(Obj(counts.SelectMany(kv => new object[] { kv.Key, kv.Value }).ToArray())),
                        "buttons", new Raw(Obj(states.SelectMany(kv => new object[] { kv.Key, (IEnumerable<string>)kv.Value }).ToArray()))));
                    File.WriteAllText(Path.Combine(outDir, "findings.jsonl"), string.Join("\n", rows) + "\n");
                    File.WriteAllText(Path.Combine(outDir, "graph.json"),
                        "{\"edges\":[" + string.Join(",", edges) + "],\"meta\":[" + string.Join(",", meta) + "]}");
                }
                catch (Exception e) { Debug.LogWarning("audit-ui could not write results: " + e.Message); }
                Time.captureDeltaTime = 0f;
                Time.timeScale = 1f;
                GameManager.RealtimeWaits = true;
                GameManager.SaveDirectory = null;
                CrossPlatformInputManager.SwitchActiveInputMethod(CrossPlatformInputManager.ActiveInputMethod.Hardware);
            }
            Assert.Pass();
        }

        // everything that does not change the state: geometry, hit tests, scene scan, displayed values
        IEnumerator Pass(string state, bool values)
        {
            curAction = "inspect " + state;
            RaycastChecks(state);
            if (state == "START") SceneScan("SCENE");
            Geometry(state);
            DrainLogs(state);
            if (values) yield return ScoreAndCoinChecks(state);
            yield return null;
        }
    }
}
