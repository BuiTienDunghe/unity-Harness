"""Repair hints for the manage_* errors the exam of 2026-12-13 saw most (v4 P2).

In the exam's full-harness arm 64 of 68 failed manage_prefabs / manage_components calls got
no hint: v3's tool_repair (prefab_fields.py) matches only "No prefab asset found" and an
unknown SerializedProperty. The errors that did occur, and what each hint adds:

- "Target GameObject ('X') not found using method 'by_path'/'by_name'" (manage_components,
  33 in the exam): manage_components only sees the open scene, and most level objects live
  in block prefabs that the game spawns at run time. The hint names the file(s) and the
  object path where X is saved, and how to change it there.
- "Failed to convert value for serialized field 'F' to type 'T'" (24): an object reference
  given as a fileID number or a file path. The hint shows the field's line in the prefab and
  the components of type T there (the target object's first) with their fileIDs, and how to
  write the reference.
- "type not found 'K'" where K is an object path or a display label such as
  "MonoBehaviour (Spike)": the keys of component_properties are component types. The hint
  lists the target object's components by the names the tool accepts.
- "C: not found on 'X'", "Target 'X' not found in prefab": the objects that hold C, or the
  objects with a close name.
- "N validation error for call[...]": the expected argument shape.

Everything is read from the project's YAML text; nothing runs in Unity. Writes are never
redirected: a hint only says what to call. Off unless unity.error_hints is set.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass
from pathlib import Path

from frognano.harness.leaf_unity.prefab_fields import (
    REPAIR_MARK,
    GuidIndex,
    _holders_of_component,
    _kind,
    _line_numbers,
    _name,
    _object_path,
    _owner,
    serialized_field_hint,
    similar_prefabs,
)
from frognano.unity import yaml_edits as ye

_MAX_PLACES = 4
_MAX_CANDIDATES = 6
_MAX_COMPONENTS = 12
# Reference types whose built-in subtypes a field of that type accepts.
_SUBTYPES = {
    "Collider2D": (
        "BoxCollider2D",
        "CircleCollider2D",
        "PolygonCollider2D",
        "EdgeCollider2D",
        "CapsuleCollider2D",
        "CompositeCollider2D",
        "TilemapCollider2D",
    ),
    "Collider": ("BoxCollider", "SphereCollider", "CapsuleCollider", "MeshCollider"),
    "Renderer": ("SpriteRenderer", "MeshRenderer", "LineRenderer", "TrailRenderer"),
    "Transform": ("Transform", "RectTransform"),
}

NOT_IN_SCENE = re.compile(
    r"Target GameObject \('([^']+)'\) not found using method '(by_\w+)'"
)
CONVERT = re.compile(
    r"(?:(?:([\w.]+)\.)?(\w+): )?Failed to convert value for serialized field '(\w+)' to type '(\w+)'"
)
REF_SHAPE = re.compile(r"([\w.]+)\.(\w+): Object reference must contain")
TYPE_NOT_FOUND = re.compile(r"Type '([^']+)' not found in loaded runtime assemblies")
COMPONENT_MISSING = re.compile(
    r"(?:no changes saved\): )?([\w.]+): not found on '([^']+)'"
)
TARGET_MISSING = re.compile(r"Target '([^']+)' not found in prefab '([^']+)'")
VALIDATION = re.compile(r"\d+ validation errors? for call\[(\w+)\]")
MISSING_FILE = re.compile(
    r"(?:No prefab asset found at path '([^']+)'|^ERROR: no file (\S+))"
)
PROPERTY_VALUE = re.compile(r"Failed to set property '(\w+)'")
NUMBER_FORMAT = re.compile(
    r"Could not convert string to (?:double|float|int|integer|boolean|bool)"
)
# Unity component types (and bases) that a reference field may name; anything else that is
# not a script on some object is taken to be an asset type (ScriptableObject, Sprite, ...).
_COMPONENT_TYPES = frozenset(
    {
        "Component",
        "Behaviour",
        "MonoBehaviour",
        "Transform",
        "RectTransform",
        "Rigidbody2D",
        "Rigidbody",
        "Collider2D",
        "Collider",
        "Joint2D",
        "SpriteRenderer",
        "Renderer",
        "Animator",
        "Animation",
        "AudioSource",
        "ParticleSystem",
        "Camera",
        "Light",
        "Canvas",
        "CanvasRenderer",
        "Image",
        "Text",
        "Button",
        "LineRenderer",
        "TrailRenderer",
        *(name for names in _SUBTYPES.values() for name in names),
    }
)


@dataclass(frozen=True)
class Place:
    file: str  # project-relative
    path: str  # object path inside the file
    file_id: str
    line: int
    components: tuple[str, ...] = ()


class ObjectIndex:
    """Where each GameObject name is saved: every prefab and scene under Assets/.

    Parsed per file on first use and kept while the file's mtime is unchanged."""

    def __init__(self, project: Path) -> None:
        self.project = Path(project)
        self._files: dict[str, tuple[float, list[Place]]] = {}
        self._guids = GuidIndex(self.project)

    def find(self, wanted: str) -> list[Place]:
        wanted = wanted.strip().strip("/")
        if not wanted:
            return []
        name = wanted.split("/")[-1]
        found = []
        for places in self._all():
            for place in places:
                if place.path.split("/")[-1] != name:
                    continue
                if "/" in wanted and not (
                    place.path == wanted
                    or place.path.endswith("/" + wanted)
                    # the model often prefixes the prefab's root, as it is shown
                    or wanted.endswith("/" + place.path.split("/", 1)[-1])
                ):
                    continue
                found.append(place)
        return found

    def holders(self, component: str) -> list[Place]:
        """Objects with a component whose type or script class is `component`."""
        name = component.strip().split(".")[-1]
        return [
            place
            for places in self._all()
            for place in places
            if name in place.components
        ]

    def loose(self, wanted: str) -> list[Place]:
        """Objects whose name equals `wanted` ignoring case, spaces and underscores
        ("TerrainGenerator" finds "Terrain Generator")."""
        key = _loose(wanted.split("/")[-1])
        return [
            p
            for places in self._all()
            for p in places
            if key and _loose(p.path.split("/")[-1]) == key
        ]

    def holders_loose(self, component: str) -> list[Place]:
        """Objects with a script whose class name contains `component` ("TerrainGenerator"
        finds DefaultTerrainGenerator)."""
        key = _loose(component.split(".")[-1])
        return [
            p
            for places in self._all()
            for p in places
            if key and any(key in _loose(c) for c in p.components)
        ]

    def similar(self, wanted: str, n: int = 5) -> list[str]:
        name = wanted.strip().strip("/").split("/")[-1].lower()
        names = {
            place.path.split("/")[-1] for places in self._all() for place in places
        }
        lowered = {item.lower(): item for item in names}
        close = difflib.get_close_matches(name, list(lowered), n=n, cutoff=0.6)
        return [lowered[item] for item in close]

    def _all(self) -> list[list[Place]]:
        assets = self.project / "Assets"
        if not assets.is_dir():
            return []
        out = []
        for file in sorted([*assets.rglob("*.prefab"), *assets.rglob("*.unity")]):
            rel = file.relative_to(self.project).as_posix()
            try:
                mtime = file.stat().st_mtime
            except OSError:
                continue
            cached = self._files.get(rel)
            if cached is None or cached[0] != mtime:
                cached = (mtime, _places(file, rel, self._guids))
                self._files[rel] = cached
            out.append(cached[1])
        return out


def _places(file: Path, rel: str, guids: GuidIndex) -> list[Place]:
    try:
        text = file.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
    except OSError:
        return []
    docs = {doc.file_id: doc for doc in ye.documents(text)}
    lines = _line_numbers(text)
    return [
        Place(
            rel,
            _object_path(doc, docs),
            doc.file_id,
            lines.get(doc.file_id, 0),
            tuple(_components(doc, docs, guids)),
        )
        for doc in docs.values()
        if doc.type == "GameObject"
    ]


# --- hints ------------------------------------------------------------------------


def hint_for(
    tool: str,
    arguments: dict,
    observation: str,
    project: Path,
    index: ObjectIndex,
    guids: GuidIndex,
    open_scene: str | None = None,
) -> tuple[str, str]:
    """(kind, hint text starting with a newline) for a failed manage_* call, ("", "") if none."""
    match = NOT_IN_SCENE.search(observation)
    if match:
        return "not_in_scene", not_in_scene(match.group(1), index, open_scene)
    prefab = str(arguments.get("prefab_path") or "").replace("\\", "/").lstrip("/")
    target = str(arguments.get("target") or "")
    match = CONVERT.search(observation)
    if match:
        component = (
            match.group(1)
            or match.group(2)
            or str(arguments.get("component_type") or "")
        )
        field, wanted_type = match.group(3), match.group(4)
        if not _is_component_type(wanted_type, index):
            return "asset_reference", asset_reference(
                project, field, wanted_type, guids
            )
        if prefab:
            return "reference_value", reference_value(
                project, prefab, target, component, field, wanted_type, guids
            )
        return "reference_value", (
            f"\n{REPAIR_MARK} {field} holds a reference to a {wanted_type}. For an object of the open "
            'scene pass {"name": "<object>", "component": "'
            + wanted_type
            + '"}; a fileID number '
            "is not converted."
        )
    match = NUMBER_FORMAT.search(observation)
    if match:
        return "value_format", (
            f"\n{REPAIR_MARK} Values are JSON: write a number as 5 or 0.5 (no 'f' suffix), a "
            'boolean as true/false or 1/0, a vector as {"x": 0, "y": 1}.'
        )
    match = REF_SHAPE.search(observation)
    if match and prefab:
        return "reference_value", reference_value(
            project, prefab, target, match.group(1), match.group(2), None, guids
        )
    match = TYPE_NOT_FOUND.search(observation)
    if match and prefab:
        return "type_name", type_name(
            project, prefab, target, match.group(1), guids, arguments
        )
    match = TARGET_MISSING.search(observation)
    if match:
        return "target_missing", target_missing(
            project, match.group(2), match.group(1), guids
        )
    match = COMPONENT_MISSING.search(observation)
    if match and prefab:
        return "component_missing", component_missing(
            project, prefab, match.group(1), match.group(2), guids
        )
    match = MISSING_FILE.search(observation)
    if match:
        return "missing_file", missing_file(
            project, match.group(1) or match.group(2), index
        )
    match = PROPERTY_VALUE.search(observation)
    if match:
        component = str(arguments.get("component_type") or "")
        if not component:
            owner = re.search(r"([\w.]+)\.\w+: Failed to set property", observation)
            component = owner.group(1) if owner else ""
        return "property_value", property_value(
            project,
            prefab,
            target,
            component,
            match.group(1),
            observation,
            index,
            guids,
        )
    if (
        tool == "manage_components"
        and "action must be add, remove or set_property" in observation
    ):
        return "arguments", (
            f"\n{REPAIR_MARK} manage_components only changes components of objects in the open scene. "
            "To read an object's components and field values use manage_prefabs action=get_info with "
            "prefab_path and target (for a prefab) or find_gameobjects (for the open scene)."
        )
    match = VALIDATION.search(observation)
    if match:
        return "arguments", arguments_shape(tool)
    return "", ""


def not_in_scene(wanted: str, index: ObjectIndex, open_scene: str | None) -> str:
    places = [p for p in index.find(wanted) if p.file != open_scene]
    scene = open_scene or "the open scene"
    if not places:
        close = index.similar(wanted)
        if not close:
            return ""
        return (
            f"\n{REPAIR_MARK} No object {wanted!r} is saved in {scene} or any prefab. "
            f"Objects with a close name: {', '.join(close)}."
        )
    rows = [
        f"\n{REPAIR_MARK} manage_components changes objects of {scene} only. "
        f"{wanted.split('/')[-1]!r} is saved in a prefab, not in the scene "
        "(level blocks are spawned from prefabs while the game runs):"
    ]
    for place in places[:_MAX_PLACES]:
        inside = place.path.split("/", 1)[-1] if "/" in place.path else place.path
        rows.append(
            f"- {place.file}, object {place.path} (fileID {place.file_id}, line {place.line}): "
            f"manage_prefabs action=modify_contents, prefab_path={place.file!r}, target={inside!r}"
        )
    if len(places) > _MAX_PLACES:
        rows.append(f"- ... {len(places) - _MAX_PLACES} more files")
    rows.append("Or Edit that file's YAML at the line shown.")
    return "\n".join(rows)


def _load(project: Path, prefab: str) -> tuple[str, dict[str, ye.Doc]] | None:
    file = Path(project) / prefab
    if not file.is_file():
        return None
    text = file.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
    return text, {doc.file_id: doc for doc in ye.documents(text)}


def _objects(docs: dict[str, ye.Doc], target: str) -> list[ye.Doc]:
    wanted = target.strip().strip("/")
    if not wanted:
        return []
    out = []
    for doc in docs.values():
        if doc.type != "GameObject":
            continue
        path = _object_path(doc, docs)
        if (
            wanted in (_name(doc), path)
            or path.endswith("/" + wanted)
            or wanted.endswith("/" + path.split("/", 1)[-1])
        ):
            out.append(doc)
    return out


def _accepts(kind: str, wanted_type: str) -> bool:
    script = kind[kind.find("(") + 1 : -1] if "(" in kind else ""
    base = kind.split(" ")[0]
    return wanted_type in (base, script) or base in _SUBTYPES.get(wanted_type, ())


def reference_value(
    project: Path,
    prefab: str,
    target: str,
    component: str,
    field: str,
    wanted_type: str | None,
    guids: GuidIndex,
) -> str:
    """Where the reference field is, what it points to now, and the components it could point to.

    Probe of 2026-12-14 (phase0/runs/v4-probe-refs-2026-12-14): no value shape of
    manage_prefabs modify_contents writes a reference to another component of the same
    prefab ({"name", "component"} searches the open scene, {"path", "component"} the
    prefab's root, a fileID is refused), so the hint points at the YAML line."""
    loaded = _load(project, prefab)
    if loaded is None:
        return ""
    text, docs = loaded
    lines = _line_numbers(text)
    doc_lines = text.split("\n")
    short = component.split(".")[-1]
    owners = _objects(docs, target)
    field_rows = []
    for doc in docs.values():
        if doc.type == "GameObject" or not _accepts(_kind(doc, guids), short):
            continue
        owner = _owner(doc, docs)
        if owners and owner not in owners:
            continue
        start = lines.get(doc.file_id, 0)
        for number in range(start, min(len(doc_lines), start + 400)):
            if doc_lines[number].startswith(f"  {field}:"):
                where = _object_path(owner, docs) if owner else "?"
                value = doc_lines[number].split(":", 1)[1].strip()
                field_rows.append(
                    f"line {number + 1}: `{doc_lines[number].strip()}` ({short} on {where}) -> "
                    + _points_to(value, docs, guids)
                )
                break
            if number > start and doc_lines[number].startswith("--- !u!"):
                break
    mine, others = [], []
    if wanted_type:
        for doc in docs.values():
            if doc.type == "GameObject":
                continue
            kind = _kind(doc, guids)
            if not _accepts(kind, wanted_type):
                continue
            owner = _owner(doc, docs)
            (mine if owner in owners else others).append(
                (lines.get(doc.file_id, 0), doc, owner, kind)
            )
        mine.sort(key=lambda item: item[0])
        others.sort(key=lambda item: item[0])
    rows = [
        f"\n{REPAIR_MARK} {field} holds a reference to another component. manage_prefabs cannot set "
        "such a reference inside a prefab (it looks reference values up in the open scene); in the "
        "YAML it is written `{fileID: N}`, N being the fileID of the component it points to."
    ]
    if field_rows:
        rows.append(f"The field in {prefab}: " + "; ".join(field_rows[:_MAX_PLACES]))
    if wanted_type:
        on = (
            ", ".join(_object_path(doc, docs) for doc in owners[:2])
            or target
            or "the target"
        )
        if mine:
            rows.append(f"{wanted_type} components on {on}:")
            rows += [
                f"- fileID {doc.file_id}: {kind} (line {line})"
                for line, doc, _, kind in mine[:_MAX_CANDIDATES]
            ]
        else:
            rows.append(
                f"{on} has no {wanted_type} component, so the field has nothing to point to. Add one "
                f"(manage_prefabs modify_contents, target={target!r}, components_to_add=[<a {wanted_type} "
                "type>]), read its new fileID with get_info, then Edit the field's line to it."
            )
        if others:
            rows.append(f"Elsewhere in {prefab}:")
            rows += [
                f"- fileID {doc.file_id}: {kind} on {_object_path(owner, docs) if owner else '?'} (line {line})"
                for line, doc, owner, kind in others[:3]
            ]
            if len(others) > 3:
                rows.append(f"- ... {len(others) - 3} more")
    rows.append("To set it, Edit that line to `" + field + ": {fileID: N}`.")
    return "\n".join(rows)


def _points_to(value: str, docs: dict[str, ye.Doc], guids: GuidIndex) -> str:
    match = re.fullmatch(r"\{fileID: (-?\d+)\}", value)
    if not match:
        return "an asset or a value from another file"
    file_id = match.group(1)
    if file_id == "0":
        return "none"
    doc = docs.get(file_id)
    if doc is None:
        return f"fileID {file_id}, which is not in this file (a missing component)"
    owner = _owner(doc, docs)
    where = f" on {_object_path(owner, docs)}" if owner else ""
    return f"{_kind(doc, guids)}{where}"


def _components(doc: ye.Doc, docs: dict[str, ye.Doc], guids: GuidIndex) -> list[str]:
    out = []
    for component_id in re.findall(
        r"(?m)^  - (?:component|\d+): \{fileID: (-?\d+)\}", doc.text
    ):
        comp = docs.get(component_id)
        if comp is None:
            continue
        kind = _kind(comp, guids)
        out.append(kind[kind.find("(") + 1 : -1] if "(" in kind else kind)
    return out


def type_name(
    project: Path,
    prefab: str,
    target: str,
    key: str,
    guids: GuidIndex,
    arguments: dict | None = None,
) -> str:
    loaded = _load(project, prefab)
    if loaded is None:
        return ""
    text, docs = loaded
    rows = [
        f"\n{REPAIR_MARK} {key!r} is not a component type. The keys of component_properties are "
        "component types (a script's class name, e.g. 'Coin', or a built-in type, e.g. "
        "'BoxCollider2D'); the object goes in target."
    ]
    label = re.fullmatch(r"\w+ \((\w+)\)", key.strip())
    if label:
        rows.append(f"For {key!r} use {label.group(1)!r}.")
    owners = _objects(docs, target) or _objects(docs, key)
    for doc in owners[:2]:
        names = _components(doc, docs, guids)
        rows.append(
            f"Components of {_object_path(doc, docs)}: {', '.join(names[:_MAX_COMPONENTS])}"
        )
    asked = str((arguments or {}).get("component_properties") or "")
    if (
        re.search(r"activeSelf|m_IsActive|SetActive|\bactive\b", asked) is not None
        and owners
    ):
        rows.append(
            "An object's active flag is m_IsActive on its GameObject entry (not a component): "
            + ", ".join(
                f"line {_line_numbers(text).get(d.file_id, '?')}" for d in owners[:2]
            )
            + "; Edit it there."
        )
    return "\n".join(rows)


def component_missing(
    project: Path, prefab: str, component: str, where: str, guids: GuidIndex
) -> str:
    loaded = _load(project, prefab)
    if loaded is None:
        return ""
    _, docs = loaded
    holders = _holders_of_component(component.split(".")[-1], docs, guids)
    if not holders:
        return f"\n{REPAIR_MARK} No object in {prefab} has a {component} component."
    paths = [_object_path(doc, docs) for doc in holders]
    return (
        f"\n{REPAIR_MARK} {component} is not on {where!r}. Objects in {prefab} with a {component}: "
        + ", ".join(paths[:_MAX_CANDIDATES])
        + (
            f", ... {len(paths) - _MAX_CANDIDATES} more"
            if len(paths) > _MAX_CANDIDATES
            else ""
        )
        + ". Give one of them as target."
    )


def target_missing(project: Path, prefab: str, wanted: str, guids: GuidIndex) -> str:
    loaded = _load(project, prefab.replace("\\", "/").lstrip("/"))
    if loaded is None:
        return ""
    _, docs = loaded
    holders = _holders_of_component(wanted, docs, guids)
    if holders:
        paths = [_object_path(doc, docs) for doc in holders]
        return (
            f"\n{REPAIR_MARK} {wanted!r} is a component, not an object. Objects with it: "
            + ", ".join(paths[:_MAX_CANDIDATES])
            + ". Give the object as target and the component in component_properties."
        )
    names = sorted(
        {_object_path(doc, docs) for doc in docs.values() if doc.type == "GameObject"}
    )
    close = (
        difflib.get_close_matches(wanted, names, n=5, cutoff=0.5)
        or [name for name in names if wanted.lower() in name.lower()][:5]
    )
    if not close:
        close = names[:8]
    return f"\n{REPAIR_MARK} Objects in {prefab}: " + ", ".join(close)


def arguments_shape(tool: str) -> str:
    if tool == "manage_prefabs":
        return (
            f"\n{REPAIR_MARK} component_properties maps each component type to its fields: "
            '{"<ComponentType>": {"<field>": <value>}}, e.g. {"BoxCollider2D": {"m_IsTrigger": 1}}. '
            "target is the object (name or path inside the prefab)."
        )
    if tool == "manage_components":
        return (
            f"\n{REPAIR_MARK} set_property takes target (object), component_type, and either "
            'property + value or properties {"<field>": <value>}.'
        )
    return ""


def missing_file(project: Path, path: str, index: ObjectIndex) -> str:
    """No prefab at `path`: prefabs with a close name, an object of that name in a scene or
    prefab, or the objects holding a script of that name (the model often takes a script,
    such as RedCharacter, for a prefab)."""
    stem = Path(path).stem
    rows = []
    close = similar_prefabs(project, path).strip()
    if close:
        rows.append(close)
    places = [place for place in index.find(stem) if place.file != path] or index.loose(
        stem
    )
    if places:
        rows.append(
            f"{REPAIR_MARK} An object named {stem!r} is saved in: "
            + ", ".join(
                f"{p.file} ({p.path}, line {p.line})" for p in places[:_MAX_PLACES]
            )
        )
    holders = index.holders(stem) or index.holders_loose(stem)
    if holders:
        rows.append(
            f"{REPAIR_MARK} {stem!r} is a script; objects with it: "
            + ", ".join(
                f"{p.path} in {p.file} (line {p.line})" for p in holders[:_MAX_PLACES]
            )
        )
    return ("\n" + "\n".join(rows)) if rows else ""


def property_value(
    project: Path,
    prefab: str,
    target: str,
    component: str,
    prop: str,
    observation: str,
    index: ObjectIndex,
    guids: GuidIndex,
) -> str:
    """A property the tool could not set: a C# property that Unity does not serialize, or a
    value of a type the tool does not convert (LayerMask, ...). Shows the component's
    serialized fields where it is saved, closest to `prop` first."""
    short = component.split(".")[-1]
    files = [prefab] if prefab else []
    if not files:
        files = sorted({place.file for place in index.holders(short)})
    rows = []
    if "Property`1" in observation or "Property`" in observation:
        rows.append(
            f"{REPAIR_MARK} {prop!r} is a C# property of {short}; Unity does not save it, so it "
            "cannot be set on an object. Change the serialized field it reads instead."
        )
    else:
        rows.append(
            f"{REPAIR_MARK} The tool could not convert the value for {prop!r}. Read the field's "
            "current YAML (manage_prefabs get_info with a target, or the file) and Edit it in the "
            "same form."
        )
    for file in files[:2]:
        hint = serialized_field_hint(project, file, short, prop, guids).strip()
        if hint:
            rows.append(f"In {file}: " + hint.replace(f"{REPAIR_MARK} ", ""))
    return "\n" + "\n".join(rows)


def _is_component_type(name: str, index: ObjectIndex) -> bool:
    """A component type (built-in, or a script some object carries) rather than an asset type."""
    short = name.split(".")[-1]
    return short in _COMPONENT_TYPES or bool(index.holders(short))


def asset_reference(
    project: Path, field: str, wanted_type: str, guids: GuidIndex
) -> str:
    """A reference to an asset (a ScriptableObject such as TerrainGenerationSettings, a sprite,
    a prefab): the tool takes {"path": "Assets/..."}; lists the .asset files of that script.
    """
    # Probe of 2026-12-14: manage_prefabs set an AudioClip field from "Assets/....wav" and
    # from {"path": "Assets/....wav"}; an empty string or a fileID number is not converted.
    rows = [
        f"\n{REPAIR_MARK} {field} holds a reference to an asset of type {wanted_type}. Pass the "
        'asset\'s path, "Assets/<file>" or {"path": "Assets/<file>"}; an empty value or a fileID '
        "number is not converted."
    ]
    found = _assets_of_script(project, wanted_type.split(".")[-1], guids)
    if found:
        rows.append(f"{wanted_type} assets: " + ", ".join(found[:_MAX_CANDIDATES]))
    return "\n".join(rows)


def _assets_of_script(project: Path, script: str, guids: GuidIndex) -> list[str]:
    assets = Path(project) / "Assets"
    scripts = [p for p in assets.rglob(f"{script}.cs")] if assets.is_dir() else []
    wanted = set()
    for file in scripts:
        meta = file.with_name(file.name + ".meta")
        try:
            match = re.search(
                r"guid: ([0-9a-f]{32})",
                meta.read_text(encoding="utf-8", errors="replace")[:300],
            )
        except OSError:
            continue
        if match:
            wanted.add(match.group(1))
    if not wanted:
        return []
    out = []
    for file in sorted(assets.rglob("*.asset")):
        try:
            head = file.read_text(encoding="utf-8", errors="replace")[:2000]
        except OSError:
            continue
        script_guid = re.search(r"m_Script: \{fileID: \d+, guid: ([0-9a-f]{32})", head)
        if script_guid and script_guid.group(1) in wanted:
            out.append(file.relative_to(project).as_posix())
    return out


def _loose(name: str) -> str:
    return re.sub(r"[\s_\-]", "", name).lower()
