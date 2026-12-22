"""Peer deviance: objects of one family (same GameObject name stem, same component type) where one
field differs from a strong majority, e.g. nine Water triggers and one that is not a trigger."""

from __future__ import annotations

import re
from collections import Counter, defaultdict

from ..evidence import Anchor, Finding
from .codeindex import CodeIndex
from .graph import build, script_class
from .project import Doc, Project, parse_ref

STEM = re.compile(r"\s*\(\d+\)$|[ _]?\d+$")
SKIP = {"m_ObjectHideFlags", "m_CorrespondingSourceObject", "m_PrefabInstance", "m_PrefabAsset", "m_GameObject", "m_Script",
        "m_EditorHideFlags", "m_EditorClassIdentifier", "m_Name", "serializedVersion", "m_Father", "m_Children", "m_RootOrder",
        "m_LocalPosition", "m_LocalRotation", "m_LocalScale", "m_LocalEulerAnglesHint", "m_Icon", "m_NavMeshLayer", "m_StaticEditorFlags",
        "m_SortingOrder", "m_Offset", "m_Size", "m_Points", "m_Sprite", "m_Color", "m_Component", "m_Materials", "m_Radius",
        "m_AnchoredPosition", "m_SizeDelta", "m_AnchorMin", "m_AnchorMax", "m_Pivot", "m_AnchoredPosition", "m_SortingLayerID",
        "m_SortingLayer", "m_AutoUVMaxDistance", "m_Density"}
MIN_GROUP, MIN_MODE_SHARE, MIN_MODE = 4, 0.8, 3
KEY_FIELDS = {"m_IsTrigger", "m_Enabled", "m_IsActive", "m_Layer", "m_TagString", "m_Interactable"}
CLASS_GROUP_MIN = 6
UI_TYPES = {"RectTransform", "CanvasRenderer"}


def stem(name: str) -> str:
    return STEM.sub("", name).strip() or name


def _norm(v) -> str | None:
    if isinstance(v, dict):
        r = parse_ref(v)
        if r is None:
            return None
        return "null" if r.is_null else "ref"
    if isinstance(v, list):
        return None
    return str(v)


def check(project: Project, ix: CodeIndex) -> list[Finding]:
    groups: dict[tuple, list[tuple]] = defaultdict(list)    # key -> [(file, go, doc, fields)]
    go_groups: dict[str, list] = defaultdict(list)
    for af in project.all_assets():
        if not af.rel.endswith((".prefab", ".unity")):
            continue
        gos = build(af)
        for g in gos.values():
            s = stem(g.name)
            if not s:
                continue
            go_groups[s].append(g)
            gf = {k: _norm(g.doc.get(k)) for k in ("m_Layer", "m_TagString", "m_IsActive")}
            groups[("GameObject", s)].append((af.rel, g, g.doc, gf))
            for d in g.comps:
                if d.type in ("Transform", "RectTransform"):
                    continue
                if d.class_id == 114:
                    k = script_class(ix, d)
                    ctype = k.name if k else (d.ref("m_Script").guid if d.ref("m_Script") else "?")
                else:
                    ctype = d.type
                fields = {}
                for key, v in d.data.items():
                    if key in SKIP:
                        continue
                    n = _norm(v)
                    if n is not None:
                        fields[key] = n
                groups[(ctype, s)].append((af.rel, g, d, fields))
                if d.class_id == 114 or d.type in UI_TYPES:
                    wide = dict(fields) if d.class_id == 114 else {}
                    wide.update({f"GameObject.{k}": v for k, v in gf.items()})
                    groups[(ctype, "*")].append((af.rel, g, d, wide))
    out: list[Finding] = []
    seen: set[tuple] = set()
    for (ctype, s), members in sorted(groups.items(), key=lambda kv: kv[0][1] == "*"):
        if len(members) < (CLASS_GROUP_MIN if s == "*" else MIN_GROUP):
            continue
        keys = set().union(*(m[3].keys() for m in members))
        for key in sorted(keys):
            vals = [m[3].get(key) for m in members]
            c = Counter(vals)
            mode, mc = c.most_common(1)[0]
            n = len(members)
            if mode is None or mc < MIN_MODE or mc / n < MIN_MODE_SHARE or len(c) > 3:
                continue
            for (rel, g, d, f), v in zip(members, vals):
                if v == mode or c[v] > max(1, int(0.12 * n)):
                    continue
                ident = (rel, d.file_id, key.split(".")[-1])
                if ident in seen:
                    continue
                seen.add(ident)
                shown = "(absent)" if v is None else v
                sev = "warning" if (key.split(".")[-1] in KEY_FIELDS and c[v] == 1 and n >= 10 and mc / n >= 0.95) else "info"
                family = "all " + ctype if s == "*" else f"named '{s}'"
                out.append(Finding("static.peer_field_deviance", "static", sev,
                                   Anchor(file=rel, file_id=d.file_id, object=g.name, component=ctype, field=key, line=d.line),
                                   f"'{g.name}' {ctype}.{key} is {shown}, but {mc} of {n} peers ({family}) have {mode}.",
                                   {"family": s, "component": ctype, "value": v, "majority": mode, "majority_count": mc, "group": n}))
    # component presence
    for s, gl in go_groups.items():
        if len(gl) < MIN_GROUP:
            continue
        sets = [{(c.type if c.class_id != 114 else (script_class(ix, c).name if script_class(ix, c) else "script")) for c in g.comps} for g in gl]
        n = len(gl)
        counts = Counter(t for st in sets for t in st)
        for t, cnt in counts.items():
            if cnt / n >= MIN_MODE_SHARE and cnt >= MIN_MODE:
                for g, st in zip(gl, sets):
                    if t not in st and n - cnt <= max(1, int(0.12 * n)):
                        out.append(Finding("static.peer_missing_component", "static", "info",
                                           Anchor(file=g.file, file_id=g.id, object=g.name, component=t, line=g.doc.line),
                                           f"'{g.name}' has no {t}, but {cnt} of {n} peers named '{s}' do.",
                                           {"family": s, "component": t, "group": n}))
    return out
