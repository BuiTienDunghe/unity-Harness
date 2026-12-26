"""Serialized-value notes (harness v3, 2026-12-13).

Unity resolves a serialized field of an object in three layers: the C#
initializer, then the value saved in the prefab (or ScriptableObject), then a
scene override on a prefab instance (``m_Modifications``). The last one present
wins. In the loop pilot and the floor probe most failed asset episodes changed
the wrong layer: method bodies or initializers in C# (Qwen3.5-4B edited
RedCharacter.cs 16-22 times in each a3-max-override episode; FrogNano-4B
hard-coded ``Random.Range(4, 6)`` in Chest.cs), or read the prefab while the
scene overrode it. The tools never show the layers side by side.

Two notes, appended to the result of the model's own call, from the project
as it is (the code/asset graph, frognano/harness/leaf_unity/code_asset_graph.py);
nothing here reads a task's expected answer:

- after an Edit or Write of a C# file whose changed lines name a serialized
  field of a class in that file (or one of its bases) that prefabs, scenes or
  assets set: where the field is set, and to what, grouped by value;
- after ``manage_prefabs`` on a prefab: the script fields that scenes override
  on its instances, with the prefab's own value.

A note already shown is not shown again unless its content changed.
"""

from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path
from typing import Any

IDENTIFIER_RE = re.compile(r"\b[A-Za-z_]\w*\b")
MAX_FIELDS = 2
MAX_LINES = 6
LAYER_HEADER = (
    "For objects saved in prefabs, scenes or assets, Unity uses the saved value, "
    "not the C# initializer; a scene override on a prefab instance wins over the prefab."
)


def _changed_lines(before: str, after: str) -> list[str]:
    old = before.splitlines()
    new = after.splitlines()
    old_set, new_set = set(old), set(new)
    return [line for line in old if line not in new_set] + [
        line for line in new if line not in old_set
    ]


def _classes_in_file(graph: Any, file_rel: str) -> list[str]:
    return sorted(
        name
        for name, node_id in graph.class_by_name.items()
        if getattr(graph.nodes.get(node_id), "file", None) == file_rel
    )


def _fields_of(graph: Any, classes: list[str]) -> dict[str, tuple[str, str]]:
    """field name -> (owning class, code field node id), for the classes and their bases."""
    found: dict[str, tuple[str, str]] = {}
    for cls in classes:
        for anc in graph._ancestors_of(cls):
            for (owner, field), node_id in graph.class_fields.items():
                if owner == anc and field not in found:
                    found[field] = (owner, node_id)
    return found


def _bound_assets(graph: Any, code_field_id: str) -> list[Any]:
    nodes = []
    for src, rel, _ in graph.in_edges.get(code_field_id, ()):
        if rel != "BINDS_FIELD":
            continue
        node = graph.nodes.get(src)
        if node is not None and node.subkind in ("asset_field", "scene_override") and node.reachable:
            nodes.append(node)
    return nodes


def _value_line(graph: Any, node: Any) -> int | None:
    """The line of the field (or of the override's propertyPath) inside its
    YAML document, which starts at node.line; None if not found."""
    if node.line is None or not node.field:
        return node.line
    path = Path(graph.project) / node.file
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return node.line
    if node.subkind == "scene_override":
        pattern = re.compile(rf"^\s*propertyPath: {re.escape(node.field)}\s*$")
    else:
        pattern = re.compile(rf"^\s*{re.escape(node.field)}:")
    for index in range(max(node.line - 1, 0), min(len(lines), node.line + 4000)):
        if index > node.line - 1 and lines[index].startswith("--- !u!"):
            break
        if pattern.match(lines[index]):
            return index + 1
    return node.line


def _component(node: Any) -> str:
    label = str(node.component or "")
    return label.split(":", 1)[1] if ":" in label else label


def _describe(graph: Any, node: Any, *, value: bool = True) -> str:
    line = _value_line(graph, node)
    where = f"{node.file}:{line}" if line else node.file
    if node.subkind == "scene_override":
        base = f" (prefab value {node.prefab_default})" if node.prefab_default is not None else ""
        return f"{where} scene override on {node.object_name} ({_component(node)}) = {node.value}{base}"
    shown = f" = {node.value}" if value else ""
    return f"{where} {node.object_name} ({_component(node)}){shown}"


def value_layers(graph: Any, owner: str, field: str, code_field_id: str) -> list[str]:
    """Where `owner.field` is set in reachable assets, scene overrides first,
    then values shared by few objects before common ones."""
    nodes = _bound_assets(graph, code_field_id)
    if not nodes:
        return []
    overrides = [n for n in nodes if n.subkind == "scene_override"]
    groups: dict[str, list[Any]] = defaultdict(list)
    for node in nodes:
        if node.subkind == "asset_field":
            groups[str(node.value)].append(node)
    lines = [f"  - {_describe(graph, n)}" for n in sorted(overrides, key=lambda n: (n.file, n.line or 0))]
    for value, members in sorted(groups.items(), key=lambda item: (len(item[1]), item[0])):
        members = sorted(members, key=lambda n: (n.file, n.line or 0))
        if len(members) <= 2:
            lines += [f"  - {_describe(graph, n)}" for n in members]
        else:
            lines.append(
                f"  - {value} on {len(members)} objects, e.g. "
                f"{_describe(graph, members[0], value=False)}"
            )
    if len(lines) > MAX_LINES:
        lines = lines[:MAX_LINES] + [f"  - ... {len(lines) - MAX_LINES} more"]
    default = graph.field_defaults.get((owner, field))
    init = f" (C# initializer: {default})" if default not in (None, "") else ""
    return [f"{owner}.{field}{init} is set in:", *lines]


def _only_references(graph: Any, code_field_id: str) -> bool:
    """Every saved value of the field points to an asset or object: naming the field in changed code is a use of what it
    points to, not a new value for it."""
    nodes = _bound_assets(graph, code_field_id)
    return bool(nodes) and all(re.match(r"\{fileID: -?[1-9]", str(node.value or "").strip()) for node in nodes)


def note_for_code_change(
    graph: Any, file_rel: str, before: str, after: str, *, skip_references: bool = False
) -> str | None:
    """The note after a change to a C# file, or None."""
    if not file_rel.endswith(".cs"):
        return None
    changed = _changed_lines(before, after)
    if not changed:
        return None
    fields = _fields_of(graph, _classes_in_file(graph, file_rel))
    if not fields:
        return None
    named: list[str] = []
    for line in changed:
        for word in IDENTIFIER_RE.findall(line):
            if word in fields and word not in named:
                named.append(word)
    blocks = []
    for field in named:
        owner, node_id = fields[field]
        if skip_references and _only_references(graph, node_id):
            continue
        layers = value_layers(graph, owner, field, node_id)
        if layers:
            blocks.append("\n".join(layers))
        if len(blocks) >= MAX_FIELDS:
            break
    if not blocks:
        return None
    return "[harness] " + LAYER_HEADER + "\n" + "\n".join(blocks)


def note_for_prefab(graph: Any, prefab_rel: str) -> str | None:
    """The note after manage_prefabs on `prefab_rel`, or None."""
    prefix = f"asset:field:{prefab_rel}:"
    overrides = []
    for node_id, node in graph.nodes.items():
        if node.subkind != "scene_override" or not node.reachable:
            continue
        if not str(node.component or "").startswith("MonoBehaviour:"):
            continue
        if any(rel == "OVERRIDES" and dst.startswith(prefix) for dst, rel, _ in graph.out_edges.get(node_id, ())):
            overrides.append(node)
    if not overrides:
        return None
    overrides.sort(key=lambda n: (n.file, n.line or 0))
    lines = [f"  - {_describe(graph, n)}" for n in overrides[:MAX_LINES]]
    if len(overrides) > MAX_LINES:
        lines.append(f"  - ... {len(overrides) - MAX_LINES} more")
    return (
        f"[harness] Scenes override script fields on instances of {prefab_rel} "
        "(the scene value wins over the prefab's):\n" + "\n".join(lines)
    )


class ValueNotes:
    """Per-episode state: which notes were shown."""

    def __init__(self) -> None:
        self.shown: set[str] = set()
        self.counts = {"code": 0, "prefab": 0}

    def once(self, kind: str, note: str | None) -> str | None:
        if not note or note in self.shown:
            return None
        self.shown.add(note)
        self.counts[kind] += 1
        return note
