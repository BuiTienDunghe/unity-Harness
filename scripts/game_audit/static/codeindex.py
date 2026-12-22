"""Project-wide index of C# classes (under the editor defines) and the script GUID -> class map."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import cs
from .project import Project

UNITY_BASES = {"MonoBehaviour", "ScriptableObject", "Behaviour", "Component", "StateMachineBehaviour"}


@dataclass
class CodeIndex:
    project: Project
    defines: frozenset[str]
    sources: dict[str, cs.Source] = field(default_factory=dict)
    classes: dict[str, cs.ClassInfo] = field(default_factory=dict)       # first class of that name
    by_file: dict[str, list[cs.ClassInfo]] = field(default_factory=dict)
    guid_class: dict[str, cs.ClassInfo] = field(default_factory=dict)
    all_text: str = ""

    @classmethod
    def build(cls, project: Project, defines: frozenset[str], skip_editor: bool = True) -> "CodeIndex":
        ix = cls(project, defines)
        chunks = []
        for rel in project.cs_paths():
            if rel.startswith("Assets/Tests/"):
                continue
            is_editor = "/Editor/" in "/" + rel
            try:
                src = cs.Source(rel, project.read(rel), defines)
            except Exception:  # a file the light parser chokes on must not stop the audit
                continue
            ix.sources[rel] = src
            if skip_editor and is_editor:
                continue
            chunks.append(src.code)
            ix.by_file[rel] = src.classes
            for c in src.classes:
                ix.classes.setdefault(c.name, c)
            g = project.path_guid.get(rel)
            if g:
                stem = rel.rsplit("/", 1)[-1][:-3]
                pick = next((c for c in src.classes if c.name == stem), None) or (src.classes[0] if src.classes else None)
                if pick:
                    ix.guid_class[g] = pick
        ix.all_text = "\n".join(chunks)
        return ix

    def chain(self, c: cs.ClassInfo) -> list[cs.ClassInfo]:
        out, seen, cur = [], set(), c
        while cur and cur.name not in seen:
            seen.add(cur.name)
            out.append(cur)
            nxt = next((self.classes[b] for b in cur.bases if b in self.classes and self.classes[b].kind == "class"), None)
            cur = nxt
        return out

    def external_base(self, c: cs.ClassInfo) -> str | None:
        """Name of the first non-project base type at the top of the chain (None if it is a plain class)."""
        top = self.chain(c)[-1]
        for b in top.bases:
            if b not in self.classes and not re.match(r"I[A-Z]", b):
                return b
        return None

    def is_unity(self, c: cs.ClassInfo) -> bool:
        return self.external_base(c) is not None

    def methods(self, c: cs.ClassInfo) -> list[cs.Method]:
        return [m for k in self.chain(c) for m in k.methods]

    def fields(self, c: cs.ClassInfo) -> list[cs.Field_]:
        return [f for k in self.chain(c) for f in k.fields]

    def props(self, c: cs.ClassInfo) -> set[str]:
        return {p for k in self.chain(c) for p in k.props}

    def called_somewhere(self, name: str) -> bool:
        return len(re.findall(rf"\b{re.escape(name)}\s*[\(<]", self.all_text)) > len(
            [1 for c in self.classes.values() for m in c.methods if m.name == name])
