"""unity.no_effect_note: a note when the agent works on something the game does not use.

Two checks, both read from the project's own files (no list of names or answers):

- An asset that nothing in the game refers to. Unity files name each other by GUID, so the
  files in use are the ones reached from the scenes in the build settings (plus what code can
  load by name: Resources, StreamingAssets, Addressables, asset bundles, and what
  ProjectSettings refers to). For an asset outside that set the note also says where the
  files in use have the same script (or, without one, the same sprite or material).
- An input name that a C# edit adds to Input.GetButton/GetAxis and the like, and that
  ProjectSettings/InputManager.asset does not declare.

The notes are advice, never a refusal. When the scenes cannot be traced (no scene in the build
settings, or a binary one) the first check says nothing.
"""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path
from typing import Any

from frognano.unity.yaml_edits import documents

_GUID = re.compile(r"\bguid: ([0-9a-f]{32})")
_SCRIPT = re.compile(r"m_Script: \{[^}]*guid: ([0-9a-f]{32})")
_SCENE = re.compile(r"enabled: 1\s*\n\s*path: ([^\n]+)")
_BUNDLE = re.compile(r"assetBundleName: *\S")
_INPUT_CALL = re.compile(
    r"\b(?:Input|CrossPlatformInputManager)\s*\.\s*"
    r"Get(?:Button|ButtonDown|ButtonUp|Axis|AxisRaw)\s*\(\s*\"([^\"]+)\""
)
_VIRTUAL = re.compile(r"\bVirtual(?:Button|Axis)\s*\(\s*\"([^\"]+)\"")
_COMMENT = re.compile(r"//[^\n]*|/\*.*?\*/", re.S)
_LOADED_BY_NAME = {"Resources", "StreamingAssets", "AddressableAssetsData"}
_NOT_ASSETS = {".cs", ".meta", ".asmdef", ".asmref", ".md", ".txt", ".json", ".dll"}
MAX_PLACES = 12


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8-sig", errors="replace").replace("\r\n", "\n")
    except OSError:
        return ""


class NoEffectNote:
    def __init__(self, project: Path) -> None:
        self.project = Path(project)
        self.stats: dict[str, Any] = {"unused_asset": 0, "undeclared_input": 0, "files": []}
        self._cache: dict[Path, tuple[float, str, tuple[str, ...]]] = {}
        self._explained: set[str] = set()
        self._looked: set[str] = set()

    # --- the files in use -----------------------------------------------------------------

    def _yaml(self, path: Path) -> tuple[str, tuple[str, ...]]:
        """(text, GUIDs named) of a text-serialized Unity file or a .meta; empty otherwise."""
        try:
            mtime = path.stat().st_mtime
        except OSError:
            return "", ()
        cached = self._cache.get(path)
        if cached is None or cached[0] != mtime:
            with path.open("rb") as file:
                text_file = path.suffix == ".meta" or b"%YAML" in file.read(16)
            text = _read(path) if text_file else ""
            cached = (mtime, text, tuple(_GUID.findall(text)))
            self._cache[path] = cached
        return cached[1], cached[2]

    def _used(self) -> tuple[dict[str, Path], dict[Path, str], set[Path]] | None:
        """(path of each GUID, GUID of each path, files in use), or None when unknown."""
        by_guid: dict[str, Path] = {}
        by_path: dict[Path, str] = {}
        roots: list[Path] = []
        assets = self.project / "Assets"
        for meta in assets.rglob("*.meta"):
            text, guids = self._yaml(meta)
            if not guids:
                continue
            path = meta.with_suffix("")
            by_guid[guids[0]], by_path[path] = path, guids[0]
            if _LOADED_BY_NAME & set(path.parts) or _BUNDLE.search(text):
                roots.append(path)
        settings = self.project / "ProjectSettings"
        scenes = [
            self.project / rel.strip()
            for rel in _SCENE.findall(_read(settings / "EditorBuildSettings.asset"))
        ]
        if not scenes or not all(self._yaml(scene)[0] for scene in scenes):
            return None
        roots += scenes
        for file in settings.glob("*.asset"):
            roots += [by_guid[g] for g in self._yaml(file)[1] if g in by_guid]
        used, todo = set(roots), list(roots)
        while todo:
            path = todo.pop()
            if not path.is_file():
                continue
            named = self._yaml(path)[1] + self._yaml(path.with_name(path.name + ".meta"))[1]
            for guid in named:
                target = by_guid.get(guid)
                if target is not None and target not in used:
                    used.add(target)
                    todo.append(target)
        return by_guid, by_path, used

    def _places(self, path: Path, by_guid: dict[str, Path], used: set[Path]) -> str:
        """Where the files in use have the same script as `path`, else the same picture."""
        text, guids = self._yaml(path)
        assets = self.project / "Assets"
        own = [g for g in dict.fromkeys(_SCRIPT.findall(text)) if g in by_guid]
        kind = "script"
        if not own:
            own, kind = [
                g
                for g in dict.fromkeys(guids)
                if g in by_guid and by_guid[g].suffix != ".cs"
            ], "asset"
        best: tuple[int, str, Counter[str]] | None = None
        for guid in own:
            found: Counter[str] = Counter()
            for file in used:
                if file.suffix in (".prefab", ".unity"):
                    count = self._yaml(file)[1].count(guid)
                    if count:
                        found[file.relative_to(self.project).as_posix()] = count
            total = sum(found.values())
            # The least common one says most about what the object is.
            if total and (best is None or total < best[0]):
                name = by_guid[guid].stem if kind == "script" else by_guid[guid].name
                best = (total, name, found)
        if best is None or not path.is_relative_to(assets):
            return ""
        total, name, found = best
        shown = [f"{rel} ({n})" for rel, n in sorted(found.items())[:MAX_PLACES]]
        more = len(found) - len(shown)
        tail = f", and {more} more files" if more > 0 else ""
        return (
            f" The files the game does use have {kind} {name} {total} "
            f"time{'s' if total != 1 else ''}: {', '.join(shown)}{tail}."
        )

    # --- the notes ------------------------------------------------------------------------

    def asset_note(self, path: Path, *, edited: bool) -> str:
        """The note for an asset the agent looked at (once per file) or changed."""
        path = Path(path)
        if path.suffix.lower() in _NOT_ASSETS or "Tests" in path.parts:
            return ""
        rel = path.resolve().relative_to(self.project.resolve()).as_posix()
        if not rel.startswith("Assets/") or (not edited and rel in self._looked):
            return ""
        path = self.project / rel
        found = self._used()
        if found is None:
            return ""
        by_guid, by_path, used = found
        if path not in by_path or path in used:
            return ""
        self._looked.add(rel)
        self.stats["unused_asset"] += 1
        if rel not in self.stats["files"]:
            self.stats["files"].append(rel)
        places = self._places(path, by_guid, used)
        note = f"[harness] No scene of the game uses {rel}"
        if edited:
            note += ", directly or through another file, so this edit does not show in the game."
        else:
            note += ", directly or through another file: an edit there does not show in the game."
        if places and (edited or places not in self._explained):
            self._explained.add(places)
            note += places + " To change what the player sees, change those"
            note += self._shared(path) + "."
        return note

    def _shared(self, path: Path) -> str:
        """The script to change when one change should act on every object of the kind."""
        found = self._used()
        scripts = [
            found[0][g]
            for g in dict.fromkeys(_SCRIPT.findall(self._yaml(path)[0]))
            if found is not None and g in found[0]
        ]
        if len(scripts) != 1:
            return ""
        rel = scripts[0].relative_to(self.project).as_posix()
        return f", or the script they share ({rel}): a change there acts on all of them"

    def camera_note(self, before: str, after: str) -> str:
        """A camera's background colour that changed although Unity never draws it: with
        m_ClearFlags 3 (depth only) or 4 (nothing) the camera does not clear to a colour."""
        if "m_BackGroundColor" not in after or before == after:
            return ""
        colour = re.compile(r"^  m_BackGroundColor: (.*)$", re.M)
        old = {d.file_id: d for d in documents(before.replace("\r\n", "\n"))}
        docs = {d.file_id: d for d in documents(after.replace("\r\n", "\n"))}

        def name(doc: Any) -> str:
            holder = re.search(r"m_GameObject: \{fileID: (-?\d+)\}", doc.text)
            owner = docs.get(holder.group(1)) if holder else None
            found = re.search(r"(?m)^  m_Name: (.*)$", owner.text) if owner else None
            return found.group(1).strip() if found else "?"

        cameras = [d for d in docs.values() if d.type == "Camera" and colour.search(d.text)]
        silent, drawing = [], []
        for doc in cameras:
            flags = re.search(r"(?m)^  m_ClearFlags: (\d)", doc.text)
            value = colour.search(doc.text).group(1)
            if flags and flags.group(1) in "12":
                drawing.append(f"{name(doc)!r} (fileID {doc.file_id}, now {value})")
            elif flags and doc.file_id in old:
                was = colour.search(old[doc.file_id].text)
                if was and was.group(1) != value:
                    silent.append(name(doc))
        if not silent:
            return ""
        self.stats["silent_camera"] = self.stats.get("silent_camera", 0) + 1
        other = f" The cameras here that do draw one: {', '.join(drawing)}." if drawing else ""
        return (
            f"[harness] Unity does not draw the background colour of {', '.join(map(repr, silent))}: "
            f"its m_ClearFlags is depth only or nothing, so this change does not show.{other}"
        )

    def input_note(self, before: str, after: str) -> str:
        """The note for input names a C# edit added that the project does not declare."""
        old = set(_INPUT_CALL.findall(_COMMENT.sub("", before)))
        new = [n for n in dict.fromkeys(_INPUT_CALL.findall(_COMMENT.sub("", after))) if n not in old]
        if not new:
            return ""
        settings = _read(self.project / "ProjectSettings" / "InputManager.asset")
        declared = list(dict.fromkeys(re.findall(r"^\s+m_Name: *(\S.*?) *$", settings, re.M)))
        if not declared:
            return ""
        missing = [n for n in new if n not in declared]
        if missing:
            made = {
                name
                for file in (self.project / "Assets").rglob("*.cs")
                for name in _VIRTUAL.findall(_read(file))
            }
            missing = [n for n in missing if n not in made]
        if not missing:
            return ""
        self.stats["undeclared_input"] += 1
        names = ", ".join(f'"{n}"' for n in missing)
        return (
            f"[harness] {names} is not a button or axis of this project "
            f"(ProjectSettings/InputManager.asset declares: {', '.join(declared)}), so this call "
            "does not read a key. A key can be read directly with Input.GetKeyDown(KeyCode.<key>)."
        )
