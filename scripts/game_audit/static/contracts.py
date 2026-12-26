"""Code <-> asset contracts: callbacks vs colliders, tag/layer names, Animator names, empty fields."""

from __future__ import annotations

import re
from collections import defaultdict

from ..evidence import Anchor, Finding
from . import cs
from .codeindex import CodeIndex
from .graph import GO, build, colliders_for, is_on, script_class
from .project import BUILTIN_LAYERS, BUILTIN_TAGS, Doc, Project

_TRIG = re.compile(r"^OnTrigger(Enter|Stay|Exit)2D$")
_COLL = re.compile(r"^OnCollision(Enter|Stay|Exit)2D$")
STATS: dict[str, int] = {}   # how many sites each check actually examined on the last run
LIFECYCLE = ("Awake", "Start", "OnEnable", "Update", "FixedUpdate", "LateUpdate")
_TAG_PATTERNS = [
    re.compile(r'CompareTag\s*\(\s*"([^"\n]*)"'),
    re.compile(r'\.tag\s*[!=]=\s*"([^"\n]*)"'),
    re.compile(r'"([^"\n]*)"\s*[!=]=\s*[\w\.\(\)]*\.tag\b'),
    re.compile(r'FindWithTag\s*\(\s*"([^"\n]*)"'),
    re.compile(r'FindGameObjectsWithTag\s*\(\s*"([^"\n]*)"'),
    re.compile(r'\.tag\s*=\s*"([^"\n]*)"'),
]
_ANIM_CALL = re.compile(r'([\w\.\(\)<>]+?)\s*\.\s*(SetBool|SetTrigger|ResetTrigger|SetFloat|SetInteger|GetBool|GetFloat|GetInteger|Play|CrossFade|CrossFadeInFixedTime)\s*\(\s*"([^"\n]*)"')
_ANIM_PTYPE = {"SetBool": "Bool", "GetBool": "Bool", "SetTrigger": "Trigger", "ResetTrigger": "Trigger", "SetFloat": "Float",
               "GetFloat": "Float", "SetInteger": "Int", "GetInteger": "Int"}
_PTYPE_NAME = {"1": "Float", "3": "Int", "4": "Bool", "9": "Trigger"}


def check(project: Project, ix: CodeIndex) -> list[Finding]:
    out: list[Finding] = []
    out += _name_tables(project, ix)
    graphs = {af.rel: (af, build(af)) for af in project.all_assets() if af.rel.endswith((".prefab", ".unity"))}
    out += _callbacks(project, ix, graphs)
    out += _animator(project, ix, graphs)
    out += _null_fields(project, ix, graphs)
    out += _tag_usage(project, ix, graphs)
    return out


# --- tags and layers ------------------------------------------------------------------------


def _name_tables(project: Project, ix: CodeIndex) -> list[Finding]:
    out = []
    tags = None if project.tags is None else project.tags | BUILTIN_TAGS
    layers = None if project.layers is None else set(project.layers.values()) | set(BUILTIN_LAYERS.values())
    for rel, src in ix.sources.items():
        if rel.startswith("Assets/Standard Assets/Editor"):
            continue
        lines = src.code_s
        for c in src.classes:
            for m in c.methods:
                if not m.body:
                    continue
                body = lines[m.body[0]:m.body[1]]
                for pat in _TAG_PATTERNS:
                    for mm in pat.finditer(body):
                        name = mm.group(1)
                        STATS["tag_strings_checked"] = STATS.get("tag_strings_checked", 0) + 1
                        if tags is not None and name not in tags:
                            ln = src.line_of(m.body[0] + mm.start())
                            out.append(Finding("static.undefined_tag", "static", "error",
                                               Anchor(file=rel, script=c.name, method=m.name, line=ln),
                                               f"{c.name}.{m.name} uses tag '{name}', which is not defined in TagManager.",
                                               {"tag": name}))
                for mm in re.finditer(r'NameToLayer\s*\(\s*"([^"\n]*)"', body):
                    name = mm.group(1)
                    if layers is not None and name not in layers:
                        ln = src.line_of(m.body[0] + mm.start())
                        out.append(Finding("static.undefined_layer", "static", "error",
                                           Anchor(file=rel, script=c.name, method=m.name, line=ln),
                                           f"{c.name}.{m.name} uses layer '{name}', which is not defined in TagManager.", {"layer": name}))
                for mm in re.finditer(r"GetMask\s*\(([^)]*)\)", body):
                    for nm in re.findall(r'"([^"\n]*)"', mm.group(1)):
                        if layers is not None and nm not in layers:
                            ln = src.line_of(m.body[0] + mm.start())
                            out.append(Finding("static.undefined_layer", "static", "error",
                                               Anchor(file=rel, script=c.name, method=m.name, line=ln),
                                               f"{c.name}.{m.name} uses layer '{nm}', which is not defined in TagManager.", {"layer": nm}))
    # asset side
    for af in project.all_assets():
        gonames = {d.file_id: d for d in af.docs if d.class_id == 1}
        for d in gonames.values():
            if d.stripped:
                continue
            tag = str(d.get("m_TagString", "Untagged"))
            if tags is not None and tag not in tags:
                out.append(Finding("static.undefined_tag_asset", "static", "error",
                                   Anchor(file=af.rel, file_id=d.file_id, object=str(d.get("m_Name", "")), component="GameObject", field="m_TagString", line=d.line),
                                   f"GameObject '{d.get('m_Name')}' has tag '{tag}', which is not defined in TagManager.", {"tag": tag}))
            try:
                lay = int(d.get("m_Layer", "0"))
            except ValueError:
                lay = 0
            if project.layers is not None and lay != 0 and lay not in project.layers and lay not in BUILTIN_LAYERS:
                out.append(Finding("static.undefined_layer_asset", "static", "warning",
                                   Anchor(file=af.rel, file_id=d.file_id, object=str(d.get("m_Name", "")), component="GameObject", field="m_Layer", line=d.line),
                                   f"GameObject '{d.get('m_Name')}' is on layer {lay}, which has no name in TagManager.", {"layer": lay}))
    return out


def _tag_usage(project: Project, ix: CodeIndex, graphs) -> list[Finding]:
    """A tag the code tests for but no GameObject in the project carries."""
    if project.tags is None:
        return []
    carried: dict[str, int] = defaultdict(int)
    for _, (af, gos) in graphs.items():
        for g in gos.values():
            carried[str(g.doc.get("m_TagString", "Untagged"))] += 1
    out = []
    seen = set()
    for rel, src in ix.sources.items():
        for c in src.classes:
            for m in c.methods:
                if not m.body:
                    continue
                body = src.code_s[m.body[0]:m.body[1]]
                for pat in _TAG_PATTERNS[:3]:
                    for mm in pat.finditer(body):
                        name = mm.group(1)
                        if name in project.tags | BUILTIN_TAGS and name not in ("Untagged",) and carried.get(name, 0) == 0 and (rel, name) not in seen:
                            seen.add((rel, name))
                            out.append(Finding("static.tag_never_assigned", "static", "warning",
                                               Anchor(file=rel, script=c.name, method=m.name, line=src.line_of(m.body[0] + mm.start())),
                                               f"{c.name}.{m.name} tests for tag '{name}', but no GameObject in any prefab or scene has that tag.", {"tag": name}))
    return out


# --- callbacks vs colliders -----------------------------------------------------------------


def _callbacks(project: Project, ix: CodeIndex, graphs) -> list[Finding]:
    out = []
    for rel, (af, gos) in graphs.items():
        for g in gos.values():
            classes = [(d, script_class(ix, d)) for d in g.comps if d.class_id == 114 and not d.stripped]
            for d, k in classes:
                if k is None:
                    continue
                names = {m.name for m in ix.methods(k)}
                has_t = any(_TRIG.match(n) for n in names)
                has_c = any(_COLL.match(n) for n in names)
                if not (has_t or has_c) or not is_on(d):
                    continue
                STATS["callback_objects_checked"] = STATS.get("callback_objects_checked", 0) + 1
                cols = colliders_for(g, gos)
                comp_ids = {c.file_id for c in cols if c.type == "CompositeCollider2D"}
                eff = [c for c in cols if str(c.get("m_UsedByComposite", "0")) != "1"]
                live = [c for c in eff if is_on(c)]
                trig = [c for c in live if str(c.get("m_IsTrigger", "0")) == "1"]
                solid = [c for c in live if str(c.get("m_IsTrigger", "0")) != "1"]
                a_go = Anchor(file=rel, file_id=g.id, object=g.name, component=k.name, script=k.name, line=d.line)
                ev = {"script": k.name, "colliders": [{"type": c.type, "file_id": c.file_id, "isTrigger": c.get("m_IsTrigger"), "enabled": c.get("m_Enabled")} for c in cols]}
                if not cols:
                    out.append(Finding("static.callback_without_collider", "static", "warning", a_go,
                                       f"'{g.name}' has {k.name} with collision/trigger callbacks but no 2D collider.", ev))
                    continue
                if not live:
                    c0 = eff[0] if eff else cols[0]
                    out.append(Finding("static.callback_collider_disabled", "static", "warning",
                                       Anchor(file=rel, file_id=c0.file_id, object=g.name, component=c0.type, field="m_Enabled", line=c0.line),
                                       f"'{g.name}' has {k.name} callbacks but all its 2D colliders are disabled.", ev))
                    continue
                # a flag that picks the callback kind (e.g. m_UseOnTriggerEnter2D)
                flag = next((f for f in ix.fields(k) if f.type == "bool" and re.search(r"trigger", f.name, re.I) and f.serialized), None)
                if has_t and has_c and flag is not None and flag.name in d.data:
                    want_trigger = str(d.get(flag.name)) == "1"
                    if want_trigger and not trig:
                        c0 = live[0]
                        out.append(Finding("static.trigger_flag_mismatch", "static", "warning",
                                           Anchor(file=rel, file_id=c0.file_id, object=g.name, component=c0.type, field="m_IsTrigger", line=c0.line),
                                           f"'{g.name}': {k.name}.{flag.name} is on but none of its colliders is a trigger.", ev))
                    elif (not want_trigger) and not solid:
                        c0 = live[0]
                        out.append(Finding("static.trigger_flag_mismatch", "static", "warning",
                                           Anchor(file=rel, file_id=c0.file_id, object=g.name, component=c0.type, field="m_IsTrigger", line=c0.line),
                                           f"'{g.name}': {k.name}.{flag.name} is off but all its colliders are triggers.", ev))
                    continue
                if has_t and not has_c and not trig:
                    c0 = solid[0]
                    out.append(Finding("static.trigger_callback_mismatch", "static", "warning",
                                       Anchor(file=rel, file_id=c0.file_id, object=g.name, component=c0.type, field="m_IsTrigger", line=c0.line),
                                       f"'{g.name}' has {k.name}.OnTrigger*2D but its collider {c0.type} is not a trigger (m_IsTrigger 0).", ev))
                if has_c and not has_t and not solid:
                    c0 = trig[0]
                    out.append(Finding("static.collision_callback_mismatch", "static", "warning",
                                       Anchor(file=rel, file_id=c0.file_id, object=g.name, component=c0.type, field="m_IsTrigger", line=c0.line),
                                       f"'{g.name}' has {k.name}.OnCollision*2D but its collider {c0.type} is a trigger (m_IsTrigger 1).", ev))
    return out


# --- Animator -------------------------------------------------------------------------------


def _controller_info(project: Project, anim: Doc, af_rel: str):
    ref = anim.ref("m_Controller")
    if not ref or ref.is_null or not ref.guid:
        return None
    path = project.guid_path.get(ref.guid)
    if not path or not path.endswith((".controller", ".overrideController")):
        return None
    caf = project.asset(path)
    if not caf:
        return None
    params, states = {}, set()
    for d in caf.docs:
        if d.type == "AnimatorController":
            for p in d.get("m_AnimatorParameters", []) or []:
                if isinstance(p, dict):
                    params[str(p.get("m_Name", ""))] = _PTYPE_NAME.get(str(p.get("m_Type")), "?")
        elif d.type == "AnimatorState":
            states.add(str(d.get("m_Name", "")))
    if path.endswith(".overrideController"):
        return None
    return path, params, states


def _animator(project: Project, ix: CodeIndex, graphs) -> list[Finding]:
    sites: dict[tuple, dict] = {}
    for rel, (af, gos) in graphs.items():
        for g in gos.values():
            for d in g.comps:
                k = script_class(ix, d) if d.class_id == 114 and not d.stripped else None
                if k is None:
                    continue
                for kc in ix.chain(k):
                    src = ix.sources.get(kc.file)
                    if not src:
                        continue
                    for m in kc.methods:
                        if not m.body:
                            continue
                        body = src.code_s[m.body[0]:m.body[1]]
                        for mm in _ANIM_CALL.finditer(body):
                            recv, call, name = mm.group(1), mm.group(2), mm.group(3)
                            anim = _resolve_animator(project, ix, kc, k, recv, d, af, g)
                            if anim is None:
                                continue
                            info = _controller_info(project, anim, rel)
                            if info is None:
                                continue
                            ln = src.line_of(m.body[0] + mm.start())
                            key = (kc.file, ln, call, name)
                            s = sites.setdefault(key, {"cls": kc.name, "m": m.name, "infos": []})
                            s["infos"].append((info, rel, g, anim))
    out = []
    STATS["animator_sites_resolved"] = len(sites)
    for (file, ln, call, name), s in sites.items():
        bad = []
        for info, rel, g, anim in s["infos"]:
            path, params, states = info
            if call in ("Play", "CrossFade", "CrossFadeInFixedTime"):
                if name not in states and not any(name.startswith(x) for x in ()):
                    bad.append(f"no state '{name}' in {path}")
            elif name not in params:
                bad.append(f"no parameter '{name}' in {path}")
            elif _ANIM_PTYPE[call] != params[name] and not (call == "SetFloat" and params[name] == "Float"):
                bad.append(f"parameter '{name}' in {path} is {params[name]}, {call} needs {_ANIM_PTYPE[call]}")
        if bad:
            kind = "state" if call in ("Play", "CrossFade", "CrossFadeInFixedTime") else "parameter"
            first = s["infos"][0]
            out.append(Finding("static.animator_name_mismatch", "static", "error",
                               Anchor(file=file, script=s["cls"], method=s["m"], line=ln),
                               f"{s['cls']}.{s['m']} calls {call}(\"{name}\") but the controller has no matching {kind}: {bad[0]}.",
                               {"call": call, "name": name, "problems": sorted(set(bad))[:5], "instances": len(s["infos"]),
                                "example_object": first[2].name, "example_file": first[1]}))
    return out


def _resolve_animator(project, ix, kc, k, recv: str, d: Doc, af, g: GO):
    recv = recv.replace("this.", "").strip()
    if re.fullmatch(r"GetComponent<Animator>\(\)", recv):
        a = g.of_type("Animator")
        return a[0] if a else None
    name = recv.split(".")[-1]
    f = next((x for x in ix.fields(k) if x.name == name and x.type == "Animator"), None)
    if f is None:
        prop = name in ix.props(k)
        return None if not prop else None
    r = d.ref(name)
    if not r or r.is_null or not r.local:
        return None
    tgt = af.by_id.get(r.file_id)
    return tgt if tgt is not None and tgt.type == "Animator" else None


# --- empty serialized fields -----------------------------------------------------------------


def _null_fields(project: Project, ix: CodeIndex, graphs) -> list[Finding]:
    out: list[Finding] = []
    for rel, (af, gos) in graphs.items():
        for d in af.docs:
            if d.class_id != 114 or d.stripped:
                continue
            k = script_class(ix, d)
            if k is None:
                continue
            r = d.ref("m_GameObject")
            go = gos.get(r.file_id) if r else None
            if go is not None and str(go.doc.get("m_IsActive", "1")) == "0" and rel.endswith(".unity"):
                pass
            for f in ix.fields(k):
                if not f.serialized or f.name not in d.data:
                    continue
                v = d.ref(f.name)
                STATS["serialized_fields_seen"] = STATS.get("serialized_fields_seen", 0) + 1
                if v is None or not v.is_null:
                    continue
                site = _deref_site(ix, k, f.name)
                if site is None:
                    continue
                mname, certain, ln, file = site
                obj = go.name if go else ""
                out.append(Finding("static.null_field_dereferenced", "static", "warning" if certain else "info",
                                   Anchor(file=rel, file_id=d.file_id, object=obj, component=k.name, field=f.name, line=d.line, script=k.name),
                                   f"'{obj}' leaves {k.name}.{f.name} empty, but {mname} uses it without a null check ({file.rsplit('/', 1)[-1]}:{ln}).",
                                   {"code_file": file, "code_line": ln, "method": mname}))
    return out


def _deref_site(ix: CodeIndex, k, field: str):
    chain = ix.chain(k)
    all_code = "\n".join(ix.sources[c.file].code for c in chain if c.file in ix.sources)
    # assigned in code anywhere in the class chain: the asset value may be overwritten
    if re.search(rf"(?<![\w\.])(?:this\.)?{re.escape(field)}\s*(?:=(?!=)|\+=)", all_code) or re.search(rf"\b(?:out|ref)\s+{re.escape(field)}\b", all_code):
        return None
    for kc in chain:
        src = ix.sources.get(kc.file)
        if not src:
            continue
        for m in kc.methods:
            if not m.body or not (m.name in LIFECYCLE or _TRIG.match(m.name) or _COLL.match(m.name)):
                continue
            body = src.code[m.body[0]:m.body[1]]
            deref = re.search(rf"(?<![\w\.])(?:this\.)?{re.escape(field)}\s*(?:\.|\[)", body)
            if not deref:
                continue
            guard = re.search(rf"\b{re.escape(field)}\s*(?:!=|==)\s*null|null\s*(?:!=|==)\s*{re.escape(field)}|!\s*{re.escape(field)}\b|\b{re.escape(field)}\s*\?\.|if\s*\(\s*{re.escape(field)}\s*\)|{re.escape(field)}\s*\?|{re.escape(field)}\s*&&|&&\s*{re.escape(field)}\b|\(bool\)\s*{re.escape(field)}|ReferenceEquals\([^)]*{re.escape(field)}", body)
            if guard:
                continue
            pos = m.body[0] + deref.start()
            top = _depth(src.code, m.body[0], pos) == 1
            certain = top and m.name in LIFECYCLE
            return m.name, certain, src.line_of(pos), kc.file
    return None


def _depth(code: str, start: int, pos: int) -> int:
    d = 0
    for ch in code[start:pos]:
        if ch == "{":
            d += 1
        elif ch == "}":
            d -= 1
    return d
