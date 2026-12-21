"""GameObject / component view of one Unity YAML file."""

from __future__ import annotations

from dataclasses import dataclass, field

from .codeindex import CodeIndex
from .project import COLLIDERS_2D, AssetFile, Doc, Project


@dataclass
class GO:
    file: str
    doc: Doc
    comps: list[Doc] = field(default_factory=list)
    parent: str | None = None            # GameObject fileID of the parent
    children: list[str] = field(default_factory=list)

    @property
    def id(self) -> str:
        return self.doc.file_id

    @property
    def name(self) -> str:
        return str(self.doc.get("m_Name", ""))

    def of_type(self, t: str) -> list[Doc]:
        return [c for c in self.comps if c.type == t]


def build(af: AssetFile) -> dict[str, GO]:
    gos: dict[str, GO] = {}
    for d in af.docs:
        if d.class_id == 1 and not d.stripped:
            gos[d.file_id] = GO(af.rel, d)
    tf_go: dict[str, str] = {}
    for d in af.docs:
        if d.stripped or d.class_id == 1:
            continue
        r = d.ref("m_GameObject")
        if r and r.file_id in gos:
            gos[r.file_id].comps.append(d)
            if d.class_id in (4, 224):
                tf_go[d.file_id] = r.file_id
    for g in gos.values():
        for tf in g.comps:
            if tf.class_id in (4, 224):
                f = tf.ref("m_Father")
                if f and f.file_id in tf_go:
                    g.parent = tf_go[f.file_id]
                    gos[g.parent].children.append(g.id)
    return gos


def script_class(ix: CodeIndex, d: Doc):
    if d.class_id != 114:
        return None
    r = d.ref("m_Script")
    return ix.guid_class.get(r.guid) if r and r.guid else None


def is_on(d: Doc, key: str = "m_Enabled") -> bool:
    return str(d.get(key, "1")) != "0"


def colliders_for(g: GO, gos: dict[str, GO]) -> list[Doc]:
    """2D colliders that deliver events to this GameObject's scripts."""
    out = [c for c in g.comps if c.type in COLLIDERS_2D]
    if g.of_type("Rigidbody2D"):
        stack = list(g.children)
        while stack:
            k = gos.get(stack.pop())
            if k and not k.of_type("Rigidbody2D"):
                out += [c for c in k.comps if c.type in COLLIDERS_2D]
                stack += k.children
    return out
