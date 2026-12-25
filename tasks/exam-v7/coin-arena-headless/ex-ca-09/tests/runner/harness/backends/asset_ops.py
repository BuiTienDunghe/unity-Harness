"""Structured asset operations on Unity YAML (used by the headless backend, and as a
fallback when no Editor is available). The Unity backend performs the same operations
through the Editor (Assets/Editor/Harness/HarnessAssetOps.cs)."""
from __future__ import annotations

from pathlib import Path

from ..unity_index import UnityIndex
from ..unity_yaml import REF, UnityFile, UnityYamlError

ALLOWED = (".prefab", ".unity", ".asset")


def apply(workspace: Path, op: dict) -> str:
    kind = op.get("op")
    asset = str(op.get("asset", "")).replace("\\", "/")
    if not asset.endswith(ALLOWED):
        raise UnityYamlError(f"asset must be a .prefab/.unity/.asset path, got '{asset}'")
    path = workspace / asset
    if not path.exists():
        raise UnityYamlError(f"asset not found: {asset}")
    idx = UnityIndex.build(workspace)
    uf = UnityFile.load(path)
    obj = op.get("object")
    if kind == "add_component":
        comp = op["component"]
        s = idx.script_for_class(comp)
        if s is None or s.guid is None:
            raise UnityYamlError(f"no MonoBehaviour script declares class '{comp}'")
        go = uf.find_object(obj)
        if go is None:
            raise UnityYamlError(f"no GameObject '{obj}' in {asset}")
        if any(uf.script_guid(c) == s.guid for c in uf.components_of(go)):
            return f"'{obj}' already has {comp}; nothing changed"
        defaults = _defaults(workspace / s.path, s.serialized_fields)
        defaults.update({k: str(v) for k, v in (op.get("fields") or {}).items()})
        fid = uf.add_component(obj, s.guid, defaults)
        uf.save()
        return f"added {comp} (fileID {fid}) to '{obj}' in {asset} with {defaults}"
    if kind == "set_field":
        comp, fname, value = op["component"], op["field"], str(op["value"])
        doc = _component(uf, idx, obj, comp, asset)
        old = doc.set(fname, value)
        uf.save()
        return f"{asset}: {obj}.{comp}.{fname} {old} -> {value}"
    if kind == "set_reference":
        comp, fname = op["component"], op["field"]
        doc = _component(uf, idx, obj, comp, asset)
        target_asset = str(op.get("target_asset", "")).replace("\\", "/")
        target_comp = op.get("target_component")
        if not target_asset:
            raise UnityYamlError("set_reference needs target_asset (and target_component for component fields)")
        tpath = workspace / target_asset
        meta = tpath.with_name(tpath.name + ".meta")
        if not meta.exists():
            raise UnityYamlError(f"target asset not found: {target_asset}")
        tguid = next(l.split(":", 1)[1].strip() for l in meta.read_text().splitlines() if l.startswith("guid:"))
        tuf = UnityFile.load(tpath)
        target_obj = op.get("target_object") or (tuf.game_objects()[0].get("m_Name"))
        if target_comp:
            tdoc = _component(tuf, idx, target_obj, target_comp, target_asset)
            fid = tdoc.file_id
        else:
            go = tuf.find_object(target_obj)
            if go is None:
                raise UnityYamlError(f"no GameObject '{target_obj}' in {target_asset}")
            fid = go.file_id
        old = doc.set(fname, f"{{fileID: {fid}, guid: {tguid}, type: 3}}")
        uf.save()
        return f"{asset}: {obj}.{comp}.{fname} {old} -> {target_asset}:{target_obj}{'.' + target_comp if target_comp else ''}"
    if kind == "remove_component":
        comp = op["component"]
        s = idx.script_for_class(comp)
        if s is None or s.guid is None:
            raise UnityYamlError(f"no MonoBehaviour script declares class '{comp}'")
        uf.remove_component(obj, s.guid)
        uf.save()
        return f"removed {comp} from '{obj}' in {asset}"
    if kind == "inspect":
        return inspect(workspace, asset)
    raise UnityYamlError(f"unknown asset op '{kind}'")


def inspect(workspace: Path, asset: str) -> str:
    idx = UnityIndex.build(workspace)
    uf = UnityFile.load(workspace / asset)
    out = [f"{asset}:"]
    for go in uf.game_objects():
        out.append(f"  GameObject '{go.get('m_Name')}'")
        for c in uf.components_of(go):
            g = uf.script_guid(c)
            if g:
                sp = idx.guid_to_path.get(g)
                info = idx.scripts.get(sp) if sp else None
                name = info.classes[0] if info and info.classes else f"<missing script guid {g}>"
            else:
                name = c.type_name
            fields = {k: v for k, v in c.fields().items() if not k.startswith("m_") and k != "serializedVersion"}
            refs = {}
            for k, v in fields.items():
                m = REF.search(v)
                if m:
                    fid, tg = int(m.group(1)), m.group(2)
                    refs[k] = "None (unassigned)" if fid == 0 else (idx.guid_to_path.get(tg, "?") if tg else f"local &{fid}")
            fields.update(refs)
            out.append(f"    - {name} {fields if fields else ''}".rstrip())
        for line in _block_fields(uf, go):
            out.append(line)
    return "\n".join(out)


def _block_fields(uf: UnityFile, go) -> list[str]:
    out = []
    for c in uf.components_of(go):
        for key in ("coinPositions", "enemyPositions"):
            items = c.get_block(key)
            if items:
                out.append(f"      {key}: {items}")
    return out


def _component(uf: UnityFile, idx: UnityIndex, obj: str, comp: str, asset: str):
    s = idx.script_for_class(comp)
    if s is None or s.guid is None:
        raise UnityYamlError(f"no MonoBehaviour script declares class '{comp}'")
    go = uf.find_object(obj)
    if go is None:
        raise UnityYamlError(f"no GameObject '{obj}' in {asset}")
    for c in uf.components_of(go):
        if uf.script_guid(c) == s.guid:
            return c
    raise UnityYamlError(f"GameObject '{obj}' in {asset} has no {comp} component")


def _defaults(cs_path: Path, fields: list[str]) -> dict[str, str]:
    """Best-effort default values from field initializers (Unity does the same on AddComponent)."""
    import re
    text = cs_path.read_text(encoding="utf-8", errors="replace")
    out = {}
    for f in fields:
        m = re.search(rf"\b{re.escape(f)}\s*=\s*([^;]+);", text)
        v = m.group(1).strip() if m else "0"
        v = v.rstrip("fF") if re.fullmatch(r"-?\d+(\.\d+)?[fF]", v) else v
        if v in ("true", "false"):
            v = "1" if v == "true" else "0"
        if not re.fullmatch(r"-?\d+(\.\d+)?", v):
            v = "0"
        out[f] = v
    return out
