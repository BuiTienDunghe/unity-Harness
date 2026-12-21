"""Unity message names and signatures (what Microsoft.Unity.Analyzers UNT0006 checks)."""

from __future__ import annotations

import re
from pathlib import Path

from ..evidence import Anchor, Finding
from .codeindex import CodeIndex
from .cs import levenshtein

COLL3 = "Collision"
# name -> (allowed return types, allowed parameter lists; the empty list is always allowed)
_V = {"void"}
_VI = {"void", "IEnumerator"}
MESSAGES: dict[str, tuple[set[str], list[list[str]]]] = {}


def _add(names: str, rets: set[str], *params: list[str]) -> None:
    for n in names.split():
        MESSAGES[n] = (rets, list(params))


_add("Awake OnEnable OnDisable OnDestroy Update FixedUpdate LateUpdate OnGUI OnApplicationQuit Reset OnValidate "
     "OnBecameVisible OnBecameInvisible OnPreCull OnPreRender OnPostRender OnRenderObject OnWillRenderObject "
     "OnDrawGizmos OnDrawGizmosSelected OnTransformParentChanged OnTransformChildrenChanged "
     "OnRectTransformDimensionsChange OnBeforeTransformParentChanged OnAnimatorMove OnMouseDown OnMouseUp "
     "OnMouseEnter OnMouseExit OnMouseOver OnMouseDrag OnMouseUpAsButton OnDidApplyAnimationProperties "
     "OnCanvasGroupChanged OnCanvasHierarchyChanged OnParticleSystemStopped OnParticleTrigger "
     "OnParticleUpdateJobScheduled OnServerInitialized OnConnectedToServer OnTransformChildrenChanged", _V)
_add("Start", _VI)
_add("OnApplicationPause OnApplicationFocus", _V, ["bool"])
_add("OnAnimatorIK", _V, ["int"])
_add("OnLevelWasLoaded", _V, ["int"])
_add("OnJointBreak", _V, ["float"])
_add("OnJointBreak2D", _V, ["Joint2D"])
_add("OnTriggerEnter OnTriggerExit OnTriggerStay", _VI, ["Collider"])
_add("OnTriggerEnter2D OnTriggerExit2D OnTriggerStay2D", _VI, ["Collider2D"])
_add("OnCollisionEnter OnCollisionExit OnCollisionStay", _VI, ["Collision"])
_add("OnCollisionEnter2D OnCollisionExit2D OnCollisionStay2D", _VI, ["Collision2D"])
_add("OnParticleCollision", _V, ["GameObject"])
_add("OnControllerColliderHit", _V, ["ControllerColliderHit"])
_add("OnRenderImage", _V, ["RenderTexture", "RenderTexture"])
_add("OnAudioFilterRead", _V, ["float[]", "int"])
EDITOR_BASES = {"PropertyDrawer", "Editor", "EditorWindow", "ScriptableWizard", "DecoratorDrawer", "AssetPostprocessor", "Attribute", "Exception"}
_LOWER = {n.lower(): n for n in MESSAGES}


def _tname(t: str) -> str:
    return re.sub(r"\s+", "", t.replace("UnityEngine.", "")).replace("System.Collections.", "")


def check(ix: CodeIndex) -> list[Finding]:
    out: list[Finding] = []
    for rel, classes in ix.by_file.items():
        for c in classes:
            if c.kind != "class" or not ix.is_unity(c) or ix.external_base(c) in EDITOR_BASES:
                continue
            for m in c.methods:
                if "static" in m.mods.split() or "override" in m.mods.split():
                    continue
                anchor = Anchor(file=rel, script=c.name, method=m.name, line=m.line)
                if m.name in MESSAGES:
                    rets, plist = MESSAGES[m.name]
                    ret_ok = _tname(m.ret) in {_tname(r) for r in rets}
                    ptypes = [_tname(t) for t, _ in m.params]
                    par_ok = (not ptypes) or any(ptypes == [_tname(x) for x in p] for p in plist)
                    if not ret_ok or not par_ok:
                        want = f"{sorted(rets)[-1]} {m.name}({', '.join(plist[0]) if plist else ''})"
                        out.append(Finding("static.unity_message_signature", "static", "warning", anchor,
                                           f"{c.name}.{m.name} has the wrong signature, so Unity never calls it; expected {want}.",
                                           {"found": f"{m.ret} {m.name}({', '.join(t for t, _ in m.params)})", "expected": want}))
                    continue
                low = m.name.lower()
                near = None
                if low in _LOWER:
                    near, sev = _LOWER[low], "error"
                else:
                    sev = "warning"
                    lim = 1 if len(m.name) < 9 else 2
                    for n in MESSAGES:
                        if abs(len(n) - len(m.name)) <= lim and levenshtein(m.name, n) <= lim and levenshtein(low, n.lower()) <= lim:
                            # a helper that shares a long prefix with a message (UpdateScore) is not a typo
                            if m.name.startswith(n) or n.startswith(m.name):
                                if abs(len(n) - len(m.name)) > 1:
                                    continue
                            near = n
                            break
                if near and not _called(ix, m.name):
                    out.append(Finding("static.unity_message_misspelled", "static", sev, anchor,
                                       f"{c.name}.{m.name} looks like the Unity message {near}, but the name differs, so Unity never calls it.",
                                       {"found": m.name, "expected": near}))
    return out


def _called(ix: CodeIndex, name: str) -> bool:
    n = len(re.findall(rf"\b{re.escape(name)}\b", ix.all_text))
    declared = sum(1 for c in ix.classes.values() for m in c.methods if m.name == name)
    return n > declared
