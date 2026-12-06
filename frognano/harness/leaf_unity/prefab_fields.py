"""Serialized field values of one object in a prefab, read from its YAML file.

`manage_prefabs get_info` of MCP for Unity lists a prefab's objects and their
component types, but no field values. Without them a model reads the prefab
as text: in the demo of 2026-12-06 Qwen3.5-4B searched a 12,568-line block
prefab in slices, read line 1450 where grep had said 147, and spent its 50
turns without finding the field. With a `target`, get_info now answers from
the file the Editor imports (`describe_object`): the object's place in the
hierarchy, its GameObject settings and every component with its serialized
fields, each with the line where it starts. Local references are resolved to
the component and object they point to, asset references to the asset path.

Nothing here runs in Unity or executes project code: it parses text (decided
2026-12-07, the tool set stays the same seven tools).
"""

from __future__ import annotations

import re
from pathlib import Path

from frognano.unity import yaml_edits as ye

_MAX_MATCHES = 3
_MAX_SUGGESTIONS = 10
_MAX_FIELDS = 40
_MAX_LIST_ITEMS = 3
_SKIPPED = frozenset(
    {
        "m_ObjectHideFlags",
        "m_CorrespondingSourceObject",
        "m_PrefabInstance",
        "m_PrefabAsset",
        "m_PrefabInternal",
        "m_PrefabParentObject",
        "m_GameObject",
        "m_Script",
        "m_Name",
        "m_EditorHideFlags",
        "m_EditorClassIdentifier",
        "serializedVersion",
    }
)
_COMPONENT = re.compile(r"(?m)^  - (?:component|\d+): \{fileID: (-?\d+)\}")
_FIELD = re.compile(r"^  ([A-Za-z_][\w]*):(?: (.*))?$")
_LOCAL_REF = re.compile(r"\{fileID: (-?\d+)\}")
_ASSET_REF = re.compile(r"\{fileID: (-?\d+), guid: ([0-9a-f]{32}), type: \d+\}")
_SCRIPT = re.compile(r"m_Script: \{fileID: \d+, guid: ([0-9a-f]{32}),")
# Built-in components whose many rendering settings would crowd out the rest:
# only these fields are shown. A ParticleSystem is not expanded at all.
_SHOWN_FIELDS = {
    "SpriteRenderer": (
        "m_Enabled",
        "m_Sprite",
        "m_Color",
        "m_FlipX",
        "m_FlipY",
        "m_DrawMode",
        "m_Size",
        "m_SortingLayer",
        "m_SortingOrder",
        "m_MaskInteraction",
    ),
    "ParticleSystemRenderer": ("m_Enabled",),
    "ParticleSystem": (),
}
_BUILT_IN_GUIDS = (
    "0000000000000000e000000000000000",
    "0000000000000000f000000000000000",
)
_MAX_INLINE_NESTED = 4


class GuidIndex:
    """Asset paths by GUID, from the .meta files under a project's Assets/."""

    def __init__(self, project: Path) -> None:
        self.project = Path(project)
        self._paths: dict[str, str] | None = None

    def path(self, guid: str) -> str | None:
        if self._paths is None:
            self._paths = {}
            for meta in (self.project / "Assets").rglob("*.meta"):
                try:
                    head = meta.read_text(encoding="utf-8", errors="replace")[:300]
                except OSError:
                    continue
                match = re.search(r"guid: ([0-9a-f]{32})", head)
                if match:
                    rel = meta.relative_to(self.project).as_posix()
                    self._paths[match.group(1)] = rel[: -len(".meta")]
        return self._paths.get(guid)


def describe_object(
    project: Path, prefab_path: str, target: str, guids: GuidIndex | None = None
) -> str:
    """The serialized state of the objects named `target` in a prefab."""
    path = str(prefab_path).replace("\\", "/").lstrip("/")
    file = Path(project) / path
    if not file.is_file():
        return f"ERROR: no file {path}"
    text = file.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
    guids = guids or GuidIndex(project)
    docs = {doc.file_id: doc for doc in ye.documents(text)}
    lines = _line_numbers(text)
    objects = [doc for doc in docs.values() if doc.type == "GameObject"]
    paths = {doc.file_id: _object_path(doc, docs) for doc in objects}
    wanted = target.strip().strip("/")
    matches = [
        doc
        for doc in objects
        if wanted in (_name(doc), paths[doc.file_id])
        or paths[doc.file_id].endswith("/" + wanted)
    ]
    if not matches:
        lowered = wanted.lower()
        similar = sorted(
            {paths[doc.file_id] for doc in objects if lowered in _name(doc).lower()}
        )
        rows = [f"No object {target!r} in {path}."]
        if similar:
            rows.append("Objects with a similar name:")
            rows += [f"- {name}" for name in similar[:_MAX_SUGGESTIONS]]
            if len(similar) > _MAX_SUGGESTIONS:
                rows.append(f"... {len(similar) - _MAX_SUGGESTIONS} more")
        return "\n".join(rows)
    matches.sort(key=lambda doc: lines.get(doc.file_id, 0))
    rows = [f"{len(matches)} object(s) named {target!r} in {path}."]
    for doc in matches[:_MAX_MATCHES]:
        rows += _describe(doc, docs, paths, lines, guids)
    if len(matches) > _MAX_MATCHES:
        rows.append(
            f"... {len(matches) - _MAX_MATCHES} more; give a longer path as target:"
        )
        rows += [f"- {paths[doc.file_id]}" for doc in matches[_MAX_MATCHES:][:10]]
    return "\n".join(rows)


def _describe(
    obj: ye.Doc,
    docs: dict[str, ye.Doc],
    paths: dict[str, str],
    lines: dict[str, int],
    guids: GuidIndex,
) -> list[str]:
    fields = dict(_fields(obj.text))
    rows = [
        f"GameObject {paths[obj.file_id]} (fileID {obj.file_id}, line "
        f"{lines.get(obj.file_id, '?')}): active {fields.get('m_IsActive', '?')}, "
        f"layer {fields.get('m_Layer', '?')}, tag {fields.get('m_TagString', '?')}"
    ]
    for component_id in _COMPONENT.findall(obj.text):
        doc = docs.get(component_id)
        if doc is None:
            rows.append(f"  component {component_id}: not in this file")
            continue
        kind = _kind(doc, guids)
        rows.append(
            f"  {kind} (fileID {doc.file_id}, line {lines.get(doc.file_id, '?')}):"
        )
        if kind.startswith(("Transform", "RectTransform")):
            values = dict(_fields(doc.text))
            for key in ("m_LocalPosition", "m_LocalScale"):
                if key in values:
                    rows.append(f"    {key}: {values[key]}")
            continue
        shown = 0
        allowed = _SHOWN_FIELDS.get(doc.type)
        if allowed == ():
            rows.append("    (settings not shown)")
            continue
        for key, value in _fields(doc.text):
            if key in _SKIPPED or (allowed is not None and key not in allowed):
                continue
            if shown == _MAX_FIELDS:
                rows.append("    ... more fields not shown")
                break
            rows.append(f"    {key}: {_resolve(value, docs, paths, guids)}")
            shown += 1
    return rows


def _fields(text: str) -> list[tuple[str, str]]:
    """Top-level fields of a document; nested blocks are summarised."""
    out: list[tuple[str, str]] = []
    body = text.split("\n")[2:]
    i = 0
    while i < len(body):
        match = _FIELD.match(body[i])
        i += 1
        if not match:
            continue
        key, value = match.group(1), (match.group(2) or "").strip()
        if value:
            # A flow value Unity wrapped over several lines.
            while (
                value.count("{") + value.count("[")
                > value.count("}") + value.count("]")
                and i < len(body)
                and body[i].startswith("    ")
            ):
                value += " " + body[i].strip()
                i += 1
            out.append((key, value))
            continue
        nested = []
        while i < len(body) and (
            body[i].startswith("  - ") or body[i].startswith("   ")
        ):
            nested.append(body[i])
            i += 1
        items = [line.strip()[2:] for line in nested if line.startswith("  - ")]
        if not nested:
            out.append((key, ""))
        elif not items and len(nested) <= _MAX_INLINE_NESTED:
            out.append((key, "{" + ", ".join(line.strip() for line in nested) + "}"))
        elif items and len(items) == len(nested):
            shown = ", ".join(items[:_MAX_LIST_ITEMS])
            more = (
                f", ... {len(items) - _MAX_LIST_ITEMS} more"
                if len(items) > _MAX_LIST_ITEMS
                else ""
            )
            out.append((key, f"[{shown}{more}] ({len(items)} items)"))
        else:
            out.append((key, f"(nested block, {len(nested)} lines)"))
    return out


def _resolve(
    value: str, docs: dict[str, ye.Doc], paths: dict[str, str], guids: GuidIndex
) -> str:
    notes = []
    for file_id, guid in _ASSET_REF.findall(value):
        if guid in _BUILT_IN_GUIDS:
            notes.append("built-in")
            continue
        asset = guids.path(guid)
        notes.append(asset or f"unknown asset {guid}")
    if not notes:
        for file_id in _LOCAL_REF.findall(value):
            if file_id == "0":
                notes.append("none")
                continue
            doc = docs.get(file_id)
            if doc is None:
                notes.append("not in this file")
            elif doc.type == "GameObject":
                notes.append(f"GameObject {paths.get(file_id, '?')}")
            else:
                owner = _owner(doc, docs)
                where = f" on {paths.get(owner.file_id, '?')}" if owner else ""
                notes.append(f"{_kind(doc, guids)}{where}")
    return f"{value} -> {'; '.join(notes)}" if notes else value


def _kind(doc: ye.Doc, guids: GuidIndex) -> str:
    """A component's type, with the script name for a MonoBehaviour."""
    script = _SCRIPT.search(doc.text)
    if not script:
        return doc.type
    name = guids.path(script.group(1))
    return f"{doc.type} ({Path(name).stem if name else 'missing script'})"


def _owner(doc: ye.Doc, docs: dict[str, ye.Doc]) -> ye.Doc | None:
    match = re.search(r"(?m)^  m_GameObject: \{fileID: (-?\d+)\}", doc.text)
    return docs.get(match.group(1)) if match else None


def _name(doc: ye.Doc) -> str:
    match = re.search(r"(?m)^  m_Name: (.*)$", doc.text)
    return match.group(1).strip() if match else ""


def _object_path(obj: ye.Doc, docs: dict[str, ye.Doc]) -> str:
    names = [_name(obj)]
    current = obj
    for _ in range(64):
        transform = _transform(current, docs)
        if transform is None:
            break
        father = re.search(r"(?m)^  m_Father: \{fileID: (-?\d+)\}", transform.text)
        parent = docs.get(father.group(1)) if father else None
        owner = _owner(parent, docs) if parent is not None else None
        if owner is None:
            break
        names.append(_name(owner))
        current = owner
    return "/".join(reversed(names))


def _transform(obj: ye.Doc, docs: dict[str, ye.Doc]) -> ye.Doc | None:
    for component_id in _COMPONENT.findall(obj.text):
        doc = docs.get(component_id)
        if doc is not None and doc.type in ("Transform", "RectTransform"):
            return doc
    return None


def _line_numbers(text: str) -> dict[str, int]:
    out = {}
    for number, line in enumerate(text.split("\n"), start=1):
        if line.startswith("--- !u!"):
            match = re.match(r"--- !u!\d+ &(-?\d+)", line)
            if match:
                out[match.group(1)] = number
    return out
