"""Cross-reference smells in C#: events nobody raises, private members nobody uses."""

from __future__ import annotations

import re

from ..evidence import Anchor, Finding
from .codeindex import CodeIndex
from .contracts import LIFECYCLE
from .messages import MESSAGES

_EVENT = re.compile(r"\bevent\s+[\w\.<>,\s\[\]]+?\s+(\w+)\s*(?:;|=|\{)")


def check(ix: CodeIndex) -> list[Finding]:
    out: list[Finding] = []
    text = ix.all_text
    # events subscribed to but never raised
    for rel, classes in ix.by_file.items():
        src = ix.sources[rel]
        for m in _EVENT.finditer(src.code):
            name = m.group(1)
            subs = len(re.findall(rf"\b{name}\s*\+=", text))
            raised = len(re.findall(rf"\b{name}\s*\(|\b{name}\s*\?\s*\.\s*Invoke|\b{name}\s*\.\s*Invoke|\b{name}\s*\.\s*BeginInvoke", text))
            decl_calls = 0
            if subs and not raised:
                line = src.line_of(m.start(1))
                cls = next((c.name for c in classes if c.span[0] <= m.start() <= c.span[1]), "")
                out.append(Finding("static.event_never_raised", "static", "warning", Anchor(file=rel, script=cls, line=line),
                                   f"Event {cls}.{name} is subscribed to ({subs}x) but nothing in the project raises it.",
                                   {"event": name, "subscriptions": subs}))
    # private methods and fields nobody uses
    for rel, classes in ix.by_file.items():
        src = ix.sources[rel]
        for c in classes:
            if c.kind != "class":
                continue
            for m in c.methods:
                mods = m.mods.split()
                if "public" in mods or "protected" in mods or "internal" in mods or "override" in mods or "virtual" in mods or "abstract" in mods:
                    continue
                if m.name in MESSAGES or m.name in LIFECYCLE or m.name == c.name or m.name.startswith(("On", "get_", "set_")) and m.name in MESSAGES:
                    continue
                uses = len(re.findall(rf"\b{re.escape(m.name)}\b", text))
                declared = sum(1 for k in ix.classes.values() for mm in k.methods if mm.name == m.name)
                if uses <= declared and not re.search(rf'"{re.escape(m.name)}"', src.code_s) and not re.search(rf'"{re.escape(m.name)}"', _all_strings(ix)):
                    out.append(Finding("static.unused_private_method", "static", "info",
                                       Anchor(file=rel, script=c.name, method=m.name, line=m.line),
                                       f"{c.name}.{m.name} is private and nothing calls it.", {}))
            for f in c.fields:
                if f.serialized or "const" in f.mods or "public" in f.mods or "protected" in f.mods or "internal" in f.mods:
                    continue
                occ = [mm for mm in re.finditer(rf"(?<![\w\.])(?:this\.)?{re.escape(f.name)}\b", ix.sources[rel].code)]
                reads = 0
                for mm in occ:
                    tail = src.code[mm.end():mm.end() + 4]
                    if re.match(r"\s*(=(?!=)|\+=|-=|\*=|/=)", tail):
                        continue
                    reads += 1
                if len(occ) > 1 and reads <= 1 and not _is_declaration_only(src.code, occ, f.name):
                    pass
                writes = len(occ) - reads
                if reads == 1 and writes >= 1 and _decl_is_read(src.code, f.name, f.line, src):
                    out.append(Finding("static.field_never_read", "static", "info",
                                       Anchor(file=rel, script=c.name, line=f.line),
                                       f"Private field {c.name}.{f.name} is assigned but never read.", {"field": f.name}))
    return out


_STR_CACHE: dict[int, str] = {}


def _all_strings(ix: CodeIndex) -> str:
    k = id(ix)
    if k not in _STR_CACHE:
        _STR_CACHE.clear()
        _STR_CACHE[k] = "\n".join(s.code_s for s in ix.sources.values())
    return _STR_CACHE[k]


def _is_declaration_only(code, occ, name) -> bool:
    return False


def _decl_is_read(code: str, name: str, line: int, src) -> bool:
    """True when the only 'read' of the name is its own declaration line (no reads in the class)."""
    n = 0
    for mm in re.finditer(rf"(?<![\w\.])(?:this\.)?{re.escape(name)}\b", code):
        if src.line_of(mm.start()) == line:
            continue
        if re.match(r"\s*(=(?!=)|\+=|-=|\*=|/=)", code[mm.end():mm.end() + 4]):
            continue
        n += 1
    return n == 0


def disabled_scripts(project, ix) -> list[Finding]:
    """A MonoBehaviour switched off in the asset although its class lives on Start/Update/callbacks."""
    from .graph import build, script_class
    out: list[Finding] = []
    live = ("Start", "Update", "FixedUpdate", "LateUpdate", "OnEnable")
    for af in project.all_assets():
        if not af.rel.endswith((".prefab", ".unity")):
            continue
        gos = build(af)
        for g in gos.values():
            for d in g.comps:
                if d.class_id != 114 or d.stripped or str(d.get("m_Enabled", "1")) != "0":
                    continue
                k = script_class(ix, d)
                if k is None or not ix.is_unity(k):
                    continue
                names = {m.name for m in ix.methods(k)}
                hit = sorted(n for n in names if n in live or n.startswith(("OnTrigger", "OnCollision", "OnMouse")))
                if hit and ix.external_base(k) in ("MonoBehaviour", None) or hit and "MonoBehaviour" in {b for c in ix.chain(k) for b in c.bases}:
                    out.append(Finding("static.script_disabled", "static", "info",
                                       Anchor(file=af.rel, file_id=d.file_id, object=g.name, component=k.name, field="m_Enabled", line=d.line, script=k.name),
                                       f"'{g.name}' has {k.name} switched off (m_Enabled 0), so its {', '.join(hit[:3])} never run.",
                                       {"methods": hit}))
    return out
