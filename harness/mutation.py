"""Mutation engine for code (C#) and assets (Unity YAML).

Each operator applies one fault at a named site and returns the fault location it created,
which becomes part of the task's ground-truth set. Operators are grouped into families so the
dev and test task sets can use disjoint families (plan: "Nhóm toán tử mutation của tập dev và
tập test tách biệt hoàn toàn").
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .backends import asset_ops

REL_FLIP = {"<=": ">", ">=": "<", "<": ">=", ">": "<=", "==": "!=", "!=": "=="}
REL_RE = re.compile(r"(<=|>=|==|!=|(?<![<>=])<(?![<=])|(?<![<>=-])>(?![>=]))")
METHOD_RE = re.compile(r"^\s*(?:public|private|protected|internal)[^=;(]*\s(\w+)\s*\([^;]*\)\s*$")
CLASS_RE = re.compile(r"\b(?:class|struct)\s+(\w+)")

CODE_FAMILIES = {
    "relational_flip": "F1-logic",
    "remove_conjunct": "F1-logic",
    "remove_if_branch": "F1-logic",
    "return_constant": "F2-value",
    "remove_clamp": "F2-value",
    "delete_statement": "F3-statement",
}
ASSET_FAMILIES = {
    "remove_component": "A1-structure",
    "null_reference": "A1-structure",
    "set_scalar": "A2-value",
}


class MutationError(ValueError):
    pass


@dataclass
class FaultLocation:
    kind: str                 # code | asset
    file: str
    symbol: str | None = None     # Class.Method for code
    object: str | None = None     # GameObject name for asset
    component: str | None = None
    field: str | None = None

    def to_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items() if v is not None}


def _once(text: str, anchor: str, file: str) -> int:
    n = text.count(anchor)
    if n != 1:
        raise MutationError(f"anchor must occur exactly once in {file}, found {n}: {anchor!r}")
    return text.index(anchor)


def enclosing_symbol(text: str, pos: int) -> str | None:
    before = text[:pos].splitlines()
    method = None
    for line in reversed(before):
        m = METHOD_RE.match(line)
        if m and method is None:
            method = m.group(1)
        c = CLASS_RE.search(line)
        if c:
            return f"{c.group(1)}.{method}" if method else c.group(1)
    return method


def changed_symbol(before: str, after: str) -> str | None:
    """Symbol enclosing the first character where two versions of a C# file differ.
    Using the start of an edit's 'old' string is wrong when the model includes the method
    signature in 'old' (common with small models): the scan then finds the previous method."""
    i = 0
    n = min(len(before), len(after))
    while i < n and before[i] == after[i]:
        i += 1
    # include the whole current line so a change on a signature line maps to that method
    line_end = after.find("\n", i)
    probe = after[: (len(after) if line_end < 0 else line_end)]
    return enclosing_symbol(probe, len(probe))


def mutate_code(ws: Path, spec: dict) -> tuple[FaultLocation, dict]:
    """Returns the fault location and the exact (mutated, original) snippet for the gold fix."""
    op, file, anchor = spec["operator"], spec["file"], spec["anchor"]
    path = ws / file
    text = path.read_text(encoding="utf-8")
    pos = _once(text, anchor, file)
    if op == "relational_flip":
        m = REL_RE.search(anchor)
        if not m:
            raise MutationError("no relational operator in anchor")
        new = anchor[:m.start()] + REL_FLIP[m.group(1)] + anchor[m.end():]
    elif op == "remove_conjunct":
        new = re.sub(r"\b[!\w.()]+\s*&&\s*", "", anchor, count=1)
    elif op == "return_constant":
        new = re.sub(r"return\s+[^;]+;", f"return {spec.get('value', '0')};", anchor, count=1)
    elif op == "remove_clamp":
        new = re.sub(r"Math\.Max\(\s*0\s*,\s*(.+)\)(;?)$", r"\1\2", anchor.rstrip(), count=1)
    elif op == "delete_statement":
        new = spec.get("keep", "")
    elif op == "remove_if_branch":
        new = spec["keep"]
    else:
        raise MutationError(f"unknown code operator {op}")
    if new == anchor:
        raise MutationError(f"operator {op} did not change the anchor")
    mutated_text = text[:pos] + new + text[pos + len(anchor):]
    path.write_text(mutated_text, encoding="utf-8", newline="\n")
    loc = FaultLocation("code", file, symbol=enclosing_symbol(text, pos))
    # gold fix = an edit whose 'old' is unique in the mutated file; widen with context lines if needed
    start, end = pos, pos + len(new)
    while mutated_text.count(mutated_text[start:end]) != 1 or not mutated_text[start:end].strip():
        start = mutated_text.rfind("\n", 0, max(0, start - 1)) + 1 if start > 0 else 0
        nxt = mutated_text.find("\n", end + 1)
        end = len(mutated_text) if nxt < 0 else nxt
        if start == 0 and end == len(mutated_text):
            break
    old = mutated_text[start:end]
    fixed = mutated_text[start:pos] + anchor + mutated_text[pos + len(new):end]
    return loc, {"file": file, "mutated": old, "original": fixed}


def mutate_asset(ws: Path, spec: dict) -> tuple[FaultLocation, dict]:
    """Applies an asset fault through the same structured ops the agent's tools use.
    Returns the fault location and the inverse operation (the gold fix)."""
    from .unity_yaml import UnityFile
    from .unity_index import UnityIndex

    op, asset, obj, comp = spec["operator"], spec["asset"], spec["object"], spec["component"]
    idx = UnityIndex.build(ws)
    uf = UnityFile.load(ws / asset)
    s = idx.script_for_class(comp)
    if s is None:
        raise MutationError(f"no script for component {comp}")
    if op == "remove_component":
        doc = uf.component(obj, s.guid)
        fields = {k: v for k, v in doc.fields().items() if not k.startswith("m_")}
        asset_ops.apply(ws, {"op": "remove_component", "asset": asset, "object": obj, "component": comp})
        # the gold fix uses the same tool an agent has; non-default values would need asset_set_field
        inverse = {"op": "add_component", "asset": asset, "object": obj, "component": comp}
        return FaultLocation("asset", asset, object=obj, component=comp), inverse
    if op == "null_reference":
        field = spec["field"]
        doc = uf.component(obj, s.guid)
        old = doc.get(field)
        doc.set(field, "{fileID: 0}")
        uf.save()
        tguid = re.search(r"guid: ([0-9a-f]{32})", old or "")
        target = idx.guid_to_path.get(tguid.group(1)) if tguid else None
        inverse = {"op": "set_reference", "asset": asset, "object": obj, "component": comp, "field": field,
                   "target_asset": target, "target_component": spec.get("target_component")}
        return FaultLocation("asset", asset, object=obj, component=comp, field=field), inverse
    if op == "set_scalar":
        field = spec["field"]
        doc = uf.component(obj, s.guid)
        old = doc.set(field, str(spec["value"]))
        uf.save()
        inverse = {"op": "set_field", "asset": asset, "object": obj, "component": comp, "field": field, "value": old}
        return FaultLocation("asset", asset, object=obj, component=comp, field=field), inverse
    raise MutationError(f"unknown asset operator {op}")


def enumerate_code_sites(ws: Path, roots: tuple[str, ...] = ("Assets/Scripts/Core",)) -> list[dict]:
    """Candidate sites for generating more mutants (dev/test sets beyond the pilot)."""
    sites = []
    for root in roots:
        for f in sorted((ws / root).rglob("*.cs")):
            rel = f.relative_to(ws).as_posix()
            text = f.read_text(encoding="utf-8")
            for line in text.splitlines():
                s = line.strip()
                if s.startswith(("//", "///", "using", "namespace", "public static", "public sealed", "public enum")):
                    continue
                if text.count(line) != 1:
                    continue
                if REL_RE.search(s) and ("return" in s or s.startswith("if")) and "=>" not in s:
                    sites.append({"operator": "relational_flip", "file": rel, "anchor": line})
                if "&&" in s:
                    sites.append({"operator": "remove_conjunct", "file": rel, "anchor": line})
                if re.match(r"return\s+[^;]+;", s) and not re.match(r"return\s*(true|false|0|null);", s):
                    sites.append({"operator": "return_constant", "file": rel, "anchor": line, "value": "0"})
                if "Math.Max(0," in s:
                    sites.append({"operator": "remove_clamp", "file": rel, "anchor": line})
    return sites
