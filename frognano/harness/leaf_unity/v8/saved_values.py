"""With the Read of a script: the values prefabs, scenes and assets save for its fields.

Unity uses a saved value instead of the C# initializer, and a scene override instead of the prefab's
value. A Read of the script shows only the initializer. "Unity Insight" (arXiv 2609.27585) gave agents such
an index of links between code and assets: 53% fewer tokens for questions on two Unity games. Only the
values and their places; which one is wrong is not said, and all fields are treated alike.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from frognano.harness.leaf_unity.value_notes import _bound_assets, _classes_in_file, _component, _fields_of

MAX_OBJECTS = 8
MAX_FIELDS = 24
HEADER = "[harness] Values saved for the fields of this script. Unity uses the saved value, not the initializer in the script (in brackets where it differs)."
_REFERENCE = re.compile(r"^\{fileID:|^\[|^$")


def _plain(value: Any) -> str:
    """"0.50f" and "0.5" are the same number, true and 1 the same switch."""
    text = str(value if value is not None else "").strip().strip('"')
    text = {"true": "1", "false": "0"}.get(text, text)
    number = re.fullmatch(r"(-?\d*\.?\d+(?:[eE][-+]?\d+)?)[fFdDmM]?", text)
    return repr(float(number[1])) if number else text


def _line(graph: Any, node: Any, files: dict[str, list[str]]) -> int | None:
    """value_notes._value_line with each file read once: a scene has 60,000 lines and many objects."""
    if node.line is None or not node.field:
        return node.line
    if node.file not in files:
        try:
            files[node.file] = (Path(graph.project) / node.file).read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            files[node.file] = []
    lines, start = files[node.file], max(node.line - 1, 0)
    wanted = f"propertyPath: {node.field}" if node.subkind == "scene_override" else f"{node.field}:"
    for index in range(start, min(len(lines), node.line + 4000)):
        if index > start and lines[index].startswith("--- !u!"):
            break
        text = lines[index].strip()
        if text == wanted or (node.subkind != "scene_override" and text.startswith(wanted)):
            return index + 1
    return node.line


def note(graph: Any, rel: str) -> str:
    """"" when nothing is saved for the fields of the classes in `rel`."""
    objects: dict[tuple[str, Any, Any, str], list[str]] = {}
    files: dict[str, list[str]] = {}
    for field, (owner, code_id) in _fields_of(graph, _classes_in_file(graph, rel)).items():
        default = graph.field_defaults.get((owner, field))
        for node in _bound_assets(graph, code_id):
            value = str(node.value if node.value is not None else "").strip()
            if _REFERENCE.match(value):
                continue
            line = _line(graph, node, files)
            shown = f"{field} = {value}"
            extra = [f"script: {default}"] if default not in (None, "") and _plain(default) != _plain(value) else []
            override = node.subkind == "scene_override"
            if override and node.prefab_default is not None:
                extra.append(f"prefab: {node.prefab_default}")
            shown += f" ({', '.join(extra)})" if extra else ""
            key = (node.file, node.object_name, node.line if not override else None, _component(node) + (", scene override" if override else ""))
            objects.setdefault(key, []).append(f"{shown} [line {line}]" if line else shown)
    if not objects:
        return ""
    # Objects with the same values are one row: a scene has 40 coins.
    alike: dict[tuple[str, tuple[str, ...]], list[tuple[str, Any, Any, str]]] = {}
    for key, fields in objects.items():
        alike.setdefault((key[3], tuple(re.sub(r" \[line \d+\]$", "", f) for f in fields)), []).append(key)
    rows = []
    for (kind, _), keys in alike.items():
        fields = objects[keys[0]]
        more = f" and {len(keys) - 1} more object{'s' if len(keys) > 2 else ''} with these values" if len(keys) > 1 else ""
        left = f"; {len(fields) - MAX_FIELDS} more fields" if len(fields) > MAX_FIELDS else ""
        rows.append(f"- {keys[0][0]} '{keys[0][1]}' ({kind}){more}: {'; '.join(fields[:MAX_FIELDS])}{left}")
    if len(rows) > MAX_OBJECTS:
        rows = [*rows[:MAX_OBJECTS], f"- {len(rows) - MAX_OBJECTS} more objects with other values"]
    return "\n".join([HEADER, *rows])
