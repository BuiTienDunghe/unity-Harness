"""Project model for the static layer: GUID index, parsed Unity YAML documents, name tables.

Everything is read from text; nothing runs in Unity. Documents are parsed with libyaml (all scalars
stay strings) so a document that does not parse is reported, not guessed at.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator

import yaml

_Loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


class _StrLoader(_Loader):  # type: ignore[misc, valid-type]
    pass


_StrLoader.yaml_implicit_resolvers = {}  # every plain scalar stays a string

TEXT_YAML = (".prefab", ".unity", ".asset", ".controller", ".anim", ".mat", ".overrideController",
             ".mixer", ".physicMaterial2D", ".physicsMaterial2D", ".lighting", ".playable")
_DOC_START = re.compile(r"(?m)^--- !u!(\d+) &(-?\d+)( stripped)?[ \t]*$")
_GUID = re.compile(r"^[0-9a-f]{32}$")
# Skipped when walking assets: demo content and tests that are not part of the game proper.
SKIP_DIRS = ("Assets/Tests/", "Assets/SaveGameFree/Examples/")

CLASS_NAMES = {
    1: "GameObject", 4: "Transform", 20: "Camera", 23: "MeshRenderer", 33: "MeshFilter", 50: "Rigidbody2D",
    58: "CircleCollider2D", 60: "PolygonCollider2D", 61: "BoxCollider2D", 62: "PlatformEffector2D",
    66: "CompositeCollider2D", 68: "EdgeCollider2D", 70: "CapsuleCollider2D", 82: "AudioSource",
    95: "Animator", 108: "Light", 111: "Animation", 114: "MonoBehaviour", 120: "LineRenderer",
    212: "SpriteRenderer", 198: "ParticleSystem", 199: "ParticleSystemRenderer", 213: "Sprite",
    215: "ParticleSystemForceField", 222: "CanvasRenderer", 223: "Canvas", 224: "RectTransform",
    225: "CanvasGroup", 1001: "PrefabInstance", 1: "GameObject", 91: "AnimatorController",
    74: "AnimationClip", 1102: "AnimatorState", 1107: "AnimatorStateMachine", 1101: "AnimatorStateTransition",
    137: "SkinnedMeshRenderer", 114: "MonoBehaviour", 21: "Material", 19: "Physics2DSettings",
    96: "TrailRenderer", 331: "SpriteMask", 483: "Tilemap", 1010: "AssetBundle", 1109: "AnimatorTransition",
}
COLLIDERS_2D = {"BoxCollider2D", "CircleCollider2D", "PolygonCollider2D", "EdgeCollider2D",
                "CapsuleCollider2D", "CompositeCollider2D", "TilemapCollider2D"}


@dataclass
class Doc:
    file: str                   # "Assets/Prefabs/Foo.prefab"
    file_id: str
    class_id: int
    stripped: bool
    line: int                   # 1-based line of the '--- !u!' header
    text: str
    _data: Any = None
    _parsed: bool = False
    error: str | None = None

    @property
    def type(self) -> str:
        return CLASS_NAMES.get(self.class_id) or self._root_key() or str(self.class_id)

    def _root_key(self) -> str:
        m = re.match(r"([A-Za-z0-9_]+):", self.text.split("\n", 1)[1] if "\n" in self.text else "")
        return m.group(1) if m else ""

    @property
    def data(self) -> dict:
        if not self._parsed:
            self._parsed = True
            body = self.text.split("\n", 1)[1] if "\n" in self.text else ""
            try:
                loaded = yaml.load(body, Loader=_StrLoader)
                if isinstance(loaded, dict) and len(loaded) == 1:
                    loaded = next(iter(loaded.values()))
                self._data = loaded if isinstance(loaded, dict) else {}
            except yaml.YAMLError as exc:  # noqa: PERF203
                self._data = {}
                mark = getattr(exc, "problem_mark", None)
                self.error = f"{getattr(exc, 'problem', str(exc))}" + (f" (line {self.line + 1 + mark.line})" if mark else "")
        return self._data

    def get(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, default)

    def ref(self, key: str) -> "Ref | None":
        return parse_ref(self.data.get(key))


@dataclass(frozen=True)
class Ref:
    file_id: str
    guid: str | None = None

    @property
    def is_null(self) -> bool:
        return self.file_id == "0"

    @property
    def local(self) -> bool:
        return self.guid is None


def parse_ref(v: Any) -> Ref | None:
    if isinstance(v, dict) and "fileID" in v:
        return Ref(str(v["fileID"]), (str(v["guid"]) if v.get("guid") else None))
    return None


def iter_refs(obj: Any, path: str = "") -> Iterator[tuple[str, Ref]]:
    """Every {fileID: ..} reference below `obj`, with the dotted field path."""
    if isinstance(obj, dict):
        if "fileID" in obj and set(obj) <= {"fileID", "guid", "type"}:
            r = parse_ref(obj)
            if r:
                yield path, r
            return
        for k, v in obj.items():
            yield from iter_refs(v, f"{path}.{k}" if path else str(k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from iter_refs(v, f"{path}[{i}]")


@dataclass
class AssetFile:
    rel: str
    kind: str
    docs: list[Doc] = field(default_factory=list)
    by_id: dict[str, Doc] = field(default_factory=dict)
    errors: list[tuple[Doc | None, str]] = field(default_factory=list)   # (doc, message)


class Project:
    def __init__(self, assets: Path, project_settings: Path | None = None) -> None:
        self.assets = Path(assets).resolve()
        self.root = self.assets.parent
        if project_settings is None:
            cand = self.root / "ProjectSettings"
            project_settings = cand if cand.is_dir() else None
        self.settings = Path(project_settings) if project_settings else None
        self.guid_path: dict[str, str] = {}
        self.path_guid: dict[str, str] = {}
        self._scan_meta()
        self._files: dict[str, AssetFile] = {}
        self.tags, self.layers = self._tag_table()
        self._pkg: tuple[set[str], bool] | None = None

    # --- paths ------------------------------------------------------------------------
    def rel(self, p: Path) -> str:
        return p.resolve().relative_to(self.root).as_posix()

    def in_scope(self, rel: str) -> bool:
        return not rel.startswith(SKIP_DIRS)

    def read(self, rel: str) -> str:
        return (self.root / rel).read_text(encoding="utf-8-sig", errors="replace").replace("\r\n", "\n")

    # --- guids ------------------------------------------------------------------------
    def _scan_meta(self) -> None:
        for m in self.assets.rglob("*.meta"):
            try:
                head = m.read_text(encoding="utf-8-sig", errors="replace")
            except OSError:
                continue
            g = re.search(r"(?m)^guid: ([0-9a-fA-F]{32})", head)
            if g:
                rel = self.rel(m)[:-5]
                self.guid_path[g.group(1).lower()] = rel
                self.path_guid[rel] = g.group(1).lower()

    @property
    def package_guids(self) -> set[str]:
        if self._pkg is None:
            self._pkg = self._scan_packages()
        return self._pkg[0]

    @property
    def packages_found(self) -> bool:
        _ = self.package_guids
        return bool(self._pkg and self._pkg[1])

    def _scan_packages(self) -> tuple[set[str], bool]:
        """GUIDs of package assets (ugui, TextMeshPro, post-processing, 2D sprite, ...) from PackageCache .meta files."""
        import os
        dirs = [Path(p) for p in os.environ.get("GAME_AUDIT_PACKAGE_DIRS", "").split(os.pathsep) if p]
        dirs += [self.root / "Library" / "PackageCache", self.root / "Packages",
                 Path.home() / "frognano-unity-workspaces" / "eval" / "_library-seed-redrunner" / "PackageCache"]
        out: set[str] = set()
        found = False
        rx = re.compile(r"(?m)^guid: ([0-9a-fA-F]{32})")
        for d in dirs:
            if not d.is_dir():
                continue
            for base, _dirs, files in os.walk(d):
                for fn in files:
                    if not fn.endswith(".meta"):
                        continue
                    try:
                        with open(os.path.join(base, fn), encoding="utf-8-sig", errors="replace") as fh:
                            g = rx.search(fh.read(400))
                    except OSError:
                        continue
                    if g:
                        out.add(g.group(1).lower())
                        found = True
            if found:
                break
        return out, found

    # --- yaml assets ------------------------------------------------------------------
    def yaml_paths(self) -> list[str]:
        out = []
        for p in sorted(self.assets.rglob("*")):
            if p.suffix in TEXT_YAML and p.is_file():
                r = self.rel(p)
                if self.in_scope(r):
                    out.append(r)
        return out

    def asset(self, rel: str) -> AssetFile | None:
        if rel in self._files:
            return self._files[rel]
        path = self.root / rel
        if not path.is_file():
            return None
        text = self.read(rel)
        af = AssetFile(rel, path.suffix)
        if not text.startswith("%YAML") and "--- !u!" not in text[:200]:
            # not a Unity text asset (binary or force-text off): nothing to parse
            if text.startswith("\ufeff") or text[:1] == "\x00" or "\x00" in text[:64]:
                self._files[rel] = af
                return af
        matches = list(_DOC_START.finditer(text))
        for i, m in enumerate(matches):
            end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
            line = text.count("\n", 0, m.start()) + 1
            d = Doc(rel, m.group(2), int(m.group(1)), bool(m.group(3)), line, text[m.start():end])
            af.docs.append(d)
            if d.file_id in af.by_id:
                af.errors.append((d, f"duplicate fileID {d.file_id}"))
            af.by_id[d.file_id] = d
        if text.strip() and not matches:
            af.errors.append((None, "no Unity YAML document header (--- !u!<class> &<fileID>) found"))
        for d in af.docs:
            _ = d.data
            if d.error:
                af.errors.append((d, d.error))
        self._files[rel] = af
        return af

    def all_assets(self) -> Iterator[AssetFile]:
        for rel in self.yaml_paths():
            a = self.asset(rel)
            if a:
                yield a

    # --- scripts ----------------------------------------------------------------------
    def cs_paths(self) -> list[str]:
        return sorted(self.rel(p) for p in self.assets.rglob("*.cs") if self.in_scope(self.rel(p)))

    # --- tags / layers ----------------------------------------------------------------
    def _tag_table(self) -> tuple[set[str] | None, dict[int, str] | None]:
        if not self.settings:
            return None, None
        p = self.settings / "TagManager.asset"
        if not p.is_file():
            return None, None
        tags: set[str] = set()
        layers: dict[int, str] = {}
        section, idx = None, 0
        for line in p.read_text(encoding="utf-8-sig").splitlines():
            if line.startswith("  tags:"):
                section = "tags"
                continue
            if line.startswith("  layers:"):
                section, idx = "layers", 0
                continue
            if line.startswith("  - "):
                v = line[4:].strip()
                if section == "tags" and v:
                    tags.add(v)
                elif section == "layers":
                    if v:
                        layers[idx] = v
                    idx += 1
            elif line.startswith("  ") and not line.startswith("   "):
                section = None
        return tags, layers


BUILTIN_TAGS = {"Untagged", "Respawn", "Finish", "EditorOnly", "MainCamera", "Player", "GameController"}
BUILTIN_LAYERS = {0: "Default", 1: "TransparentFX", 2: "Ignore Raycast", 4: "Water", 5: "UI"}


def is_builtin_guid(g: str) -> bool:
    return g.startswith("0000000000000000")
