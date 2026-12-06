"""Small, typed edits on Unity's text YAML, each reporting where it changed the asset.

Used to inject faults into a base project (the RedRunner task set): every edit is applied to a
file's text and returns the new text plus a `Location`, the fault-location ground truth of the
task. The edits work on whole YAML documents (`--- !u!<class> &<fileID>`), never on raw line
numbers, and refuse to apply when their target is ambiguous.

The inverse of a fault is the pristine file, so no edit needs an explicit undo.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from dataclasses import field as dc_field
from typing import Any

_DOC = re.compile(r"(?m)^(?=--- !u!)")
_HEADER = re.compile(r"--- !u!(\d+) &(-?\d+)")


class EditError(ValueError):
    """The edit's target is missing or ambiguous."""


@dataclass(frozen=True)
class Location:
    """Where a fault lives: a file, and for assets the YAML document and field."""

    file: str
    kind: str  # "asset" or "code"
    file_id: str | None = None
    type: str | None = None  # "BoxCollider2D", "MonoBehaviour:Coin", ...
    object: str | None = None  # name of the GameObject that holds it
    field: str | None = None
    symbol: str | None = None  # code: Class.Method
    extra: dict[str, Any] = dc_field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {k: v for k, v in asdict(self).items() if v not in (None, {}, "")}


@dataclass(frozen=True)
class Doc:
    file_id: str
    class_id: int
    text: str

    @property
    def type(self) -> str:
        lines = self.text.split("\n", 2)
        return lines[1].rstrip(":") if len(lines) > 1 else ""


def documents(text: str) -> list[Doc]:
    out = []
    for part in _DOC.split(text):
        m = _HEADER.match(part)
        if m:
            out.append(Doc(m.group(2), int(m.group(1)), part))
    return out


def doc_by_id(text: str, file_id: str) -> Doc:
    found = [d for d in documents(text) if d.file_id == str(file_id)]
    if len(found) != 1:
        raise EditError(f"{len(found)} documents with fileID {file_id}")
    return found[0]


def script_docs(text: str, script_guid: str) -> list[Doc]:
    """MonoBehaviour documents whose m_Script is the given script."""
    return [
        d
        for d in documents(text)
        if d.type == "MonoBehaviour"
        and re.search(rf"m_Script: \{{fileID: 11500000, guid: {script_guid},", d.text)
    ]


def ref(doc: Doc, name: str) -> str:
    """The fileID a reference field of `doc` points to."""
    m = re.search(rf"(?m)^  {re.escape(name)}: \{{fileID: (-?\d+)\}}", doc.text)
    if not m:
        raise EditError(f"no local reference {name} in document {doc.file_id}")
    return m.group(1)


def game_object_of(text: str, doc: Doc) -> Doc:
    return doc_by_id(text, ref(doc, "m_GameObject"))


def object_name(text: str, doc: Doc) -> str:
    go = doc if doc.type == "GameObject" else game_object_of(text, doc)
    m = re.search(r"(?m)^  m_Name: (.*)$", go.text)
    return m.group(1).strip() if m else ""


def _replace_doc(text: str, old: Doc, new_text: str) -> str:
    if text.count(old.text) != 1:
        raise EditError(f"document {old.file_id} is not unique in the file")
    return text.replace(old.text, new_text)


def _location(
    path: str, text: str, doc: Doc, field_name: str | None, type_name: str | None = None
) -> Location:
    return Location(
        file=path,
        kind="asset",
        file_id=doc.file_id,
        type=type_name or doc.type,
        object=object_name(text, doc),
        field=field_name,
    )


def set_field(
    path: str, text: str, doc: Doc, name: str, value: str, type_name: str | None = None
) -> tuple[str, Location]:
    """Sets a top-level field of a document (`  name: value`).

    A flow value that Unity wrapped over several lines (`{fileID: 1, guid: ...,` then
    `    type: 3}`) is replaced whole, so no orphan continuation line is left behind.
    """
    pattern = re.compile(rf"(?m)^(  {re.escape(name)}: )(.*)$")
    found = list(pattern.finditer(doc.text))
    if len(found) != 1:
        raise EditError(f"field {name} not found once in document {doc.file_id}")
    m = found[0]
    end = m.end()
    old_value = m.group(2)
    while old_value.count("{") + old_value.count("[") > old_value.count(
        "}"
    ) + old_value.count("]"):
        nl = doc.text.find("\n", end + 1)
        if nl == -1 or not doc.text[end + 1 : end + 5] == "    ":
            raise EditError(
                f"unbalanced flow value of {name} in document {doc.file_id}"
            )
        old_value += " " + doc.text[end + 1 : nl].strip()
        end = nl
    new_doc = doc.text[: m.start()] + m.group(1) + value + doc.text[end:]
    if new_doc == doc.text:
        raise EditError(f"{name} already {value}")
    return _replace_doc(text, doc, new_doc), _location(path, text, doc, name, type_name)


def scale_field(
    path: str, text: str, doc: Doc, name: str, factor: float
) -> tuple[str, Location]:
    m = re.search(rf"(?m)^  {re.escape(name)}: (.*)$", doc.text)
    if not m:
        raise EditError(f"field {name} not found in document {doc.file_id}")
    return set_field(path, text, doc, name, f"{float(m.group(1)) * factor:g}")


def remove_component(path: str, text: str, doc: Doc) -> tuple[str, Location]:
    """Deletes a component document and its entry in its GameObject's component list."""
    go = game_object_of(text, doc)
    line = f"  - component: {{fileID: {doc.file_id}}}\n"
    if go.text.count(line) != 1:
        raise EditError(f"component {doc.file_id} not listed once on its GameObject")
    loc = _location(path, text, doc, None)
    text = _replace_doc(text, go, go.text.replace(line, ""))
    text = _replace_doc(text, doc_by_id(text, doc.file_id), "")
    return text, loc


def duplicate_component(path: str, text: str, doc: Doc) -> tuple[str, Location]:
    """Adds a second copy of a component to the same GameObject (a fault of commission)."""
    go = game_object_of(text, doc)
    line = f"  - component: {{fileID: {doc.file_id}}}\n"
    if go.text.count(line) != 1:
        raise EditError(f"component {doc.file_id} not listed once on its GameObject")
    new_id = str(int(doc.file_id) + 7919)
    while f"&{new_id}\n" in text or f"fileID: {new_id}}}" in text:
        new_id = str(int(new_id) + 7919)
    loc = _location(path, text, go, None, "GameObject")
    loc = Location(
        **{
            **loc.to_dict(),
            "extra": {
                "added_file_id": new_id,
                "copy_of": doc.file_id,
                "copy_type": doc.type,
            },
        }
    )
    copy = doc.text.replace(f"&{doc.file_id}", f"&{new_id}", 1)
    text = _replace_doc(text, doc, doc.text + copy)
    go = doc_by_id(text, go.file_id)
    text = _replace_doc(
        text,
        go,
        go.text.replace(line, line + f"  - component: {{fileID: {new_id}}}\n", 1),
    )
    return text, loc


def set_active(path: str, text: str, doc: Doc, active: bool) -> tuple[str, Location]:
    """Sets m_IsActive of the GameObject that holds `doc`."""
    go = doc if doc.type == "GameObject" else game_object_of(text, doc)
    return set_field(path, text, go, "m_IsActive", "1" if active else "0", "GameObject")


def remove_list_item(
    path: str, text: str, name: str, index: int
) -> tuple[str, Location]:
    """Removes the index-th item of a top-level list field (`  name:` followed by `  - ...` lines)."""
    lines = text.split("\n")
    starts = [i for i, line in enumerate(lines) if line == f"  {name}:"]
    if len(starts) != 1:
        raise EditError(f"list {name} not found once")
    items = []
    i = starts[0] + 1
    while i < len(lines) and lines[i].startswith("  - "):
        items.append(i)
        i += 1
    if not 0 <= index < len(items):
        raise EditError(f"list {name} has {len(items)} items, no item {index}")
    removed = lines.pop(items[index])
    owner = [d for d in documents(text) if f"\n  {name}:\n" in d.text][0]
    loc = Location(
        file=path,
        kind="asset",
        file_id=owner.file_id,
        type=owner.type,
        field=name,
        extra={"removed_item": removed.strip()[2:], "index": index},
    )
    return "\n".join(lines), loc


def add_prefab_override(
    path: str, text: str, target_file_id: str, prefab_guid: str, prop: str, value: str
) -> tuple[str, Location]:
    """Adds an override of `prop` on a prefab instance's component (scene or prefab file)."""
    instances = [
        d
        for d in documents(text)
        if d.type == "PrefabInstance" and f"guid: {prefab_guid}" in d.text
    ]
    if len(instances) != 1:
        raise EditError(f"{len(instances)} instances of prefab {prefab_guid}")
    inst = instances[0]
    anchor = "    m_Modifications:\n"
    if inst.text.count(anchor) != 1:
        raise EditError("prefab instance without one m_Modifications list")
    entry = (
        anchor
        + f"    - target: {{fileID: {target_file_id}, guid: {prefab_guid},\n        type: 3}}\n"
        + f"      propertyPath: {prop}\n      value: {value}\n      objectReference: {{fileID: 0}}\n"
    )
    loc = Location(
        file=path,
        kind="asset",
        file_id=inst.file_id,
        type="PrefabInstance",
        field=prop,
        extra={"target_file_id": target_file_id, "prefab_guid": prefab_guid},
    )
    return _replace_doc(text, inst, inst.text.replace(anchor, entry, 1)), loc


def replace_text(
    path: str,
    text: str,
    old: str,
    new: str,
    *,
    symbol: str | None = None,
    kind: str = "code",
) -> tuple[str, Location]:
    """Plain text replacement that must match exactly once (code, or an asset string)."""
    if text.count(old) != 1:
        raise EditError(f"{text.count(old)} matches for {old[:60]!r} in {path}")
    return text.replace(old, new), Location(file=path, kind=kind, symbol=symbol)
