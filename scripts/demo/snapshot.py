"""Pure in-game Unity Camera RenderTexture video clip & snapshot capture for Demo Studio.

NEVER captures the Windows desktop or other windows (no CopyFromScreen / BitBlt).
All frames are rendered directly from Unity's internal Camera.main to a GPU
RenderTexture inside Unity:
  1. Primary: a demo-only DemoVideoRecorder MonoBehaviour + [UnitySetUp]/[UnityTearDown]
     hook installed into the ephemeral demo workspace (never touches the git repo).
     During PlayMode tests, it records 640x360 JPG frames from Camera.main framed on
     RedCharacter, locking onto the exact faulty block/object (e.g. Middle_9 / Water (18))
     so BEFORE (RED) and AFTER (GREEN) clips show the exact same gameplay location!
  2. Fallback: Unity MCP's `manage_scene(action="screenshot", include_image=True)`
     which also renders directly via Unity's internal Camera/RenderTexture.
"""

from __future__ import annotations

import base64
import json
import logging
import re
import shutil
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_HOOK_MARKER = "DemoVideoHookStart"

_RECORDER_CS = r"""using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using RedRunner.Characters;
using UnityEngine;

namespace RedRunner.Tests.Visible
{
    /// <summary>
    /// Demo-only in-game Camera RenderTexture frame recorder (pure Unity GPU render,
    /// never touches Windows desktop). Installed only into ephemeral demo workspaces.
    /// </summary>
    public class DemoVideoRecorder : MonoBehaviour
    {
        public struct FrameSample
        {
            public byte[] Jpg;
            public bool Dead;
            public float X;
            public float Y;
            public int Coins;
            public int FrameIdx;
        }

        public static DemoVideoRecorder Instance { get; private set; }

        public string TargetDir;
        public string FocusBlock;
        public string FocusObject;

        private readonly List<FrameSample> _focusFrames = new List<FrameSample>();
        private readonly Queue<FrameSample> _recentFrames = new Queue<FrameSample>();
        private const int MaxRecent = 45;
        private const int MaxFocus = 45;
        private const int Width = 640;
        private const int Height = 360;

        private RenderTexture _rt;
        private Texture2D _tex;
        private int _tick;
        private bool _flushed;
        private bool _hasLastPos;
        private Vector2 _lastPos;

        public static DemoVideoRecorder Begin(string targetDir, string focusBlock, string focusObject)
        {
            if (Instance != null)
            {
                Destroy(Instance.gameObject);
                Instance = null;
            }
            var go = new GameObject("__DemoVideoRecorder__");
            DontDestroyOnLoad(go);
            var rec = go.AddComponent<DemoVideoRecorder>();
            rec.TargetDir = targetDir;
            rec.FocusBlock = focusBlock ?? "";
            rec.FocusObject = focusObject ?? "";
            Instance = rec;
            return rec;
        }

        private void OnDestroy()
        {
            if (_rt != null) { _rt.Release(); Destroy(_rt); _rt = null; }
            if (_tex != null) { Destroy(_tex); _tex = null; }
            if (Instance == this) Instance = null;
        }

        private void LateUpdate()
        {
            if (_flushed || string.IsNullOrEmpty(TargetDir)) return;
            _tick++;

            var character = FindObjectOfType<RedCharacter>();
            if (character == null) return;

            bool hasFocusBlock = !string.IsNullOrEmpty(FocusBlock);
            bool inFocus = false;
            if (hasFocusBlock)
            {
                var blockGo = GameObject.Find(FocusBlock + "(Clone)") ?? GameObject.Find(FocusBlock);
                if (blockGo != null)
                {
                    if (!string.IsNullOrEmpty(FocusObject))
                    {
                        var targetTf = FindChildByName(blockGo.transform, FocusObject);
                        if (targetTf != null)
                        {
                            float dist = Vector2.Distance(character.transform.position, targetTf.position);
                            inFocus = dist < 10f;
                        }
                        else
                        {
                            inFocus = true;
                        }
                    }
                    else
                    {
                        inFocus = true;
                    }
                }
            }

            // If we have a focus block, capture every frame while in focus; otherwise every 2nd frame
            if (hasFocusBlock && !inFocus)
            {
                if (_tick % 4 != 0) return;
            }
            else if (!hasFocusBlock)
            {
                if (_tick % 2 != 0) return;
            }

            if (inFocus && _focusFrames.Count >= MaxFocus) return;

            var sample = CaptureFrame(character);
            if (sample.Jpg == null) return;

            var curPos = new Vector2(sample.X, sample.Y);
            bool teleported = _hasLastPos && Vector2.Distance(_lastPos, curPos) > 15f;
            _lastPos = curPos;
            _hasLastPos = true;

            if (inFocus)
            {
                // Keep a single continuous shot at the focus hazard/object (no cross-block jump cuts)
                if (teleported && _focusFrames.Count > 0) _focusFrames.Clear();
                _focusFrames.Add(sample);
            }
            else
            {
                // Reset buffer on scene/block teleport so the video is 1 clean continuous shot
                if (teleported) _recentFrames.Clear();
                if (_recentFrames.Count >= MaxRecent) _recentFrames.Dequeue();
                _recentFrames.Enqueue(sample);
            }
        }

        private static Transform FindChildByName(Transform root, string targetName)
        {
            if (root == null) return null;
            if (root.name == targetName) return root;
            for (int i = 0; i < root.childCount; i++)
            {
                var found = FindChildByName(root.GetChild(i), targetName);
                if (found != null) return found;
            }
            return null;
        }

        private FrameSample CaptureFrame(RedCharacter character)
        {
            var cam = Camera.main ?? FindObjectOfType<Camera>();
            if (cam == null) return default;

            if (_rt == null)
                _rt = new RenderTexture(Width, Height, 24, RenderTextureFormat.ARGB32);
            if (_tex == null)
                _tex = new Texture2D(Width, Height, TextureFormat.RGB24, false);

            var origPos = cam.transform.position;
            var origTarget = cam.targetTexture;
            bool origEnabled = cam.enabled;
            float origSize = cam.orthographicSize;
            var origClear = cam.clearFlags;
            var origBg = cam.backgroundColor;
            var prevActive = RenderTexture.active;

            try
            {
                cam.enabled = true;
                cam.clearFlags = CameraClearFlags.SolidColor;
                cam.backgroundColor = new Color(0.55f, 0.82f, 0.96f, 1f);
                var p = character.transform.position;
                cam.transform.position = new Vector3(p.x, p.y + 0.8f, origPos.z < -1f ? origPos.z : -10f);
                if (cam.orthographic && cam.orthographicSize < 3.5f)
                    cam.orthographicSize = 5.5f;

                cam.targetTexture = _rt;
                cam.Render();
                RenderTexture.active = _rt;
                _tex.ReadPixels(new Rect(0, 0, Width, Height), 0, 0);
                _tex.Apply();
                byte[] jpg = ImageConversion.EncodeToJPG(_tex, 80);

                bool dead = character.IsDead != null && character.IsDead.Value;
                int coins = GameManager.Singleton != null && GameManager.Singleton.m_Coin != null
                    ? GameManager.Singleton.m_Coin.Value : 0;

                return new FrameSample
                {
                    Jpg = jpg,
                    Dead = dead,
                    X = p.x,
                    Y = p.y,
                    Coins = coins,
                    FrameIdx = _tick,
                };
            }
            catch (Exception ex)
            {
                Debug.LogWarning("[DemoVideoRecorder] Frame capture skipped: " + ex.Message);
                return default;
            }
            finally
            {
                RenderTexture.active = prevActive;
                cam.targetTexture = origTarget;
                cam.transform.position = origPos;
                cam.orthographicSize = origSize;
                cam.clearFlags = origClear;
                cam.backgroundColor = origBg;
                cam.enabled = origEnabled;
            }
        }

        public void FlushAndStop(string testName, string outcome, bool finalDead, int finalCoins)
        {
            if (_flushed) return;
            _flushed = true;
            try
            {
                var character = FindObjectOfType<RedCharacter>();
                // Always append one final frame so the exact end-state is guaranteed visible
                if (character != null)
                {
                    var last = CaptureFrame(character);
                    if (last.Jpg != null)
                    {
                        last.Dead = finalDead;
                        last.Coins = finalCoins;
                        if (_focusFrames.Count > 0)
                        {
                            // Keep focus frames intact if we already locked onto the faulty block
                            var blockGo = !string.IsNullOrEmpty(FocusBlock)
                                ? (GameObject.Find(FocusBlock + "(Clone)") ?? GameObject.Find(FocusBlock))
                                : null;
                            if (blockGo != null)
                                _focusFrames.Add(last);
                        }
                        else
                        {
                            if (_recentFrames.Count >= MaxRecent) _recentFrames.Dequeue();
                            _recentFrames.Enqueue(last);
                        }
                    }
                }

                var chosen = _focusFrames.Count >= 1 ? _focusFrames : new List<FrameSample>(_recentFrames);
                if (chosen.Count == 0 || string.IsNullOrEmpty(TargetDir)) return;

                Directory.CreateDirectory(TargetDir);
                var framesJson = new List<string>(chosen.Count);
                for (int i = 0; i < chosen.Count; i++)
                {
                    var f = chosen[i];
                    string fname = string.Format(CultureInfo.InvariantCulture, "f{0:D3}.jpg", i);
                    File.WriteAllBytes(Path.Combine(TargetDir, fname), f.Jpg);
                    framesJson.Add(
                        "{\"file\":\"" + fname + "\","
                        + "\"dead\":" + (f.Dead ? "true" : "false") + ","
                        + "\"coins\":" + f.Coins + ","
                        + "\"x\":" + f.X.ToString("F2", CultureInfo.InvariantCulture) + ","
                        + "\"y\":" + f.Y.ToString("F2", CultureInfo.InvariantCulture) + ","
                        + "\"frame\":" + f.FrameIdx + "}"
                    );
                }

                var lastF = chosen[chosen.Count - 1];
                string manifest = "{"
                    + "\"test\":\"" + (testName ?? "").Replace("\"", "\\\"") + "\","
                    + "\"outcome\":\"" + (outcome ?? "").Replace("\"", "\\\"") + "\","
                    + "\"focus_block\":\"" + (FocusBlock ?? "").Replace("\"", "\\\"") + "\","
                    + "\"focus_object\":\"" + (FocusObject ?? "").Replace("\"", "\\\"") + "\","
                    + "\"used_focus\":" + (_focusFrames.Count >= 1 ? "true" : "false") + ","
                    + "\"width\":" + Width + ","
                    + "\"height\":" + Height + ","
                    + "\"fps\":" + (chosen.Count <= 6 ? 4 : 12) + ","
                    + "\"dead\":" + (lastF.Dead ? "true" : "false") + ","
                    + "\"coins\":" + lastF.Coins + ","
                    + "\"x\":" + lastF.X.ToString("F2", CultureInfo.InvariantCulture) + ","
                    + "\"y\":" + lastF.Y.ToString("F2", CultureInfo.InvariantCulture) + ","
                    + "\"frames\":[" + string.Join(",", framesJson) + "]"
                    + "}";
                File.WriteAllText(Path.Combine(TargetDir, "manifest.json"), manifest);
            }
            catch (Exception ex)
            {
                Debug.LogWarning("[DemoVideoRecorder] Flush failed: " + ex.Message);
            }
            finally
            {
                Destroy(gameObject);
            }
        }
    }
}
"""

_CSHARP_HOOK_BODY = r"""
        [UnitySetUp]
        public IEnumerator DemoVideoHookStart()
        {
            try
            {
                string marker = System.IO.Path.Combine(UnityEngine.Application.dataPath, "..", "DemoSnapshots", "clip_target.txt");
                if (System.IO.File.Exists(marker))
                {
                    string[] lines = System.IO.File.ReadAllLines(marker);
                    string targetDir = lines.Length > 0 ? lines[0].Trim() : "";
                    string focusBlock = lines.Length > 1 ? lines[1].Trim() : "";
                    string focusObj = lines.Length > 2 ? lines[2].Trim() : "";
                    string targetTestsCsv = lines.Length > 3 ? lines[3].Trim() : "";
                    string currentTest = NUnit.Framework.TestContext.CurrentContext.Test.Name;
                    bool allowed = string.IsNullOrEmpty(targetTestsCsv);
                    if (!allowed)
                    {
                        foreach (string t in targetTestsCsv.Split(','))
                        {
                            if (t.Trim() == currentTest) { allowed = true; break; }
                        }
                    }
                    if (!string.IsNullOrEmpty(targetDir) && allowed)
                    {
                        string sceneDir = System.IO.Path.Combine(targetDir, currentTest);
                        DemoVideoRecorder.Begin(sceneDir, focusBlock, focusObj);
                    }
                }
            }
            catch (System.Exception ex)
            {
                UnityEngine.Debug.LogWarning("[DemoVideoHookStart] " + ex.Message);
            }
            yield break;
        }

        [UnityTearDown]
        public IEnumerator DemoVideoHookFinish()
        {
            try
            {
                if (DemoVideoRecorder.Instance != null)
                {
                    string outcome = NUnit.Framework.TestContext.CurrentContext.Result.Outcome.Status.ToString();
                    string testName = NUnit.Framework.TestContext.CurrentContext.Test.Name;
                    DemoVideoRecorder.Instance.FlushAndStop(testName, outcome, Dead, Coins);
                }
            }
            catch (System.Exception ex)
            {
                UnityEngine.Debug.LogWarning("[DemoVideoHookFinish] " + ex.Message);
            }
            yield break;
        }
"""

_FOCUS_BLOCK_RE = re.compile(r"\bin the block of\s+([A-Za-z0-9_]+)\b")
_FOCUS_CONSISTENCY_BLOCK_RE = re.compile(r"'(Start|End|Middle_\d+)/")
_FOCUS_OBJ_RE = re.compile(r"(?:Water|Saw|Spike|Mace|Chest|Coin|Enemy)\s+'([^']+)'")


def extract_focus_from_pretest(pretest_text: str) -> tuple[str, str]:
    """Extract (focus_block, focus_object) from RedRunner pretest failure message."""
    if not pretest_text:
        return "", ""
    m_block = _FOCUS_BLOCK_RE.search(pretest_text) or _FOCUS_CONSISTENCY_BLOCK_RE.search(pretest_text)
    m_obj = _FOCUS_OBJ_RE.search(pretest_text)
    return (m_block.group(1) if m_block else ""), (m_obj.group(1) if m_obj else "")


def install_game_capture_hook(workspace: Path) -> bool:
    """Inject demo-only DemoVideoRecorder + hooks into the ephemeral demo workspace.

    Only mutates the temporary demo workspace copy (never the git repository).
    """
    vis_dir = workspace / "Assets" / "Tests" / "Visible"
    tests_cs = vis_dir / "VisibleKeypointTests.cs"
    if not tests_cs.is_file():
        return False

    (vis_dir / "DemoVideoRecorder.cs").write_text(_RECORDER_CS, encoding="utf-8")

    text = tests_cs.read_text(encoding="utf-8")
    if _HOOK_MARKER in text:
        return True

    last_ns_brace = text.rfind("}")
    if last_ns_brace <= 0:
        return False
    class_brace = text.rfind("}", 0, last_ns_brace)
    if class_brace <= 0:
        return False

    patched = text[:class_brace] + _CSHARP_HOOK_BODY + "\n" + text[class_brace:]
    tests_cs.write_text(patched, encoding="utf-8")
    return True


def set_clip_target(
    workspace: Path,
    clip_dir: Path,
    focus_block: str = "",
    focus_object: str = "",
    target_test: str = "",
) -> None:
    """Configure target directory, optional focus block/object, and exact test name for the clip."""
    if clip_dir.exists():
        shutil.rmtree(clip_dir, ignore_errors=True)
    clip_dir.mkdir(parents=True, exist_ok=True)
    marker_dir = workspace / "DemoSnapshots"
    marker_dir.mkdir(parents=True, exist_ok=True)
    payload = f"{clip_dir.resolve()}\n{focus_block}\n{focus_object}\n{target_test}\n"
    (marker_dir / "clip_target.txt").write_text(payload, encoding="utf-8")


def clear_clip_target(workspace: Path) -> None:
    marker = workspace / "DemoSnapshots" / "clip_target.txt"
    if marker.exists():
        try:
            marker.unlink()
        except OSError:
            pass


def read_clip_manifest(clip_dir: Path) -> dict[str, Any] | None:
    manifest_path = clip_dir / "manifest.json"
    if not manifest_path.is_file():
        return None
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("frames"):
            return data
    except Exception:  # noqa: BLE001
        pass
    return None


def read_all_clip_manifests(
    base_dir: Path,
    ordered_tests: list[str] | None = None,
) -> list[tuple[str, dict[str, Any]]]:
    """Read per-test scene clips under `base_dir/<TestName>/manifest.json` (up to 3 scenes)."""
    if not base_dir.is_dir():
        return []
    found: dict[str, dict[str, Any]] = {}
    for sub in sorted(base_dir.iterdir()):
        if sub.is_dir():
            m = read_clip_manifest(sub)
            if m is not None:
                found[sub.name] = m
    if not found:
        direct = read_clip_manifest(base_dir)
        if direct is not None:
            return [("", direct)]
        return []

    ordered: list[tuple[str, dict[str, Any]]] = []
    for name in ordered_tests or []:
        if name in found:
            ordered.append((name, found.pop(name)))
    for name, m in found.items():
        ordered.append((name, m))
    return ordered[:3]


def format_game_caption(phase: str, meta: dict[str, Any] | None) -> str:
    """Human-readable caption grounded strictly in Unity's runtime PlayMode state."""
    prefix = "Game RedRunner — TRƯỚC sửa" if phase == "before" else "Game RedRunner — SAU sửa"
    if not meta:
        return f"{prefix} (Camera.main RenderTexture)"
    dead = meta.get("dead")
    state_str = "ĐÃ CHẾT (Dead)" if dead else "CÒN SỐNG (Alive)"
    outcome = str(meta.get("outcome") or "").upper()
    test_name = str(meta.get("test") or "")
    n_frames = len(meta.get("frames") or [])
    focus = meta.get("focus_block") or ""
    focus_obj = meta.get("focus_object") or ""
    parts = [prefix]
    if focus and meta.get("used_focus"):
        loc = f"{focus} / {focus_obj}" if focus_obj else focus
        parts.append(f"Vị trí: {loc}")
    if test_name:
        parts.append(f"{test_name}: {outcome}")
    parts.append(f"Kết thúc: {state_str}")
    if n_frames:
        parts.append(f"{n_frames} frames")
    return " · ".join(parts)


def capture_unity_camera_fallback(
    session: Any,
    clip_dir: Path,
    timeout: float = 30.0,
) -> dict[str, Any] | None:
    """Fallback single-frame pure-Unity Camera capture via MCP `manage_scene(action='screenshot')`."""
    clip_dir.mkdir(parents=True, exist_ok=True)
    out_file = clip_dir / "f000.png"
    try:
        res = session.call(
            "manage_scene",
            {
                "action": "screenshot",
                "include_image": True,
                "max_resolution": 960,
                "output_folder": "DemoSnapshots",
                "file_name": f"{clip_dir.name}.png",
            },
            timeout=timeout,
        )
    except Exception:  # noqa: BLE001
        logger.debug("manage_scene screenshot fallback failed", exc_info=True)
        return None

    ws = getattr(session, "workspace", None)
    saved = False
    if ws is not None:
        snap_dir = Path(ws) / "DemoSnapshots"
        if snap_dir.is_dir():
            candidates = sorted(
                snap_dir.glob("*.png"),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            if candidates and candidates[0].stat().st_size > 1000:
                shutil.copy2(candidates[0], out_file)
                saved = True

    if not saved:
        data = res.get("data") if isinstance(res, dict) else None
        if isinstance(data, dict):
            b64 = data.get("image_base64") or data.get("imageBase64") or data.get("base64")
            if isinstance(b64, str) and len(b64) > 200:
                if "," in b64[:64]:
                    b64 = b64.split(",", 1)[1]
                try:
                    raw = base64.b64decode(b64)
                    if len(raw) > 1000:
                        out_file.write_bytes(raw)
                        saved = True
                except Exception:  # noqa: BLE001
                    pass

    if not saved:
        return None

    manifest = {
        "test": "",
        "outcome": "",
        "focus_block": "",
        "focus_object": "",
        "used_focus": False,
        "width": 640,
        "height": 360,
        "fps": 4,
        "dead": False,
        "coins": 0,
        "x": 0.0,
        "y": 0.0,
        "frames": [{"file": "f000.png", "dead": False, "coins": 0, "x": 0.0, "y": 0.0, "frame": 0}],
    }
    (clip_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return manifest
