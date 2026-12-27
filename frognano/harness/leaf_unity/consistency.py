"""Checks of a Unity project against itself (v4: P1, P3, P4; unity.consistency).

The exam of 2026-12-13 showed where the full harness still fails: the agent never reaches the
faulty spot (F4 put it in its top 5 in 14 of 30 tasks), although the project's own data name
it. Each check below compares the project with itself, never with the clean project or the
task's tests:

- exception frames: a failing test's stack names the first project frame (Unity writes
  "(at Assets/...:N)", which the v1 frame parser does not read); the line is shown with the
  serialized fields it uses that are empty or point nowhere on some instance of that class.
- named objects: a failure message names an object ("Water 'Water (18)' ... in the block of
  Middle_9"); the object is located (file:line) and compared with the objects of the same
  name stem ("Water", "Water (3)", ...) and the other instances of its scripts: a flag, tag,
  layer, component or reference that differs from a large majority is shown.
- unreferenced assets: a failure names an asset ("missing Middle_6") that nothing refers to,
  while its siblings are listed somewhere: the list's file, key and lines are shown.
- name tables: a layer or tag name used in C# (LayerMask.NameToLayer, GetMask, CompareTag,
  .tag ==, FindWithTag; string constants resolved) or in YAML (m_TagString) that
  ProjectSettings/TagManager.asset does not define.
- events never raised: a C# event that other code subscribes to, or a UnityEvent field, that
  nothing raises.
- dangling references: a {fileID: N} in a prefab or scene that is not in that file.

`annotate_read` (unity.read_annotations) adds what a Read of a file does not show: the asset
path of each GUID, the name of each m_Layer, and a note on a C# line whose layer or tag name
is not defined.

A majority means at least 3 peers and at least 80 % of them agreeing; nothing is tuned to a
task. Everything is read from text files; nothing runs in Unity. A check that fails is
skipped: a hint must never break the episode.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from frognano.harness.leaf_unity import game_profile, peer_flags, peer_template
from frognano.harness.leaf_unity.code_asset_graph import tokenize_identifier
from frognano.harness.leaf_unity.prefab_fields import (
    GuidIndex,
    _line_numbers,
    _name,
    _object_path,
)
from frognano.unity import yaml_edits as ye

MARK = "[harness]"
HEADER = "Checks of the project against itself (harness; they compare the project with its own data):"
_MAX_FINDINGS = 6
_MAX_CHARS = 2200
_MIN_PEERS = 3
_MAJORITY = 0.8
_BUILTIN_TAGS = frozenset(
    {
        "Untagged",
        "Respawn",
        "Finish",
        "EditorOnly",
        "MainCamera",
        "Player",
        "GameController",
    }
)
_SKIP_FIELDS = frozenset(
    {
        "m_GameObject",
        "m_ObjectHideFlags",
        "m_CorrespondingSourceObject",
        "m_PrefabInstance",
        "m_PrefabAsset",
        "m_PrefabInternal",
        "m_PrefabParentObject",
        "m_Script",
        "m_EditorHideFlags",
        "m_EditorClassIdentifier",
        "m_Name",
        "serializedVersion",
        "m_Father",
        "m_Children",
        "m_RootOrder",
        "m_LocalPosition",
        "m_LocalRotation",
        "m_LocalScale",
        "m_LocalEulerAnglesHint",
        "m_ConstrainProportionsScale",
    }
)
_NO_FIELD_COMPARE = frozenset({"Transform", "RectTransform"})
_FIELD = re.compile(r"^  (\w+):(?: (.*))?$")
_SUBFIELD = re.compile(r"^    (\w+): (.*)$")
_REF = re.compile(r"^\{fileID: (-?\d+)(?:, guid: ([0-9a-f]{32}), type: -?\d+)?\}$")
_LOCAL_REF = re.compile(r"\{fileID: (-?\d+)\}")
_SCRIPT = re.compile(r"m_Script: \{fileID: -?\d+, guid: ([0-9a-f]{32})")
_STEM = re.compile(r"\s*\(\d+\)$")
_GUID_LINE = re.compile(r"guid: ([0-9a-f]{32})")
_TEXT_ASSETS = (
    ".prefab",
    ".unity",
    ".asset",
    ".controller",
    ".anim",
    ".mat",
    ".overrideController",
)


@dataclass
class Comp:
    type: str  # the built-in type, or the script class of a MonoBehaviour
    file_id: str
    line: int
    fields: dict[
        str, tuple[str, str, int]
    ]  # name -> (normalised value, raw value, line)


@dataclass
class Obj:
    file: str
    file_id: str
    name: str
    path: str
    line: int
    attrs: dict[str, tuple[str, int]]
    comps: list[Comp] = field(default_factory=list)

    @property
    def stem(self) -> str:
        return _STEM.sub("", self.name).strip()

    def first(self, ctype: str) -> Comp | None:
        return next((c for c in self.comps if c.type == ctype), None)


@dataclass
class Finding:
    kind: str
    priority: int
    text: str
    # Code-peer findings are shown only when the words of both parts ("Class|method call")
    # meet the failure or the report.
    subject: str = ""
    # v61-peer (unity.peer_component_template): lines shown under the finding (peer_template.py).
    template: str = ""


@dataclass
class Failure:
    test: str
    message: str
    stack: str


@dataclass
class _File:
    mtime: float
    objects: list[Obj]
    dangling: list[tuple[int, str, str]]  # line, owner description, fileID


class ProjectModel:
    """The prefabs, scenes, scripts and name tables of a project, parsed on first use and
    kept per file while its mtime is unchanged."""

    def __init__(self, project: Path, guids: GuidIndex | None = None) -> None:
        self.project = Path(project)
        self.guids = guids or GuidIndex(self.project)
        self._files: dict[str, _File] = {}
        self._texts: dict[str, tuple[float, str]] = {}

    # --- files ------------------------------------------------------------------------

    def _rel(self, path: Path) -> str:
        return path.relative_to(self.project).as_posix()

    def text(self, rel: str) -> str | None:
        path = self.project / rel
        try:
            mtime = path.stat().st_mtime
        except OSError:
            return None
        cached = self._texts.get(rel)
        if cached is None or cached[0] != mtime:
            try:
                text = path.read_text(encoding="utf-8", errors="replace").replace(
                    "\r\n", "\n"
                )
            except OSError:
                return None
            cached = (mtime, text)
            self._texts[rel] = cached
        return cached[1]

    def _scene_files(self) -> list[str]:
        assets = self.project / "Assets"
        if not assets.is_dir():
            return []
        found = [*assets.rglob("*.prefab"), *assets.rglob("*.unity")]
        return sorted(self._rel(p) for p in found if "/Tests/" not in p.as_posix())

    def _parsed(self, rel: str) -> _File | None:
        path = self.project / rel
        try:
            mtime = path.stat().st_mtime
        except OSError:
            return None
        cached = self._files.get(rel)
        if cached is None or cached.mtime != mtime:
            text = self.text(rel)
            if text is None:
                return None
            objects, dangling = _parse_file(text, rel, self.guids)
            cached = _File(mtime, objects, dangling)
            self._files[rel] = cached
        return cached

    def objects(self) -> list[Obj]:
        out: list[Obj] = []
        for rel in self._scene_files():
            parsed = self._parsed(rel)
            if parsed is not None:
                out.extend(parsed.objects)
        return out

    def dangling(self) -> list[tuple[str, int, str, str]]:
        out = []
        for rel in self._scene_files():
            parsed = self._parsed(rel)
            if parsed is not None:
                out.extend(
                    (rel, line, owner, fid) for line, owner, fid in parsed.dangling
                )
        return out

    def scripts(self) -> dict[str, str]:
        assets = self.project / "Assets"
        out = {}
        if not assets.is_dir():
            return out
        for path in sorted(assets.rglob("*.cs")):
            rel = self._rel(path)
            if "/Tests/" in rel or "/Editor/" in rel:
                continue
            text = self.text(rel)
            if text is not None:
                out[rel] = text
        return out

    def tag_table(self) -> tuple[list[str], dict[int, str]] | None:
        text = self.text("ProjectSettings/TagManager.asset")
        if text is None:
            return None
        tags: list[str] = []
        layers: dict[int, str] = {}
        section = None
        index = 0
        for line in text.split("\n"):
            if line.startswith("  tags:"):
                section = "tags"
                continue
            if line.startswith("  layers:"):
                section, index = "layers", 0
                continue
            if not line.startswith("  - "):
                if line.startswith("  ") and not line.startswith("   "):
                    section = None
                continue
            value = line[4:].strip()
            if section == "tags" and value:
                tags.append(value)
            elif section == "layers":
                if value:
                    layers[index] = value
                index += 1
        return tags, layers

    def referrers(self, guid: str, *, skip: str = "") -> list[str]:
        """The text assets (prefabs, scenes, .asset, ...) whose text contains this GUID."""
        return sorted(rel for rel in self._guid_refs().get(guid, ()) if rel != skip)

    def _guid_refs(self) -> dict[str, set[str]]:
        assets = self.project / "Assets"
        stamp = []
        for path in assets.rglob("*"):
            if path.suffix in _TEXT_ASSETS:
                try:
                    stamp.append((self._rel(path), path.stat().st_mtime))
                except OSError:
                    continue
        key = tuple(sorted(stamp))
        if getattr(self, "_refs_key", None) != key:
            index: dict[str, set[str]] = defaultdict(set)
            for rel, _ in key:
                for guid in set(_GUID_LINE.findall(self.text(rel) or "")):
                    index[guid].add(rel)
            self._refs_key, self._refs = key, index
        return self._refs

    def guid_of(self, rel: str) -> str | None:
        meta = self.text(rel + ".meta")
        match = _GUID_LINE.search(meta or "")
        return match.group(1) if match else None


def _parse_file(
    text: str, rel: str, guids: GuidIndex
) -> tuple[list[Obj], list[tuple[int, str, str]]]:
    docs = ye.documents(text)
    by_id = {d.file_id: d for d in docs}
    lines = _line_numbers(text)
    objects: dict[str, Obj] = {}
    for doc in docs:
        head = doc.text.split("\n", 1)[0]
        if doc.class_id != 1 or "stripped" in head or "m_Name:" not in doc.text:
            continue
        line = lines.get(doc.file_id, 0)
        attrs = {
            key: (value[0], value[2])
            for key, value in _fields(doc.text, line, set()).items()
            if key in ("m_IsActive", "m_TagString", "m_Layer")
        }
        objects[doc.file_id] = Obj(rel, doc.file_id, _name(doc), "", line, attrs)
    for doc in docs:
        if doc.class_id == 1:
            continue
        owner = re.search(r"(?m)^  m_GameObject: \{fileID: (-?\d+)\}", doc.text)
        if not owner or owner.group(1) not in objects:
            continue
        ctype = doc.type
        if ctype == "MonoBehaviour":
            script = _SCRIPT.search(doc.text)
            path = guids.path(script.group(1)) if script else None
            ctype = Path(path).stem if path else "MonoBehaviour"
        line = lines.get(doc.file_id, 0)
        objects[owner.group(1)].comps.append(
            Comp(ctype, doc.file_id, line, _fields(doc.text, line, by_id))
        )
    for obj in objects.values():
        try:
            obj.path = _object_path(by_id[obj.file_id], by_id)
        except Exception:  # noqa: BLE001 - a path is only a label
            obj.path = obj.name
    dangling = []
    for doc in docs:
        if "stripped" in doc.text.split("\n", 1)[0]:
            continue
        start = lines.get(doc.file_id, 0)
        for offset, line in enumerate(doc.text.split("\n")):
            for fid in _LOCAL_REF.findall(line):
                if fid != "0" and fid not in by_id:
                    owner_obj = None
                    owner = re.search(
                        r"(?m)^  m_GameObject: \{fileID: (-?\d+)\}", doc.text
                    )
                    if owner and owner.group(1) in objects:
                        owner_obj = objects[owner.group(1)]
                    elif doc.file_id in objects:
                        owner_obj = objects[doc.file_id]
                    key = line.strip().split(":")[0].lstrip("- ")
                    label = f"{doc.type}.{key}"
                    if owner_obj is not None:
                        label = f"{label} on '{owner_obj.name}'"
                    dangling.append((start + offset, label, fid))
    return list(objects.values()), dangling


def _fields(text: str, start: int, ids: Any) -> dict[str, tuple[str, str, int]]:
    out: dict[str, tuple[str, str, int]] = {}
    rows = text.split("\n")
    i = 2
    while i < len(rows):
        match = _FIELD.match(rows[i])
        if not match:
            i += 1
            continue
        key, value = match.group(1), (match.group(2) or "").strip()
        j = i
        if value.startswith("{") and not value.endswith("}"):
            while (
                j + 1 < len(rows)
                and rows[j + 1].startswith("    ")
                and not value.endswith("}")
            ):
                j += 1
                value = f"{value} {rows[j].strip()}"
        if value:
            out[key] = (_norm(value, ids), value, start + i)
        else:
            k = i + 1
            while k < len(rows) and rows[k].startswith("    "):
                sub = _SUBFIELD.match(rows[k])
                if sub and sub.group(1) != "serializedVersion":
                    raw = sub.group(2).strip()
                    if raw and not raw.startswith("-"):
                        out[f"{key}.{sub.group(1)}"] = (_norm(raw, ids), raw, start + k)
                k += 1
            j = k - 1
        i = j + 1
    return out


def _norm(value: str, ids: Any) -> str:
    match = _REF.match(value)
    if not match:
        return value
    fid, guid = match.groups()
    if guid:
        return f"asset:{guid}:{fid}"
    if fid == "0":
        return "none"
    return "local" if fid in ids else "missing"


def _shown(value: str, guids: GuidIndex) -> str:
    if value == "none":
        return "{fileID: 0} (empty)"
    if value == "local":
        return "a reference to an object in the same file"
    if value == "missing":
        return "a fileID that is not in the file"
    if value.startswith("asset:"):
        guid = value.split(":")[1]
        path = guids.path(guid)
        return path.split("/")[-1] if path else f"guid {guid}"
    return value


def _majority(values: Iterable[str | None]) -> tuple[str | None, int, int]:
    present = [v for v in values if v is not None]
    if not present:
        return None, 0, 0
    value, count = Counter(present).most_common(1)[0]
    return value, count, len(present)


def _strong(count: int, total: int) -> bool:
    return total >= _MIN_PEERS and count >= _MIN_PEERS and count >= _MAJORITY * total


# --- per-object comparison ------------------------------------------------------------


@dataclass(frozen=True)
class Diff:
    what: str  # "BoxCollider2D.m_IsTrigger", "m_TagString", "BoxCollider2D count"
    mine: str
    usual: str
    agree: int
    total: int
    line: int
    peers: str  # "objects named 'Water...'" or "RedCharacter components"


class Peers:
    def __init__(
        self, objects: list[Obj], scripts: frozenset[str] = frozenset()
    ) -> None:
        self.scripts = scripts  # class names of the project's own scripts
        self.by_stem: dict[str, list[Obj]] = defaultdict(list)
        self.by_class: dict[str, list[tuple[Obj, Comp]]] = defaultdict(list)
        for obj in objects:
            self.by_stem[obj.stem].append(obj)
            for comp in obj.comps:
                self.by_class[comp.type].append((obj, comp))

    def kind(self, obj: Obj) -> tuple[str, frozenset[str]]:
        """What an object is: its script classes, else whether it has any component other
        than its Transform (a container named "Coin" is not a coin)."""
        scripts = frozenset(c.type for c in obj.comps if c.type in self.scripts)
        if scripts:
            return "scripts", scripts
        if any(c.type not in _NO_FIELD_COMPARE for c in obj.comps):
            return "builtin", frozenset()
        return "empty", frozenset()

    def alike(self, a: Obj, b: Obj) -> bool:
        kind_a, scripts_a = self.kind(a)
        kind_b, scripts_b = self.kind(b)
        if kind_a != kind_b:
            return False
        return kind_a != "scripts" or bool(scripts_a & scripts_b)

    def diffs(self, obj: Obj, guids: GuidIndex) -> list[Diff]:
        out: list[Diff] = []
        named = [
            o
            for o in self.by_stem.get(obj.stem, [])
            if o is not obj and self.alike(o, obj)
        ]
        label = f"objects named '{obj.stem}...'"
        if len(named) >= _MIN_PEERS:
            for attr in ("m_IsActive", "m_TagString", "m_Layer"):
                mine = obj.attrs.get(attr)
                usual, agree, total = _majority(
                    o.attrs.get(attr, (None, 0))[0] for o in named
                )
                if (
                    mine
                    and usual is not None
                    and mine[0] != usual
                    and _strong(agree, total)
                ):
                    out.append(Diff(attr, mine[0], usual, agree, total, mine[1], label))
            types = {c.type for c in obj.comps} | {
                c.type for o in named for c in o.comps
            }
            for ctype in sorted(types):
                mine_n = sum(c.type == ctype for c in obj.comps)
                usual, agree, total = _majority(
                    str(sum(c.type == ctype for c in o.comps)) for o in named
                )
                if usual is not None and str(mine_n) != usual and _strong(agree, total):
                    out.append(
                        Diff(
                            f"{ctype} count",
                            str(mine_n),
                            usual,
                            agree,
                            total,
                            obj.line,
                            label,
                        )
                    )
        seen: set[str] = set()
        for comp in obj.comps:
            if comp.type in seen or comp.type in _NO_FIELD_COMPARE:
                continue
            seen.add(comp.type)
            if comp.type in self.scripts:
                others = [
                    c for o, c in self.by_class.get(comp.type, []) if o is not obj
                ]
                group = f"{comp.type} components"
            else:
                others = [
                    c for o in named for c in [o.first(comp.type)] if c is not None
                ]
                group = label
            if len(others) < _MIN_PEERS:
                continue
            for name, (mine, _raw, line) in comp.fields.items():
                if name.split(".")[0] in _SKIP_FIELDS:
                    continue
                usual, agree, total = _majority(
                    c.fields[name][0] if name in c.fields else None for c in others
                )
                if usual is not None and mine != usual and _strong(agree, total):
                    out.append(
                        Diff(
                            f"{comp.type}.{name}",
                            mine,
                            usual,
                            agree,
                            total,
                            line,
                            group,
                        )
                    )
        return out


def _peers(model: ProjectModel) -> Peers:
    return Peers(model.objects(), frozenset(Path(rel).stem for rel in model.scripts()))


def _diff_text(diff: Diff, guids: GuidIndex) -> str:
    if diff.what.endswith(" count"):
        ctype = diff.what[: -len(" count")]
        mine = "no" if diff.mine == "0" else diff.mine
        return (
            f"has {mine} {ctype} (line {diff.line}); {diff.agree} of {diff.total} {diff.peers} "
            f"have {diff.usual}"
        )
    return (
        f"{diff.what} is {_shown(diff.mine, guids)} at line {diff.line}; {diff.agree} of "
        f"{diff.total} {diff.peers} have {_shown(diff.usual, guids)}"
    )


# --- message parsing ------------------------------------------------------------------

_NAMED = re.compile(r"\b([A-Z]\w*) '([^'\[\]:]{1,80})'")
_MISSING = re.compile(r"\bmissing ([A-Za-z_][\w]*(?:\s*,\s*[A-Za-z_]\w*)*)")
_TEST_ARG = re.compile(r"\(\"([A-Za-z_]\w*)\"\)")
_UNITY_FRAME = re.compile(
    r"^\s*(?P<method>[^\s(]+)\s*\((?P<args>[^)]*)\)\s*\(at (?P<path>[^)]*?):(?P<line>\d+)\)",
    re.M,
)
_MONO_FRAME = re.compile(
    r"at (?P<method>\S+) \((?P<args>[^)]*)\) \[0x[0-9a-f]+\] in (?P<path>.+?):(?P<line>\d+)"
)


def project_frame(stack: str) -> tuple[str, str, int] | None:
    """(method, Assets/... path, line) of the innermost frame in the project's own code."""
    frames = []
    for match in [
        *_UNITY_FRAME.finditer(stack or ""),
        *_MONO_FRAME.finditer(stack or ""),
    ]:
        path = match.group("path").replace("\\", "/")
        if "Assets/" not in path:
            continue
        rel = "Assets/" + path.split("Assets/", 1)[1]
        if rel.startswith("Assets/Tests/"):
            continue
        frames.append(
            (match.start(), match.group("method"), rel, int(match.group("line")))
        )
    if not frames:
        return None
    _, method, rel, line = min(frames)
    return method, rel, line


def named_entities(
    failures: list[Failure],
) -> tuple[list[tuple[str, str | None, str]], list[str], list[str]]:
    """Objects named in the failures (name, block, the word before the name), the blocks
    named on their own, and the assets a failure says are missing."""
    objects: list[tuple[str, str | None, str]] = []
    blocks: list[str] = []
    missing: list[str] = []
    for failure in failures:
        text = failure.message
        block_names = [a or b for a, b in game_profile.active().container_name.findall(text)] + _TEST_ARG.findall(
            failure.test
        )
        block = block_names[0] if block_names else None
        for kind, name in _NAMED.findall(text):
            if kind.lower() in ("message", "exception"):
                continue
            item = (name.strip(), block, kind)
            if item not in objects:
                objects.append(item)
        for name in block_names:
            if name not in blocks:
                blocks.append(name)
        for group in _MISSING.findall(text):
            for name in re.split(r"\s*,\s*", group):
                if name and name not in missing:
                    missing.append(name)
    return objects, blocks, missing


# --- checks ---------------------------------------------------------------------------


def check(
    model: ProjectModel,
    failures: list[Failure],
    context: str = "",
    *,
    fixes: bool = False,
    strict: bool = False,
    peers_override_only: bool = False,
) -> list[Finding]:
    """The findings for these failures, most specific first. `context` is the bug report:
    a code-peer finding (a method or subscriber unlike its siblings) is kept only when its
    class, method or call shares a word with the report or the failures.

    v5 (both off by default): `fixes` (unity.finding_fixes) adds to a field finding the value
    to write and a ready Edit (edit_guidance.fix_for); `strict` (unity.strict_checks) shows an
    object's further differences only at 95 % agreement, leaves out a prefab's own root when
    copies of the named object exist elsewhere, and keeps a code-peer finding only when its
    class shares a word with the bug report itself."""
    findings: list[Finding] = []
    peers: Peers | None = None

    def get_peers() -> Peers:
        nonlocal peers
        if peers is None:
            peers = _peers(model)
        return peers

    for run in (
        lambda: _exception_frames(model, failures, get_peers, fixes=fixes),
        lambda: _named_objects(model, failures, get_peers, fixes=fixes, strict=strict),
        lambda: _name_tables(model),
        lambda: _events(model),
        lambda: _override_peers(model, overrides_only=peers_override_only),
        lambda: _unsubscribe_peers(model),
        lambda: _animator_names(model),
        lambda: _dangling(model),
    ):
        try:
            findings.extend(run())
        except Exception:  # noqa: BLE001 - a hint must never break the episode
            continue
    # The report, the failure messages and the first project frame: not the test names, which
    # in a broken scene cover the whole game.
    frames = [project_frame(f.stack) for f in failures]
    words = set(
        tokenize_identifier(
            " ".join(
                [
                    context,
                    *(f.message for f in failures),
                    *(frame[0] for frame in frames if frame),
                ]
            )
        )
    )
    findings = [f for f in findings if _relevant(f.subject, words)]
    if strict:
        # "EndScreen.Start does not call Find()" under a failure that mentions the end screen:
        # the class must be one the bug report itself is about.
        report = set(tokenize_identifier(context))
        findings = [
            f
            for f in findings
            if not f.subject
            or set(tokenize_identifier(f.subject.split("|", 1)[0])) & report
        ]
    unique: list[Finding] = []
    for item in sorted(findings, key=lambda f: f.priority):
        if all(item.text != other.text for other in unique):
            unique.append(item)
    if peer_flags.enabled("peer_component_template"):
        peer_template.attach(model, unique[:_MAX_FINDINGS])
    return unique


def _relevant(subject: str, words: set[str]) -> bool:
    if not subject:
        return True
    return all(set(tokenize_identifier(part)) & words for part in subject.split("|"))


def render(findings: list[Finding]) -> str:
    if not findings:
        return ""
    lines = [HEADER]
    used = len(HEADER)
    for finding in findings[:_MAX_FINDINGS]:
        line = f"- {finding.text}"
        if used + len(line) > _MAX_CHARS:
            break
        lines.append(line)
        used += len(line) + 1
        if finding.template:
            # v61-peer: outside the 2200-char budget, at most peer_template.MAX_CHARS.
            lines.append(finding.template)
    return "\n".join(lines)


def _exception_frames(
    model: ProjectModel, failures: list[Failure], get_peers: Any, *, fixes: bool = False
) -> list[Finding]:
    out: list[Finding] = []
    seen: set[tuple[str, int]] = set()
    for failure in failures:
        frame = project_frame(failure.stack)
        if frame is None:
            continue
        method, rel, number = frame
        if (rel, number) in seen:
            continue
        seen.add((rel, number))
        source = model.text(rel)
        code = ""
        if source:
            rows = source.split("\n")
            if 0 < number <= len(rows):
                code = rows[number - 1].strip()
        short = ".".join(method.split(".")[-2:])
        exception = re.search(r"\[Exception\] (\w+)", failure.message)
        what = exception.group(1) if exception else "The failure"
        text = f"{what} is thrown in {short}, {rel}:{number}"
        if code:
            text += f": `{code[:160]}`"
        cls = Path(rel).stem
        empty = []
        fix = ""
        if code:
            used = set(re.findall(r"\b([A-Za-z_]\w*)\b", code))
            for obj, comp in get_peers().by_class.get(cls, []):
                for name in sorted(used):
                    value = comp.fields.get(name)
                    if value and value[0] in ("none", "missing"):
                        empty.append(
                            f"{name} is {_shown(value[0], model.guids)} on {cls} of "
                            f"'{obj.path}' in {obj.file}:{value[2]}"
                        )
                        if fixes and not fix:
                            fix = _fix(model, get_peers(), obj, comp, name)
        if empty:
            text += ". On that line " + "; ".join(empty[:3])
        text += "."
        if fix and len(empty) == 1:
            text += f" {fix}"
        out.append(Finding("exception_frame", 0, text))
    return out


def _fix(
    model: ProjectModel, peers: Peers, obj: Obj, comp: Comp | None, field_name: str
) -> str:
    """v5 (unity.finding_fixes): the value to write and a ready Edit, or ""."""
    from frognano.harness.leaf_unity import edit_guidance  # it imports this module

    try:
        return edit_guidance.fix_for(model, peers, obj, comp, field_name) or ""
    except Exception:  # noqa: BLE001 - a hint must never break the episode
        return ""


def _diff_part(obj: Obj, diff: Diff) -> tuple[Comp | None, str] | None:
    """The component (None for a GameObject flag) and field a Diff is about; None for a
    component count."""
    if diff.what.endswith(" count"):
        return None
    if diff.what in obj.attrs:
        return None, diff.what
    ctype, _, name = diff.what.partition(".")
    comp = next(
        (
            c
            for c in obj.comps
            if c.type == ctype and c.fields.get(name, ("", "", -1))[2] == diff.line
        ),
        None,
    )
    return (comp, name) if comp is not None else None


def _named_objects(
    model: ProjectModel,
    failures: list[Failure],
    get_peers: Any,
    *,
    fixes: bool = False,
    strict: bool = False,
) -> list[Finding]:
    objects, blocks, missing = named_entities(failures)
    out: list[Finding] = []
    if not (objects or blocks or missing):
        return out
    peers: Peers = get_peers()
    all_objects = [o for group in peers.by_stem.values() for o in group]
    named_blocks = set()
    for name, block, kind in objects[:6]:
        candidates = [o for o in all_objects if o.name == name]
        typed = [o for o in candidates if any(c.type == kind for c in o.comps)]
        if typed:  # "Coin 'Coin'": the object with a Coin component, not the container
            candidates = typed
        if block:
            in_block = [
                o
                for o in candidates
                if Path(o.file).stem == block or o.path.split("/")[0] == block
            ]
            if in_block:
                candidates = in_block
                named_blocks.add(block)
        if strict:
            # The root of the object's own prefab (Water.prefab's 'Water') is the template, not
            # the copy a failing level uses, when copies exist elsewhere.
            copies = [
                o
                for o in candidates
                if not (Path(o.file).stem == o.name and "/" not in o.path)
            ]
            if copies:
                candidates = copies
        scored = []
        for obj in candidates[:40]:
            diffs = peers.diffs(obj, model.guids)
            if strict and len(diffs) > 1:
                diffs = diffs[:1] + [d for d in diffs[1:] if d.agree >= 0.95 * d.total]
            scored.append((-len(diffs), obj.file, obj, diffs))
        scored.sort(key=lambda item: (item[0], item[1]))
        shown_any = False
        for _, _, obj, diffs in scored[:2]:
            if not diffs:
                continue
            shown_any = True
            text = (
                f"'{obj.path}' ({obj.file}:{obj.line}) differs from its peers: "
                + "; ".join(_diff_text(d, model.guids) for d in diffs[:3])
            )
            text += "."
            if fixes:
                for diff in diffs[:1]:
                    part = _diff_part(obj, diff)
                    fix = _fix(model, peers, obj, part[0], part[1]) if part else ""
                    if fix:
                        text += f" {fix}"
            out.append(Finding("named_object", 1, text))
        # A named object like its peers gets no line: "matches its peers" would read as "this
        # object is fine", which is wrong for a value its peers legitimately vary in.
        del shown_any
        if not candidates and kind in peers.by_class:
            out.append(
                Finding(
                    "named_object_absent",
                    2,
                    f"No prefab or scene under Assets/ has an object named '{name}'.",
                )
            )
    for block in blocks[:2]:
        if block in named_blocks:
            continue
        out.extend(_block_scan(model, peers, block))
    for name in missing[:3]:
        out.extend(_unreferenced(model, name))
    return out


def _block_scan(model: ProjectModel, peers: Peers, block: str) -> list[Finding]:
    files = [rel for rel in model._scene_files() if Path(rel).stem == block]
    if len(files) != 1:
        return []
    groups: dict[tuple[str, str, str], list[tuple[Obj, Diff]]] = defaultdict(list)
    for obj in [
        o for group in peers.by_stem.values() for o in group if o.file == files[0]
    ]:
        for diff in peers.diffs(obj, model.guids):
            # Only what decides how the game treats an object (its tag, layer, active flag):
            # without a named object the evidence is weak, and blocks hold many one-off
            # component layouts.
            if diff.what.startswith(("m_TagString", "m_Layer", "m_IsActive")):
                groups[(diff.what, diff.mine, diff.usual)].append((obj, diff))
    out = []
    for (what, mine, usual), items in sorted(
        groups.items(), key=lambda kv: -len(kv[1])
    )[:2]:
        names = ", ".join(f"'{o.name}' line {d.line}" for o, d in items[:4])
        more = f" and {len(items) - 4} more" if len(items) > 4 else ""
        if what.endswith(" count"):
            what_text = f"have {'no' if mine == '0' else mine} {what[: -len(' count')]}"
            usual_text = f"have {usual}"
        else:
            what_text = f"have {what} {_shown(mine, model.guids)}"
            usual_text = f"have {_shown(usual, model.guids)}"
        out.append(
            Finding(
                "block_scan",
                3,
                f"In {files[0]} (the {block} block named by the failure), {len(items)} object(s) "
                f"({names}{more}) {what_text}, while most objects with the same names elsewhere "
                f"{usual_text}.",
            )
        )
    return out


def _unreferenced(model: ProjectModel, name: str) -> list[Finding]:
    """A named asset that is not in the list where its siblings (same name pattern, same
    folder) are listed, e.g. a block left out of the generator's list."""
    assets = model.project / "Assets"
    files = [
        p
        for p in assets.rglob(f"{name}.*")
        if p.suffix in (".prefab", ".asset") and p.stem == name
    ]
    if len(files) != 1:
        return []
    rel = model._rel(files[0])
    guid = model.guid_of(rel)
    if not guid:
        return []
    pattern = re.sub(r"[_ ]?\d+$", "", name)
    siblings = [
        p
        for p in files[0].parent.iterdir()
        if p.suffix == files[0].suffix
        and p != files[0]
        and re.sub(r"[_ ]?\d+$", "", p.stem) == pattern
    ]
    sibling_guids = {model.guid_of(model._rel(p)): p.stem for p in siblings}
    sibling_guids.pop(None, None)
    if len(sibling_guids) < 2:
        return []
    counts: Counter[str] = Counter()
    for sguid in sibling_guids:
        for referrer in model.referrers(sguid):
            counts[referrer] += 1
    if not counts:
        return []
    where, count = counts.most_common(1)[0]
    if count < max(2, len(sibling_guids) // 2):
        return []
    where_text = model.text(where) or ""
    if guid in where_text:
        return []
    rows = where_text.split("\n")
    hits = [i + 1 for i, row in enumerate(rows) if any(g in row for g in sibling_guids)]
    key = ""
    if hits:
        for i in range(hits[0] - 1, -1, -1):
            match = re.match(r"^\s*(\w+):\s*$", rows[i])
            if match:
                key = f", {match.group(1)}"
                break
    span = f" (lines {hits[0]}-{hits[-1]})" if hits else ""
    others = model.referrers(guid, skip=rel)
    elsewhere = (
        f"; it is referenced only by {', '.join(others[:3])}"
        if others
        else "; nothing refers to it"
    )
    text = (
        f"{rel} is missing from {where}{key}{span}, where {count} of the other "
        f"{len(sibling_guids)} '{pattern}...' {files[0].suffix} files are listed{elsewhere}."
    )
    entry = _entry_like_siblings(model, rows, hits, sibling_guids, rel, guid)
    if entry:
        text += f" An entry like its siblings' would be: {entry}"
    return [Finding("unlisted_asset", 1, text)]


_ENTRY = re.compile(r"\{fileID: (-?\d+), guid: ([0-9a-f]{32}), type: (-?\d+)\}")


def _doc_kind(text: str, file_id: str, guids: GuidIndex) -> str | None:
    """The type of a document of a YAML file, with the script class for a MonoBehaviour."""
    for doc in ye.documents(text):
        if doc.file_id == file_id:
            if doc.type == "MonoBehaviour":
                script = _SCRIPT.search(doc.text)
                path = guids.path(script.group(1)) if script else None
                return f"MonoBehaviour:{Path(path).stem if path else '?'}"
            return doc.type
    return None


def _entry_like_siblings(
    model: ProjectModel,
    rows: list[str],
    hits: list[int],
    sibling_guids: dict,
    rel: str,
    guid: str,
) -> str:
    """The list entry that points at the same kind of object in `rel` as the siblings' entries
    point at in theirs (e.g. each block's root Block component)."""
    kinds = set()
    type_ids = set()
    for number in hits[:6]:
        match = _ENTRY.search(rows[number - 1])
        if not match:
            continue
        sibling_path = model.guids.path(match.group(2))
        sibling_text = model.text(sibling_path) if sibling_path else None
        if not sibling_text:
            continue
        kinds.add(_doc_kind(sibling_text, match.group(1), model.guids))
        type_ids.add(match.group(3))
    if len(kinds) != 1 or None in kinds or len(type_ids) != 1:
        return ""
    kind = kinds.pop()
    target = model.text(rel) or ""
    ids = [
        doc.file_id
        for doc in ye.documents(target)
        if _doc_kind(target, doc.file_id, model.guids) == kind
    ]
    if len(ids) != 1:
        return ""
    return f"`- {{fileID: {ids[0]}, guid: {guid}, type: {type_ids.pop()}}}` (its {kind.split(':')[-1]})."


def edit_check(
    model: ProjectModel, rel: str, before: str, after: str, *, fixes: bool = False
) -> str:
    """References an Edit or Write of a prefab, scene or .asset left pointing at nothing:
    a local fileID the file does not have, a GUID no asset has, or a fileID the referenced
    prefab or asset does not contain. Only what the edit added; "" when nothing.

    v5 (`fixes`, unity.finding_fixes): a local fileID that is an object of another prefab or
    asset is named, with the reference written the way another file is referred to."""
    if Path(rel).suffix not in _TEXT_ASSETS:
        return ""
    old = set(_broken(model, before))
    new = [item for item in _broken(model, after) if item not in old]
    if not new:
        return ""
    rows = []
    for key, number, reason in new[:3]:
        if fixes and key[0] == "local":
            reason += _elsewhere(model, key[1], rel)
        rows.append(f"line {number}: {reason}")
    return (
        f"{MARK} After this edit {rel} has a reference that points at nothing: "
        + "; ".join(rows)
        + "."
    )


def _elsewhere(model: ProjectModel, fid: str, rel: str) -> str:
    """v5: ", but it is the X in other.prefab: ... `{fileID, guid, type}`" or ""."""
    from frognano.harness.leaf_unity import edit_guidance  # it imports this module

    try:
        found = edit_guidance.cross_file_reference(model, fid, rel)
    except Exception:  # noqa: BLE001 - a hint must never break the episode
        return ""
    if found is None:
        return ""
    path, kind, value = found
    return (
        f", but it is the {kind} in {path}: a reference to an object of another file needs that "
        f"file's guid, `{value}`"
    )


def _broken(model: ProjectModel, text: str) -> list[tuple[tuple[str, ...], int, str]]:
    out = []
    ids = {doc.file_id for doc in ye.documents(text)}
    texts: dict[str, set[str] | None] = {}
    for number, row in enumerate(text.replace("\r\n", "\n").split("\n"), start=1):
        for fid in _LOCAL_REF.findall(row):
            if fid != "0" and fid not in ids:
                out.append(
                    (
                        ("local", fid, row.strip()),
                        number,
                        f"fileID {fid} is not in this file",
                    )
                )
        for fid, guid, _type in _ENTRY.findall(row):
            if guid.startswith("0000000000000000"):
                continue
            path = model.guids.path(guid)
            if path is None:
                out.append(
                    (("guid", guid, row.strip()), number, f"no asset has guid {guid}")
                )
                continue
            if Path(path).suffix not in (".prefab", ".asset", ".unity"):
                continue
            if path not in texts:
                target = model.text(path)
                texts[path] = (
                    {d.file_id for d in ye.documents(target)} if target else None
                )
            known = texts[path]
            if known is not None and fid not in known:
                out.append(
                    (
                        ("external", fid, guid, row.strip()),
                        number,
                        f"{path.split('/')[-1]} has no object with fileID {fid}",
                    )
                )
    return out


_CONST = re.compile(
    r"(?:\bconst\s+string|\bstatic\s+readonly\s+string)\s+(\w+)\s*=\s*\"([^\"]*)\""
)
_LAYER_USES = (
    (
        "LayerMask.NameToLayer",
        re.compile(r"LayerMask\s*\.\s*NameToLayer\s*\(\s*([^()]+?)\s*\)"),
    ),
    ("LayerMask.GetMask", re.compile(r"LayerMask\s*\.\s*GetMask\s*\(([^()]*)\)")),
)
_TAG_USES = (
    ("CompareTag", re.compile(r"CompareTag\s*\(\s*([^()]+?)\s*\)")),
    ("FindWithTag", re.compile(r"FindWithTag\s*\(\s*([^()]+?)\s*\)")),
    (
        "FindGameObjectsWithTag",
        re.compile(r"FindGameObjectsWithTag\s*\(\s*([^()]+?)\s*\)"),
    ),
    (
        "FindGameObjectWithTag",
        re.compile(r"FindGameObjectWithTag\s*\(\s*([^()]+?)\s*\)"),
    ),
    (".tag ==", re.compile(r"\.tag\s*[!=]=\s*(\"[^\"]*\"|[\w.]+)")),
)


def strip_comments(source: str) -> str:
    """Comments replaced by spaces; strings and line count kept."""
    out = []
    i, n = 0, len(source)
    while i < n:
        ch = source[i]
        if ch == '"':
            j = i + 1
            while j < n and source[j] != '"' and source[j] != "\n":
                j += 2 if source[j] == "\\" else 1
            out.append(source[i : j + 1])
            i = j + 1
        elif source.startswith("//", i):
            j = source.find("\n", i)
            j = n if j == -1 else j
            out.append(" " * (j - i))
            i = j
        elif source.startswith("/*", i):
            j = source.find("*/", i + 2)
            j = n if j == -1 else j + 2
            out.append(re.sub(r"[^\n]", " ", source[i:j]))
            i = j
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def name_uses(
    model: ProjectModel,
) -> list[tuple[str, str, str, int, str, str | None, int]]:
    """(kind, value, use, line, file, constant, constant line) for each layer or tag name
    the C# code uses, with string constants resolved."""
    scripts = {rel: strip_comments(text) for rel, text in model.scripts().items()}
    consts: dict[str, list[tuple[str, str, int]]] = defaultdict(list)
    for rel, text in scripts.items():
        for match in _CONST.finditer(text):
            consts[match.group(1)].append(
                (match.group(2), rel, text.count("\n", 0, match.start()) + 1)
            )
    out = []
    for rel, text in scripts.items():
        for kind, uses in (("layer", _LAYER_USES), ("tag", _TAG_USES)):
            for use, pattern in uses:
                for match in pattern.finditer(text):
                    line = text.count("\n", 0, match.start()) + 1
                    for arg in match.group(1).split(","):
                        arg = arg.strip()
                        if arg.startswith('"') and arg.endswith('"') and len(arg) >= 2:
                            out.append((kind, arg[1:-1], use, line, rel, None, 0))
                            continue
                        ident = arg.split(".")[-1]
                        if not re.fullmatch(r"\w+", ident or "") or ident not in consts:
                            continue
                        defs = consts[ident]
                        here = [d for d in defs if d[1] == rel]
                        value, crel, cline = (here or defs)[0]
                        out.append(
                            (
                                kind,
                                value,
                                use,
                                line,
                                rel,
                                f"{crel}:{cline} {ident}",
                                cline,
                            )
                        )
    return out


def _layer_list(layers: dict[int, str]) -> str:
    return ", ".join(f"{i} {name}" for i, name in sorted(layers.items()))


def _name_tables(model: ProjectModel) -> list[Finding]:
    table = model.tag_table()
    if table is None:
        return []
    tags, layers = table
    known_tags = set(tags) | _BUILTIN_TAGS
    out = []
    grouped: dict[tuple[str, str, str | None, str], list[int]] = defaultdict(list)
    for kind, value, use, line, rel, const, _cline in name_uses(model):
        defined = value in layers.values() if kind == "layer" else value in known_tags
        if not defined:
            grouped[(kind, value, const, f"{use} at {rel}")].append(line)
    for (kind, value, const, use_at), numbers in grouped.items():
        lines_text = ", ".join(str(n) for n in sorted(set(numbers)))
        where = (
            f'{const} = "{value}", used by {use_at}:{lines_text}'
            if const
            else f'"{value}" used by {use_at}:{lines_text}'
        )
        if kind == "layer":
            known = f"Defined layers: {_layer_list(layers)}."
        else:
            known = f"Defined tags: {', '.join(sorted(known_tags))}."
        out.append(
            Finding(
                "name_table",
                1,
                f'{where}: ProjectSettings/TagManager.asset defines no {kind} named "{value}". {known}',
            )
        )
    undefined: dict[str, list[Obj]] = defaultdict(list)
    for obj in model.objects():
        tag = obj.attrs.get("m_TagString")
        if tag and tag[0] not in known_tags:
            undefined[tag[0]].append(obj)
    for tag, objs in undefined.items():
        places = ", ".join(
            f"{o.file}:{o.attrs['m_TagString'][1]} '{o.name}'" for o in objs[:3]
        )
        out.append(
            Finding(
                "name_table",
                1,
                f'{len(objs)} object(s) have m_TagString "{tag}", which ProjectSettings/TagManager.asset '
                f"does not define ({places}). Defined tags: {', '.join(sorted(known_tags))}.",
            )
        )
    return out


_EVENT_DECL = re.compile(r"\bevent\s+[\w<>\[\],.\s]+?\s+(\w+)\s*;")
_UNITY_EVENT_CLASS = re.compile(r"\bclass\s+(\w+)\s*:\s*UnityEvent\b")


def _events(model: ProjectModel) -> list[Finding]:
    scripts = {rel: strip_comments(text) for rel, text in model.scripts().items()}
    declared: dict[str, list[tuple[str, int, str]]] = defaultdict(list)
    for rel, text in scripts.items():
        for match in _EVENT_DECL.finditer(text):
            line = text.count("\n", 0, match.start()) + 1
            declared[match.group(1)].append((rel, line, Path(rel).stem))
    out = []
    for name, decls in declared.items():
        subscribers = []
        for rel, text in scripts.items():
            for match in re.finditer(rf"\b{name}\s*\+=", text):
                subscribers.append(
                    f"{Path(rel).name}:{text.count(chr(10), 0, match.start()) + 1}"
                )
        if not subscribers:
            continue
        raised = False
        for rel, _line, _cls in decls:
            text = scripts[rel]
            for match in re.finditer(
                rf"\b{name}\s*(?:\?\s*\.\s*Invoke\s*|\.\s*Invoke\s*)?\(", text
            ):
                row = text[
                    text.rfind("\n", 0, match.start())
                    + 1 : text.find("\n", match.start())
                ]
                if "event" in row:
                    continue
                raised = True
                break
            if raised:
                break
        if raised:
            continue
        rel, line, cls = decls[0]
        files = ", ".join(Path(d[0]).name for d in decls)
        out.append(
            Finding(
                "event_never_raised",
                2,
                f"Event {cls}.{name} ({rel}:{line}) has {len(subscribers)} subscriber(s) "
                f"({', '.join(subscribers[:4])}) but nothing raises it: no {name}(...) or "
                f"{name}?.Invoke(...) call in {files}.",
            )
        )
    event_types = {"UnityEvent"}
    for text in scripts.values():
        event_types.update(_UNITY_EVENT_CLASS.findall(text))
    types = "|".join(sorted(re.escape(t) for t in event_types))
    field_decl = re.compile(
        rf"(?m)^[ \t]*(?:\[[^\]]*\]\s*)*(?:public|protected|private|internal)?[ \t]*(?:{types})(?:<[^>]*>)?\s+(\w+)\s*(?:=[^;]*)?;"
    )
    everything = "\n".join(scripts.values())
    for rel, text in scripts.items():
        for match in field_decl.finditer(text):
            name = match.group(1)
            if re.search(rf"\b{name}\s*\.\s*Invoke\s*\(", everything):
                continue
            # A property may expose the field; then it is raised through that property.
            prop = re.search(rf"\breturn\s+{name}\s*;", text)
            if prop:
                getter = re.findall(r"(\w+)\s*\{\s*get\s*\{\s*return\s+" + name, text)
                if any(
                    re.search(rf"\b{g}\s*\.\s*Invoke\s*\(", everything) for g in getter
                ):
                    continue
            line = text.count("\n", 0, match.start()) + 1
            out.append(
                Finding(
                    "event_never_raised",
                    2,
                    f"UnityEvent field {Path(rel).stem}.{name} ({rel}:{line}) is never invoked: "
                    f"no {name}.Invoke(...) anywhere in the scripts.",
                )
            )
    return out


_CLASS = re.compile(r"\bclass\s+(\w+)\s*(?::\s*([\w.]+))?")
_METHOD = re.compile(
    r"(?m)^[ \t]*(?:\[[^\]\n]*\]\s*)*(?:(?:public|protected|private|internal|static|virtual|override|"
    r"abstract|sealed|new|async)\s+)*[\w<>\[\],.]+\s+(\w+)\s*\([^()]*\)\s*(?:where[^{]*)?\{"
)
_CALL = re.compile(r"\b([A-Za-z_]\w*)\s*(?:<[^<>()]*>)?\s*\(")
_NOT_CALLS = frozenset(
    {
        "if",
        "for",
        "foreach",
        "while",
        "switch",
        "catch",
        "using",
        "return",
        "lock",
        "typeof",
        "nameof",
        "sizeof",
        "default",
        "new",
        "base",
        "this",
        "fixed",
        "when",
    }
)


def _block_end(text: str, open_brace: int) -> int:
    depth = 0
    for i in range(open_brace, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return i
    return len(text)


@dataclass
class _Method:
    cls: str
    base: str | None
    name: str
    file: str
    line: int
    calls: frozenset[str]
    overrides: bool = False


def _methods(scripts: dict[str, str]) -> list[_Method]:
    """Methods of each class with the names they call (comment-stripped C#, one class per
    file as Unity requires for MonoBehaviours)."""
    out = []
    for rel, text in scripts.items():
        match = _CLASS.search(text)
        if not match:
            continue
        cls, base = match.group(1), (match.group(2) or "").split(".")[-1] or None
        for method in _METHOD.finditer(text, match.end()):
            name = method.group(1)
            if name in _NOT_CALLS or name == cls:
                continue
            end = _block_end(text, method.end() - 1)
            body = text[method.end() : end]
            calls = frozenset(c for c in _CALL.findall(body) if c not in _NOT_CALLS)
            head = text[method.start() : method.start(1)]
            out.append(
                _Method(
                    cls,
                    base,
                    name,
                    rel,
                    text.count("\n", 0, method.start()) + 1,
                    calls,
                    overrides=bool(re.search(r"\boverride\b", head)),
                )
            )
    return out


def _override_peers(model: ProjectModel, *, overrides_only: bool = False) -> list[Finding]:
    """A method of a subclass that does not call what the same method of most sibling
    classes calls (Water.Kill without Die() while Saw, Spike and Mace's Kill call it).
    """
    scripts = {rel: strip_comments(text) for rel, text in model.scripts().items()}
    groups: dict[tuple[str, str], list[_Method]] = defaultdict(list)
    for method in _methods(scripts):
        if overrides_only and not method.overrides:
            continue
        if method.base and method.base not in (
            "MonoBehaviour",
            "ScriptableObject",
            "Object",
        ):
            groups[(method.base, method.name)].append(method)
    out = []
    for (base, name), methods in groups.items():
        if len(methods) < _MIN_PEERS + 1 or len({m.cls for m in methods}) != len(
            methods
        ):
            continue
        for method in methods:
            others = [m for m in methods if m is not method]
            common = Counter(c for m in others for c in m.calls)
            missing = sorted(
                c
                for c, n in common.items()
                if c not in method.calls
                and n >= _MIN_PEERS
                and n >= _MAJORITY * len(others)
            )
            if not missing:
                continue
            callers = [m for m in others if missing[0] in m.calls]
            places = ", ".join(
                f"{m.cls} ({Path(m.file).name}:{m.line})" for m in callers[:3]
            )
            out.append(
                Finding(
                    "code_peers",
                    2,
                    f"{method.cls}.{name} ({method.file}:{method.line}) does not call "
                    f"{', '.join(c + '()' for c in missing[:3])}, which {len(callers)} of the "
                    f"{len(others)} other {base} subclasses' {name} call: {places}.",
                    subject=f"{method.cls}|{name} {' '.join(missing[:3])}",
                )
            )
    return out


def _unsubscribe_peers(model: ProjectModel) -> list[Finding]:
    """A class that subscribes to an event (+=) and never unsubscribes (-=), while most of
    the event's other subscribers do: a destroyed object stays subscribed."""
    scripts = {rel: strip_comments(text) for rel, text in model.scripts().items()}
    subscribed: dict[str, dict[str, int]] = defaultdict(dict)
    unsubscribed: dict[str, set[str]] = defaultdict(set)
    for rel, text in scripts.items():
        for match in re.finditer(r"([\w.]*\b(\w+))\s*\+=\s*[\w.]+\s*;", text):
            subscribed[match.group(2)].setdefault(
                rel, text.count("\n", 0, match.start()) + 1
            )
        for match in re.finditer(r"[\w.]*\b(\w+)\s*-=\s*[\w.]+\s*;", text):
            unsubscribed[match.group(1)].add(rel)
    declared = set()
    for text in scripts.values():
        declared.update(_EVENT_DECL.findall(text))
    out = []
    for event, files in subscribed.items():
        if event not in declared or len(files) < _MIN_PEERS + 1:
            continue
        for rel, line in files.items():
            if rel in unsubscribed[event]:
                continue
            others = [r for r in files if r != rel]
            doing = [r for r in others if r in unsubscribed[event]]
            if len(doing) >= _MIN_PEERS and len(doing) >= _MAJORITY * len(others):
                out.append(
                    Finding(
                        "code_peers",
                        2,
                        f"{Path(rel).stem} subscribes to {event} ({rel}:{line}) but never "
                        f"unsubscribes ({event} -= ...); {len(doing)} of the {len(others)} other "
                        f"subscribers do: {', '.join(Path(r).name for r in doing[:4])}.",
                        subject=f"{Path(rel).stem}|{event}",
                    )
                )
    return out


_ANIMATOR_PARAM_USES = re.compile(
    r"\.\s*(SetBool|SetTrigger|ResetTrigger|SetFloat|SetInteger|GetBool|GetFloat|GetInteger)\s*\(\s*\"([^\"]+)\""
)
_ANIMATOR_STATE_USES = re.compile(
    r"\.\s*(Play|CrossFade|PlayInFixedTime|CrossFadeInFixedTime)\s*\(\s*\"([^\"]+)\""
)


def _animator_names(model: ProjectModel) -> list[Finding]:
    """An Animator parameter or state name used in C# that no Animator Controller defines."""
    assets = model.project / "Assets"
    params: dict[str, set[str]] = defaultdict(set)
    states: set[str] = set()
    for path in assets.rglob("*.controller"):
        rel = model._rel(path)
        text = model.text(rel) or ""
        block = re.search(
            r"(?ms)^  m_AnimatorParameters:\n(.*?)^  m_AnimatorLayers:", text
        )
        if block:
            for name in re.findall(r"(?m)^  - m_Name: (.+)$", block.group(1)):
                params[name.strip()].add(rel)
        for doc in ye.documents(text):
            if doc.class_id == 1102:
                states.add(_name(doc))
    if not params and not states:
        return []
    out = []
    for rel, text in model.scripts().items():
        code = strip_comments(text)
        for pattern, known, what in (
            (_ANIMATOR_PARAM_USES, set(params), "parameter"),
            (_ANIMATOR_STATE_USES, states, "state"),
        ):
            for match in pattern.finditer(code):
                name = match.group(2)
                if name in known:
                    continue
                line = code.count("\n", 0, match.start()) + 1
                close = difflib_close(name, sorted(known))
                hint = f" Closest names: {', '.join(close)}." if close else ""
                out.append(
                    Finding(
                        "name_table",
                        1,
                        f'{rel}:{line} {match.group(1)}("{name}"): no Animator Controller under '
                        f'Assets/ has a {what} named "{name}".{hint}',
                    )
                )
    return out


def difflib_close(name: str, names: list[str]) -> list[str]:
    import difflib

    return difflib.get_close_matches(name, names, n=3, cutoff=0.5)


def _dangling(model: ProjectModel) -> list[Finding]:
    items = model.dangling()
    if not items:
        return []
    out = []
    for rel, line, label, fid in items[:3]:
        out.append(
            Finding(
                "dangling_reference",
                2,
                f"{rel}:{line} {label} points to fileID {fid}, which is not in the file "
                f"(a removed component or object?).",
            )
        )
    return out


# --- Read annotations (unity.read_annotations) -----------------------------------------

_READ_ROW = re.compile(r"^(\s*\d+)\. (.*)$")
_LAYER_ROW = re.compile(r"^\s*m_Layer: (\d+)\s*$")


def annotate_read(model: ProjectModel, observation: str) -> tuple[str, int]:
    """The Read observation with GUIDs, layers and undefined C# names annotated, and the
    number of annotated lines."""
    rows = observation.split("\n")
    if not rows:
        return observation, 0
    head = rows[0].strip()
    suffix = Path(head).suffix
    if suffix not in (*_TEXT_ASSETS, ".cs", ".meta"):
        return observation, 0
    table = model.tag_table()
    layers = table[1] if table else {}
    flagged: dict[int, str] = {}
    if suffix == ".cs" and table is not None:
        tags = set(table[0]) | _BUILTIN_TAGS
        for kind, value, use, line, rel, const, cline in name_uses(model):
            defined = value in layers.values() if kind == "layer" else value in tags
            if defined:
                continue
            note = f'// {MARK} no {kind} named "{value}" in ProjectSettings/TagManager.asset'
            if kind == "layer":
                note += f" (layers: {_layer_list(layers)})"
            if head.endswith(rel):  # the use is in this file
                flagged[line] = note
            if const and head.endswith(const.split(":")[0]):  # the constant is
                flagged[cline] = note
    count = 0
    out = [rows[0]]
    for row in rows[1:]:
        match = _READ_ROW.match(row)
        if not match:
            out.append(row)
            continue
        number, body = int(match.group(1)), match.group(2)
        note = ""
        if suffix == ".cs":
            note = flagged.get(number, "")
        else:
            guid = _GUID_LINE.search(body)
            layer = _LAYER_ROW.match(body)
            if guid and not guid.group(1).startswith("0000000000000000"):
                path = model.guids.path(guid.group(1))
                note = (
                    f"# {MARK} {path.split('/')[-1]}"
                    if path
                    else f"# {MARK} no asset has this guid"
                )
            elif layer and int(layer.group(1)) in layers:
                note = f"# {MARK} layer '{layers[int(layer.group(1))]}'"
            elif layer:
                note = f"# {MARK} no layer has this number"
        if note:
            count += 1
            row = f"{row}  {note}"
        out.append(row)
    return "\n".join(out), count


_NOTE = re.compile(r"[ \t]+(?://|#) " + re.escape(MARK) + r"[^\n]*")


def strip_annotations(text: str) -> str:
    """`text` without the notes annotate_read adds, for an Edit or Write whose old_string,
    new_string or content was copied from an annotated Read."""
    return _NOTE.sub("", text)
