"""Code-asset index of a Unity project (the Unity Insight idea, reduced to what the pilot needs).

Links: C# class <-> script file <-> script GUID <-> components in prefabs/scenes <-> serialized
fields and their current values <-> object references between assets.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .unity_yaml import REF, UnityFile, UnityYamlError

ASSET_EXTS = {".prefab", ".unity", ".asset"}
CLASS_RE = re.compile(r"\b(?:class|struct)\s+([A-Za-z_]\w*)")
FIELD_RE = re.compile(
    r"^\s*(?:\[[^\]]*SerializeField[^\]]*\]\s*)?(public|private|protected|internal)?\s*"
    r"(?:readonly\s+)?([\w<>\[\],\. ]+?)\s+([a-zA-Z_]\w*)\s*(?:=[^;]*)?;", re.M)
GUID_RE = re.compile(r"^guid: ([0-9a-f]{32})", re.M)


@dataclass
class ScriptInfo:
    path: str
    guid: str | None
    classes: list[str]
    serialized_fields: list[str]


@dataclass
class ComponentUse:
    asset: str
    object: str
    component: str  # class name or built-in type
    file_id: int
    fields: dict[str, str]


@dataclass
class UnityIndex:
    root: Path
    scripts: dict[str, ScriptInfo] = field(default_factory=dict)  # by path
    guid_to_path: dict[str, str] = field(default_factory=dict)
    uses: list[ComponentUse] = field(default_factory=list)
    asset_refs: list[tuple[str, str, str, str]] = field(default_factory=list)  # (asset, object.comp.field, target path, target fid)
    broken_assets: dict[str, str] = field(default_factory=dict)

    @classmethod
    def build(cls, root: Path | str) -> "UnityIndex":
        root = Path(root)
        idx = cls(root)
        assets_dir = root / "Assets"
        for meta in assets_dir.rglob("*.meta"):
            m = GUID_RE.search(meta.read_text(encoding="utf-8", errors="replace"))
            if m:
                target = meta.with_suffix("")
                idx.guid_to_path[m.group(1)] = target.relative_to(root).as_posix()
        for cs in assets_dir.rglob("*.cs"):
            rel = cs.relative_to(root).as_posix()
            text = cs.read_text(encoding="utf-8", errors="replace")
            meta = cs.with_name(cs.name + ".meta")
            g = GUID_RE.search(meta.read_text()) if meta.exists() else None
            idx.scripts[rel] = ScriptInfo(rel, g.group(1) if g else None, CLASS_RE.findall(text),
                                          _serialized_fields(text))
        for p in assets_dir.rglob("*"):
            if p.suffix in ASSET_EXTS:
                idx._index_asset(p)
        return idx

    def _index_asset(self, p: Path) -> None:
        rel = p.relative_to(self.root).as_posix()
        try:
            uf = UnityFile.load(p)
        except (UnityYamlError, UnicodeDecodeError) as e:
            self.broken_assets[rel] = str(e)
            return
        for go in uf.game_objects():
            name = go.get("m_Name") or "?"
            for comp in uf.components_of(go):
                cname = comp.type_name
                g = uf.script_guid(comp)
                if g:
                    spath = self.guid_to_path.get(g)
                    info = self.scripts.get(spath) if spath else None
                    cname = (info.classes[0] if info and info.classes else f"<missing script {g}>")
                fields = {k: v for k, v in comp.fields().items() if not k.startswith("m_")}
                self.uses.append(ComponentUse(rel, name, cname, comp.file_id, fields))
                for fname, fid, tguid in comp.refs():
                    if fname.startswith("m_") or fid == 0 and tguid is None:
                        continue
                    target = self.guid_to_path.get(tguid, f"<guid {tguid}>") if tguid else rel
                    self.asset_refs.append((rel, f"{name}.{cname}.{fname}", target, str(fid)))

    # --- queries -------------------------------------------------------------------------
    def script_for_class(self, cls_name: str) -> ScriptInfo | None:
        for s in self.scripts.values():
            if cls_name in s.classes:
                return s
        return None

    def uses_of(self, cls_name: str) -> list[ComponentUse]:
        return [u for u in self.uses if u.component == cls_name]

    def objects_named(self, name: str) -> list[tuple[str, list[ComponentUse]]]:
        out: dict[str, list[ComponentUse]] = {}
        for u in self.uses:
            if u.object == name:
                out.setdefault(u.asset, []).append(u)
        return list(out.items())

    def asset_objects(self) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {}
        for u in self.uses:
            out.setdefault(u.asset, [])
            if u.object not in out[u.asset]:
                out[u.asset].append(u.object)
        return out

    def describe(self, query: str, max_lines: int = 40) -> str:
        """Human-readable answer for the find_references tool."""
        q = query.strip()
        lines: list[str] = []
        if "." in q and not q.endswith((".cs", ".prefab", ".unity")):
            cls_name, fname = q.split(".", 1)
            s = self.script_for_class(cls_name)
            if s:
                lines.append(f"script {s.path} declares {cls_name}")
            for u in self.uses_of(cls_name):
                if fname in u.fields:
                    lines.append(f"{u.asset}: object '{u.object}' component {cls_name}.{fname} = {u.fields[fname]}")
        elif q.endswith((".prefab", ".unity")):
            for asset, where, target, fid in self.asset_refs:
                if target == q:
                    lines.append(f"{asset}: {where} -> {q}")
            for u in self.uses:
                if u.asset == q:
                    lines.append(f"{q} contains '{u.object}' with {u.component} {u.fields if u.fields else ''}".rstrip())
        else:
            s = self.script_for_class(q)
            if s:
                lines.append(f"script {s.path} (guid {s.guid}) declares {q}; serialized fields: {', '.join(s.serialized_fields) or '-'}")
                for u in self.uses_of(q):
                    lines.append(f"used in {u.asset}: object '{u.object}' fields {u.fields}")
            for asset, comps in self.objects_named(q):
                lines.append(f"{asset}: GameObject '{q}' has components {[c.component for c in comps]}")
            for path, info in self.scripts.items():
                if q in self._read(path) and (not s or path != s.path):
                    lines.append(f"code reference in {path}")
        if not lines:
            return f"no references found for '{q}'"
        if len(lines) > max_lines:
            lines = lines[:max_lines] + [f"... {len(lines) - max_lines} more"]
        return "\n".join(lines)

    def _read(self, rel: str) -> str:
        return (self.root / rel).read_text(encoding="utf-8", errors="replace")


def _serialized_fields(text: str) -> list[str]:
    out = []
    for line in text.splitlines():
        s = line.strip()
        if "SerializeField" in s or (s.startswith("public ") and "(" not in s and "=>" not in s
                                      and "{" not in s and " class " not in f" {s}" and "const" not in s
                                      and "static" not in s):
            m = FIELD_RE.match(s)
            if m:
                out.append(m.group(3))
    return out
