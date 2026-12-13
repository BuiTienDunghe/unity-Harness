"""Outline of a large Unity YAML file instead of its first 20,000 characters (v3, M4, 2026-12-13).

Leaf's Read returns at most 20,000 characters (LEAF_TOOL_OUTPUT_CHARS) and
then "[truncated N chars]". On a scene or a large prefab that is the YAML
header and the first few objects of a file of 10,000 to 60,000 lines: in the
loop pilot and the floor probe, 76 reads were cut that way (43 of them YAML),
and those reads made up about a fifth of everything the tools returned. No
successful Edit took its old_string from such a read (122 of 136 took it from
a short read or a grep, the rest from none).

With `unity.read_outline`, a Read of a YAML asset without offset or limit that
Leaf truncated returns an outline instead: the file's size, its GameObjects
with their hierarchy path and starting line, its prefab instances with their
source prefab and number of overrides, and its scripts with the object they
are on. A Read with offset or limit is never changed. Text only: nothing runs
in Unity, and no tool is added.
"""

from __future__ import annotations

import re
from pathlib import Path

from frognano.harness.leaf_unity.prefab_fields import (
    _MOD_ITEM,
    _PLACEMENT,
    _SOURCE_PREFAB,
    GuidIndex,
    _kind,
    _line_numbers,
    _name,
    _object_path,
    _owner,
)
from frognano.unity import yaml_edits as ye

YAML_SUFFIXES = (".unity", ".prefab", ".asset", ".controller", ".anim", ".mat", ".overrideController")
MAX_OBJECTS = 60
MAX_INSTANCES = 20
MAX_SCRIPTS = 40
TRUNCATED = re.compile(r"\[truncated \d+ chars\]\s*$")


def should_outline(arguments: dict, observation: str) -> bool:
    """A whole-file Read of a YAML asset that Leaf truncated."""
    if not isinstance(arguments, dict):
        return False
    if arguments.get("offset") not in (None, "", 0, 1) or arguments.get("limit") not in (None, "", 0):
        return False
    path = str(arguments.get("file_path") or "")
    return path.endswith(YAML_SUFFIXES) and bool(TRUNCATED.search(observation))


def yaml_outline(project: Path, rel: str, guids: GuidIndex | None = None) -> str | None:
    """The outline of `rel` (a path under the project), or None if it is not Unity YAML."""
    file = Path(project) / rel
    try:
        text = file.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
    except OSError:
        return None
    if not text.startswith("%YAML") and "--- !u!" not in text:
        return None
    guids = guids or GuidIndex(Path(project))
    docs = {doc.file_id: doc for doc in ye.documents(text)}
    lines = _line_numbers(text)
    total = text.count("\n") + 1
    objects = [d for d in docs.values() if d.type == "GameObject"]
    paths = {d.file_id: _object_path(d, docs) for d in objects}
    rows = [
        f"{rel}: Unity YAML, {total:,} lines, {len(docs):,} documents.",
        "[harness] Too long to read whole (Read shows only the first 20,000 characters), so this is "
        "an outline: each entry gives the line where it starts. Read with offset and limit, or grep, "
        "for the part you need.",
    ]
    ordered = sorted(objects, key=lambda d: (paths[d.file_id].count("/"), paths[d.file_id]))
    rows.append(f"GameObjects ({len(objects)}):")
    rows += [f"  {lines.get(d.file_id, '?')}  {paths[d.file_id]}" for d in ordered[:MAX_OBJECTS]]
    if len(ordered) > MAX_OBJECTS:
        rows.append(f"  ... {len(ordered) - MAX_OBJECTS} more (deeper in the hierarchy)")
    instances = [d for d in docs.values() if d.type == "PrefabInstance"]
    if instances:
        rows.append(f"Prefab instances ({len(instances)}), with the values this file overrides:")
        for doc in sorted(instances, key=lambda d: lines.get(d.file_id, 0))[:MAX_INSTANCES]:
            source = _SOURCE_PREFAB.search(doc.text)
            prefab = guids.path(source.group(1)) if source else None
            mods = _MOD_ITEM.findall(doc.text)
            named = [v.strip() for _, _, prop, v, _ in mods if prop.strip() == "m_Name"]
            label = named[0] if named else (Path(prefab).stem if prefab else "?")
            kept = [m for m in mods if not m[2].strip().startswith(_PLACEMENT) and m[2].strip() != "m_Name"]
            rows.append(
                f"  {lines.get(doc.file_id, '?')}  {label} (instance of {prefab or '?'}), "
                f"{len(kept)} overrides besides placement"
            )
    # Project scripts only: a script from a package (UnityEngine.UI) has no
    # .meta under Assets/, so its name is unknown here.
    scripts = [
        d for d in docs.values()
        if d.type == "MonoBehaviour" and "missing script" not in _kind(d, guids)
    ]
    if scripts:
        rows.append(f"Project scripts ({len(scripts)}):")
        listed = sorted(scripts, key=lambda d: lines.get(d.file_id, 0))
        for doc in listed[:MAX_SCRIPTS]:
            owner = _owner(doc, docs)
            if owner is not None:
                where = paths.get(owner.file_id, _name(owner))
            elif re.search(r"m_PrefabInstance: \{fileID: [1-9]", doc.text):
                where = "a prefab instance (see above)"
            else:
                where = "?"
            rows.append(f"  {lines.get(doc.file_id, '?')}  {_kind(doc, guids)} on {where}")
        if len(listed) > MAX_SCRIPTS:
            rows.append(f"  ... {len(listed) - MAX_SCRIPTS} more")
    return "\n".join(rows)
