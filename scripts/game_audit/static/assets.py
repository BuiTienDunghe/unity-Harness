"""Asset structure checks: parse errors, missing scripts, dangling references, UnityEvent targets."""

from __future__ import annotations

from ..evidence import Anchor, Finding
from .codeindex import CodeIndex
from .project import COLLIDERS_2D, Doc, Project, is_builtin_guid, iter_refs

_YAML_TARGETS = (".prefab", ".unity", ".asset", ".controller", ".anim", ".mat", ".overrideController")


def _anchor(d: Doc, project: Project, fieldname: str | None = None, **kw) -> Anchor:
    return Anchor(file=d.file, file_id=d.file_id, component=d.type, field=fieldname, line=d.line, **kw)


def check(project: Project, ix: CodeIndex, only: set[str] | None = None) -> list[Finding]:
    out: list[Finding] = []
    seen_missing: set[tuple] = set()
    for af in project.all_assets():
        if only is not None and af.rel not in only:
            continue
        names = _go_names(af)
        for d, msg in af.errors:
            if d is None:
                out.append(Finding("static.yaml_parse_error", "static", "error", Anchor(file=af.rel), f"{af.rel}: {msg}", {}))
            elif msg.startswith("duplicate"):
                out.append(Finding("static.duplicate_file_id", "static", "error", _anchor(d, project, object=names.get(d.file_id)),
                                   f"{af.rel} has two documents with fileID {d.file_id}.", {}))
            else:
                out.append(Finding("static.yaml_parse_error", "static", "error", _anchor(d, project, object=names.get(d.file_id)),
                                   f"The {d.type} document {d.file_id} in {af.rel} is not valid YAML: {msg}.", {"detail": msg}))
        for d in af.docs:
            if d.stripped or d.error:
                continue
            obj = _owner_name(af, d, names)
            if d.class_id == 114:
                sref = d.ref("m_Script")
                if sref is None or sref.is_null:
                    out.append(Finding("static.missing_script", "static", "error", _anchor(d, project, "m_Script", object=obj),
                                       f"MonoBehaviour {d.file_id} on '{obj}' has no script assigned (missing script).", {}))
                elif sref.guid and sref.guid not in project.guid_path and sref.guid not in project.package_guids and not is_builtin_guid(sref.guid):
                    if not project.packages_found:
                        out.append(Finding("static.unresolved_guid", "static", "info", _anchor(d, project, "m_Script", object=obj),
                                           f"The script of '{obj}' (guid {sref.guid}) is not in Assets/ and no package folder was found to resolve it.", {"guid": sref.guid}))
                        continue
                    # a state-machine behaviour in a .controller is dropped with a warning, not a missing component
                    sev = "warning" if af.rel.endswith((".controller", ".asset")) else "error"
                    out.append(Finding("static.missing_script", "static", sev, _anchor(d, project, "m_Script", object=obj),
                                       f"The script of '{obj}' (guid {sref.guid}) does not exist in the project.", {"guid": sref.guid}))
            for path, r in iter_refs(d.data):
                if r.is_null:
                    continue
                if r.local:
                    if r.file_id not in af.by_id:
                        out.append(Finding("static.dangling_file_id", "static", "error", _anchor(d, project, path.split(".")[0], object=obj),
                                           f"'{obj}' {d.type}.{path} points to fileID {r.file_id}, which is not in {af.rel}.",
                                           {"field_path": path, "file_id_target": r.file_id}))
                    continue
                g = r.guid
                if g in project.guid_path:
                    tgt = project.guid_path[g]
                    if tgt.endswith(_YAML_TARGETS) and project.in_scope(tgt) and not r.file_id.startswith("10") or tgt.endswith((".prefab", ".controller")):
                        taf = project.asset(tgt) if tgt.endswith(_YAML_TARGETS) else None
                        if taf and taf.docs and r.file_id not in taf.by_id and not (r.file_id == "100100000" and tgt.endswith(".prefab")):
                            sev = "info" if "m_RemovedComponents" in path else "warning"
                            out.append(Finding("static.dangling_file_id", "static", sev, _anchor(d, project, path.split(".")[0], object=obj),
                                               f"'{obj}' {d.type}.{path} points to fileID {r.file_id} that does not exist in {tgt}.",
                                               {"field_path": path, "target": tgt, "file_id_target": r.file_id}))
                    continue
                if g in project.package_guids or is_builtin_guid(g):
                    continue
                if path == "m_Script":
                    continue   # reported above
                if not project.packages_found:
                    out.append(Finding("static.unresolved_guid", "static", "info", _anchor(d, project, path.split(".")[0], object=obj),
                                       f"'{obj}' {d.type}.{path} refers to guid {g}, not in Assets/; no package folder was found to resolve it.", {"guid": g}))
                    continue
                if (af.rel, d.file_id, g) in seen_missing:
                    continue
                seen_missing.add((af.rel, d.file_id, g))
                kind = "prefab" if path.startswith("m_SourcePrefab") else "asset"
                sev = "error" if kind == "prefab" else "warning"
                out.append(Finding("static.missing_asset_ref" if kind == "asset" else "static.missing_prefab", "static", sev,
                                   _anchor(d, project, path.split(".")[0], object=obj),
                                   f"'{obj}' {d.type}.{path} refers to {kind} guid {g}, which is not in the project.",
                                   {"field_path": path, "guid": g}))
            if d.class_id == 114:
                out.extend(_unity_events(project, ix, af, d, obj))
    return out


def _go_names(af) -> dict[str, str]:
    return {d.file_id: str(d.get("m_Name", "")) for d in af.docs if d.class_id == 1 and not d.stripped}


def _owner_name(af, d: Doc, names: dict[str, str]) -> str:
    if d.class_id == 1:
        return names.get(d.file_id, "")
    r = d.ref("m_GameObject")
    if r and r.file_id in names:
        return names[r.file_id]
    return str(d.get("m_Name", "")) or d.type


def _unity_events(project: Project, ix: CodeIndex, af, d: Doc, obj: str) -> list[Finding]:
    out = []
    calls = []
    _find_calls(d.data, "", calls)
    for path, call in calls:
        meth = str(call.get("m_MethodName", ""))
        tgt = call.get("m_Target")
        tref = tgt if isinstance(tgt, dict) else {}
        tid = str(tref.get("fileID", "0"))
        if not meth:
            continue
        if tid == "0":
            out.append(Finding("static.unityevent_null_target", "static", "warning", _anchor(d, project, path, object=obj),
                               f"'{obj}' {path} calls '{meth}' but its target is empty, so nothing happens.", {"method": meth}))
            continue
        tname = str(call.get("m_TargetAssemblyTypeName", "")).split(",")[0].split(".")[-1]
        cls = ix.classes.get(tname)
        if cls is None:
            td = af.by_id.get(tid)
            if td is not None and td.class_id == 114:
                sr = td.ref("m_Script")
                cls = ix.guid_class.get(sr.guid) if sr and sr.guid else None
        if cls is None:
            continue
        ms = [m for m in ix.methods(cls) if m.name == meth]
        if not ms and (meth.startswith("set_") or meth.startswith("get_")):
            nm = meth[4:]
            if nm in ix.props(cls) or any(f.name == nm for f in ix.fields(cls)):
                continue
        if not ms:
            out.append(Finding("static.unityevent_missing_method", "static", "error", _anchor(d, project, path, object=obj),
                               f"'{obj}' {path} calls {tname}.{meth}, but {tname} has no method '{meth}'.", {"method": meth, "class": tname}))
            continue
        mode = str(call.get("m_Mode", "1"))
        want = {"1": 0, "2": 1, "3": 1, "4": 1, "5": 1, "6": 1}.get(mode)
        if want is not None and not any(len(m.params) == want for m in ms):
            out.append(Finding("static.unityevent_signature", "static", "warning", _anchor(d, project, path, object=obj),
                               f"'{obj}' {path} calls {tname}.{meth} with argument mode {mode}, but no overload takes {want} parameter(s).",
                               {"method": meth, "mode": mode}))
    return out


def _find_calls(node, path: str, acc: list) -> None:
    if isinstance(node, dict):
        pc = node.get("m_PersistentCalls")
        if isinstance(pc, dict) and isinstance(pc.get("m_Calls"), list):
            for i, c in enumerate(pc["m_Calls"]):
                if isinstance(c, dict):
                    acc.append((f"{path}.m_PersistentCalls.m_Calls[{i}]".lstrip("."), c))
        for k, v in node.items():
            if k != "m_PersistentCalls":
                _find_calls(v, f"{path}.{k}" if path else k, acc)
