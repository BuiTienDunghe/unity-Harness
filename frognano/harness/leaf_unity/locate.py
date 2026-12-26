"""unity.locate_answers: a tool that finds nothing, or too much, says where the thing is.

In 212 recorded runs find_gameobjects found nothing in 247 of 317 calls: it sees the open scene,
while level objects are saved in prefabs that the game spawns. A Read of a wrong path, an Edit
whose text occurs in several objects, and a colour the Editor tool refuses end the same way: the
answer is true and does not help. With the flag on, those answers go on with what the project's
own files say:

- find_gameobjects without a hit, and a Read or Glob without a file: where that name is;
- an Edit that matches several places of a prefab or scene: the object of each place, and the
  objects that hold the same field with another value; after an Edit, the object it changed;
- a value given as "{r: 1, g: 0, b: 0, a: 1}" or a field the tool sets only under its public name
  (m_Color / color): the call is sent once more in the accepted form, and the answer says so;
- a component that is not on the target: the children of the target that have it.

Only files the game uses are named (no_effect.py): a hint must not lead to a prefab that no
scene uses. Everything is read from the project; nothing is specific to one game.
"""

from __future__ import annotations

import colorsys
import difflib
import fnmatch
import re
from bisect import bisect_right
from collections import Counter
from pathlib import Path
from typing import Any

from frognano.harness.leaf_unity.edit_feedback import whitespace_matches
from frognano.harness.leaf_unity.error_hints import ObjectIndex, Place
from frognano.harness.leaf_unity.no_effect import NoEffectNote
from frognano.harness.leaf_unity.prefab_fields import _line_numbers, _object_path, _owner
from frognano.unity import yaml_edits as ye

MARK = "[harness]"
YAML_SUFFIXES = (".prefab", ".unity")
MAX_FILES = 12
MAX_PLACES = 12
_FIELD = re.compile(r"^\s*(m_\w+|\w+): (\S.*?)\s*$")
_NUMBERS = re.compile(r"^\s*\{?\s*((?:\"?[rgbaxyzw]\"?\s*:\s*-?[\d.eE+-]+\s*,?\s*){2,4})\}?\s*$")
_UNSUPPORTED = re.compile(r"(\w+): Unsupported SerializedPropertyType")
_NOT_ON = re.compile(r"([\w.]+): not found on '([^']+)'")


class UsedObjectIndex(ObjectIndex):
    """ObjectIndex over the files the game uses (all files when that is unknown)."""

    def __init__(self, project: Path, files: Any) -> None:
        super().__init__(project)
        self._used_files = files

    def _all(self) -> list[list[Place]]:
        used = self._used_files()
        return [
            places
            for places in super()._all()
            if places and (used is None or places[0].file in used)
        ]


class Locator:
    def __init__(self, project: Path) -> None:
        self.project = Path(project)
        self._graph = NoEffectNote(self.project)
        self.index = UsedObjectIndex(self.project, self.used_files)
        self.stats: Counter[str] = Counter()

    def used_files(self) -> set[str] | None:
        found = self._graph._used()
        if found is None:
            return None
        return {p.relative_to(self.project).as_posix() for p in found[2]}

    # --- names ----------------------------------------------------------------------------

    def _script(self, name: str) -> str:
        found = [
            p.relative_to(self.project).as_posix()
            for p in (self.project / "Assets").rglob(f"{name}.cs")
            if "Tests" not in p.parts
        ]
        return found[0] if len(found) == 1 else ""

    def _listed(self, places: list[Place]) -> list[str]:
        if len(places) <= 3:
            return [f"  {p.file}: object {p.path} (line {p.line})" for p in places]
        by_file: dict[str, list[Place]] = {}
        for place in places:
            by_file.setdefault(place.file, []).append(place)
        rows = [
            f"  {file} ({len(found)}): e.g. {found[0].path}"
            for file, found in list(by_file.items())[:MAX_FILES]
        ]
        if len(by_file) > MAX_FILES:
            rows.append(f"  ... and {len(by_file) - MAX_FILES} more files")
        return rows

    def where(self, term: str, method: str | None) -> str:
        """For a find_gameobjects without a hit: the objects of that name or component."""
        last = term.strip().strip("/").split("/")[-1].split(".")[-1].strip()
        if len(re.sub(r"\W", "", last)) < 2:
            return ""
        cap = last[:1].upper() + last[1:]
        named = self.index.find(last) or self.index.loose(last)
        typed = self.index.holders(cap)
        rows: list[str] = []
        parts = [("typed", typed), ("named", named)]
        if method != "by_component" and len(named) <= 3 and named:
            parts.reverse()
        for kind, places in parts:
            if not places:
                continue
            count = f"{len(places)} object{'s' if len(places) != 1 else ''}"
            if kind == "typed":
                script = self._script(cap)
                shared = (
                    f" (script {script}; a change in the script acts on all of them)"
                    if script and len(places) > 1
                    else ""
                )
                rows.append(f"- {count} with component {cap}{shared}:")
            else:
                rows.append(f"- {count} named {places[0].path.split('/')[-1]!r}:")
            rows += self._listed(places)
        if not rows:
            rows = self._close(last)
            if not rows:
                return ""
        else:
            rows.append(
                "Read or change one with manage_prefabs (get_info / modify_contents), "
                "prefab_path=<file>, target=<object>."
            )
        self.stats["where"] += 1
        return (
            f"\n{MARK} Only the open scene was searched; an object saved in a prefab appears there "
            "only while the game runs. In the files the game uses:\n" + "\n".join(rows)
        )

    def _close(self, name: str) -> list[str]:
        places = [p for group in self.index._all() for p in group]
        low = name.lower()
        hits: dict[str, Place] = {}
        for place in places:
            own = place.path.split("/")[-1]
            if low in own.lower():
                hits.setdefault(own, place)
        if not hits:
            hits = {
                n: next(p for p in places if p.path.split("/")[-1] == n)
                for n in self.index.similar(name)
            }
        if not hits:
            return []
        shown = [f"  {n!r} in {p.file}" for n, p in list(hits.items())[:8]]
        return [f"- no object or component is named {name!r}; close names:", *shown]

    # --- paths ----------------------------------------------------------------------------

    def _files(self) -> list[str]:
        return [
            p.relative_to(self.project).as_posix()
            for p in (self.project / "Assets").rglob("*")
            if p.suffix != ".meta" and p.is_file()
        ]

    def missing_path(self, path: str) -> str:
        name = path.replace("\\", "/").rstrip("/").split("/")[-1]
        if not name:
            return ""
        files = self._files()
        same = [f for f in files if f.split("/")[-1].lower() == name.lower()]
        if same:
            self.stats["path"] += 1
            return f"\n{MARK} A file of that name is at: {', '.join(same[:5])}"
        by_name = {f.split("/")[-1]: f for f in files if Path(f).suffix == Path(name).suffix}
        close = difflib.get_close_matches(name, list(by_name), n=3, cutoff=0.75)
        if not close:
            return ""
        self.stats["path"] += 1
        return f"\n{MARK} Files with a close name: {', '.join(by_name[c] for c in close)}"

    def missing_glob(self, pattern: str) -> str:
        """Glob compares case; the same pattern without case, anywhere under Assets/."""
        last = pattern.replace("\\", "/").rstrip("/").split("/")[-1].lower()
        if not re.search(r"\w{2}", last) or last.startswith("*."):
            return ""
        found = [f for f in self._files() if fnmatch.fnmatch(f.split("/")[-1].lower(), last)]
        used = self.used_files()
        if used is not None:
            found = [f for f in found if f.endswith(".cs") or f in used] or found
        if not found:
            return ""
        found.sort(key=lambda f: not f.endswith(".cs"))
        self.stats["path"] += 1
        more = f", and {len(found) - 8} more" if len(found) > 8 else ""
        return f"\n{MARK} Without regard to case and folder: {', '.join(found[:8])}{more}"

    # --- places in a prefab or scene ------------------------------------------------------

    def _owners(self, text: str) -> Any:
        """line number -> "Component of Object/Path" for a prefab or scene text."""
        docs = {doc.file_id: doc for doc in ye.documents(text)}
        starts = sorted((line, file_id) for file_id, line in _line_numbers(text).items())
        lines = [line for line, _ in starts]

        def owner(line: int) -> str:
            at = bisect_right(lines, line) - 1
            doc = docs.get(starts[at][1]) if at >= 0 else None
            if doc is None:
                return ""
            if doc.type == "GameObject":
                return f"object {_object_path(doc, docs)}"
            holder = _owner(doc, docs)
            kind = doc.type
            if kind == "MonoBehaviour":
                match = re.search(r"m_Script: \{[^}]*guid: (\w{32})", doc.text)
                script = self.index._guids.path(match.group(1)) if match else None
                kind = Path(script).stem if script else kind
            return f"{kind} of {_object_path(holder, docs)}" if holder else kind

        return owner

    def ambiguous(self, rel: str, text: str, old: str) -> str:
        """For an Edit whose old_string is at several places: whose they are."""
        text = text.replace("\r\n", "\n")
        old = old.replace("\r\n", "\n")
        at, lines = text.find(old) if old else -1, []
        while at >= 0:
            lead = len(old) - len(old.lstrip("\n"))
            lines.append(text.count("\n", 0, at + lead) + 1)
            at = text.find(old, at + len(old))
        if len(lines) < 2:
            lines = [first for first, _ in whitespace_matches(text, old)]
        if len(lines) < 2:
            return ""
        owner = self._owners(text)
        rows = [f"- line {n}: {owner(n)}" for n in lines[:MAX_PLACES]]
        if len(lines) > MAX_PLACES:
            rows.append(f"- ... and {len(lines) - MAX_PLACES} more")
        fields = [m for m in map(_FIELD.match, old.strip("\n").split("\n")) if m]
        if len(fields) == 1 and len(old.strip().split("\n")) == 1:
            name, value = fields[0].groups()
            others = [
                (n, m.group(2))
                for n, line in enumerate(text.split("\n"), start=1)
                if f"{name}: " in line and (m := _FIELD.match(line))
                and m.group(1) == name and m.group(2) != value
            ]
            if others:
                rows.append(f"{name} with another value:")
                rows += [f"- line {n}: {v}, {owner(n)}" for n, v in others[:MAX_PLACES]]
        self.stats["owners"] += 1
        call = (
            f"manage_prefabs action=modify_contents, prefab_path={rel!r}, target=<object>"
            if rel.endswith(".prefab")
            else "manage_components action=set_property, target=<object>"
        )
        return (
            f"\n{MARK} The object each place belongs to:\n" + "\n".join(rows)
            + f"\nTo change one object: {call}, or an Edit with lines that only that place has."
        )

    def edited(self, before: str, after: str) -> str:
        """After an Edit: the object(s) whose lines changed."""
        old, new = before.replace("\r\n", "\n").split("\n"), after.replace("\r\n", "\n").split("\n")
        if len(old) == len(new):
            changed = [n for n, (a, b) in enumerate(zip(old, new), start=1) if a != b]
        else:
            changed = [next((n for n, (a, b) in enumerate(zip(old, new), 1) if a != b), len(new))]
        if not changed:
            return ""
        owner = self._owners("\n".join(new))
        names = list(dict.fromkeys(filter(None, map(owner, changed))))
        if not names:
            return ""
        self.stats["edited"] += 1
        more = f" and {len(names) - 5} more" if len(names) > 5 else ""
        return f"\n{MARK} This edit changed: {', '.join(names[:5])}{more}."

    # --- values of the Editor tools -------------------------------------------------------

    def children_with(self, prefab: str, observation: str) -> str:
        """The component is not on the target: the objects below the target that have it."""
        match = _NOT_ON.search(observation)
        file = self.project / prefab
        if not match or not file.is_file():
            return ""
        component, target = match.group(1).split(".")[-1], match.group(2).strip("/")
        name = target.split("/")[-1]
        below = [
            p.path
            for places in ObjectIndex._all(self.index)
            for p in places
            if p.file == prefab and component in p.components and name in p.path.split("/")[:-1]
        ]
        if not below:
            return ""
        self.stats["children"] += 1
        return (
            f"\n{MARK} {component} is not on {name!r} but below it: {', '.join(below[:6])}. "
            "Give that object as target."
        )

    def repaired(self, arguments: dict[str, Any], observation: str) -> dict[str, Any] | None:
        """The same call with colours and vectors as objects and public names for the fields the
        tool refused by their serialized name; None when there is nothing to repair."""
        refused = set(_UNSUPPORTED.findall(observation))

        def fields(given: dict[str, Any]) -> dict[str, Any]:
            return {public_name(k) if k in refused else k: as_object(v) for k, v in given.items()}

        out = dict(arguments)
        if isinstance(out.get("component_properties"), dict):
            out["component_properties"] = {
                k: fields(v) if isinstance(v, dict) else v
                for k, v in out["component_properties"].items()
            }
        if isinstance(out.get("properties"), dict):
            out["properties"] = fields(out["properties"])
        if out.get("property"):
            name = str(out["property"])
            out["property"] = public_name(name) if name in refused else name
            out["value"] = as_object(out.get("value"))
        return out if out != arguments else None


def public_name(field: str) -> str:
    """m_Color -> color: the C# property behind a built-in component's serialized field."""
    bare = field[2:] if field.startswith("m_") else field
    return bare[:1].lower() + bare[1:]


def as_object(value: Any) -> Any:
    """"{r: 1, g: 0, b: 0, a: 1}" -> {"r": 1.0, ...}; anything else unchanged."""
    match = _NUMBERS.match(value) if isinstance(value, str) else None
    if not match:
        return value
    try:
        pairs = {
            k: float(v)
            for k, v in re.findall(r"([rgbaxyzw])\"?\s*:\s*(-?[\d.eE+-]+)", match.group(1))
        }
    except ValueError:
        return value
    return pairs if set(pairs) <= set("rgba") or set(pairs) <= set("xyzw") else value


def colour_name(value: dict[str, Any]) -> str:
    r, g, b = (float(value.get(c, 0)) for c in "rgb")
    if max(r, g, b) > 1.001:
        return "out of range: each part goes from 0 to 1"
    h, s, v = colorsys.rgb_to_hsv(r, g, b)
    if v < 0.15:
        return "black"
    if s < 0.12:
        return "white" if v > 0.9 else "grey"
    bands = ((15, "red"), (45, "orange"), (70, "yellow"), (165, "green"), (200, "turquoise"),
             (260, "blue"), (290, "purple"), (335, "pink"), (361, "red"))
    name = next(n for top, n in bands if h * 360 < top)
    return f"dark {name}" if v < 0.4 else name


def colours_set(arguments: dict[str, Any]) -> str:
    """The colours a manage_* call has set, in words: the agent sees what it wrote."""
    groups = arguments.get("component_properties")
    given: list[tuple[str, Any]] = []
    for part in [*(groups.values() if isinstance(groups, dict) else ()), arguments.get("properties")]:
        if isinstance(part, dict):
            given += part.items()
    if arguments.get("property"):
        given.append((str(arguments["property"]), arguments.get("value")))
    said = []
    for name, value in given:
        value = as_object(value)
        if isinstance(value, dict) and {"r", "g", "b"} <= set(value):
            try:
                said.append(f"{name} is now {colour_name(value)}")
            except (TypeError, ValueError):
                continue
    return f"\n{MARK} {'; '.join(said)}." if said else ""
