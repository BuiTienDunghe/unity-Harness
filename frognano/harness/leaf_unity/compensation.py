"""v61-peer (unity.compensation_note): at the first all-green full run, a note when the agent
made the tests pass by changing one number a lot while an unusual value sits next to it.

Case (rr-ho-a2-gravity-pfb, 4 of 19 failed episodes): the fault set the runner's
Rigidbody2D.m_GravityScale from 1.5 to 4; the models raised RedCharacter.m_JumpStrength from
12 to 20 instead, which passes the visible jump test but not the game's design.

At the first run of a whole mode where every visible test passes, the YAML files under
Assets/ (prefabs, scenes, assets; not Tests) are compared with the snapshot taken before the
agent's first tool call. For each top-level number that changed by more than 30 %, the other
components of the same GameObject are read: a number field whose value lies well outside the
range of the same field on the project's other components of that type (at least 5 of them)
and that the agent did not change is named. Values the project's own data show, never the
original game's.
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from frognano.unity import yaml_edits as ye

logger = logging.getLogger(__name__)

SUFFIXES = (".prefab", ".unity", ".asset")
MAX_FILE_BYTES = 8_000_000
MAX_TOTAL_BYTES = 64_000_000
RATIO = 0.30  # a change of more than 30 % of the old value
MIN_OTHERS = 5
MARGIN = 0.5  # beyond the others' range by half of max(range, |bound|)
MAX_LISTED = 2

# Enums, flags, ids and counts: their numbers are not magnitudes.
_NOT_MAGNITUDES = {
    "serializedVersion",
    "m_ObjectHideFlags",
    "m_Enabled",
    "m_IsActive",
    "m_Layer",
    "m_StaticEditorFlags",
    "m_NavMeshLayer",
    "m_BodyType",
    "m_Constraints",
    "m_Interpolate",
    "m_SleepingMode",
    "m_CollisionDetection",
    "m_Simulated",
    "m_UseAutoMass",
    "m_UseFullKinematicContacts",
    "m_IsTrigger",
    "m_UsedByEffector",
    "m_UsedByComposite",
    "m_AutoTiling",
    "m_UseDelaunayMesh",
    "m_SortingLayer",
    "m_SortingLayerID",
    "m_SortingOrder",
    "m_DrawMode",
    "m_MaskInteraction",
    "m_SpriteSortPoint",
    "m_RootOrder",
    "m_CastShadows",
    "m_ReceiveShadows",
    "m_RenderingLayerMask",
    "m_RendererPriority",
    "m_LightProbeUsage",
    "m_ReflectionProbeUsage",
    "m_MotionVectors",
    "m_DynamicOccludee",
    "m_StaticShadowCaster",
    "m_RayTracingMode",
    "m_RayTraceProcedural",
    "m_FlipX",
    "m_FlipY",
    "m_WasSpriteAssigned",
    "m_CullingMode",
    "m_UpdateMode",
    "m_ApplyRootMotion",
    "m_LinearVelocitySolverIterations",
}
_NUMBER_FIELD = re.compile(r"^  (\w+): (-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)\s*$", re.M)
_OWNER = re.compile(r"(?m)^  m_GameObject: \{fileID: (-?\d+)\}")
_SCRIPT = re.compile(r"m_Script: \{fileID: -?\d+, guid: ([0-9a-f]{32})")
_NAME = re.compile(r"(?m)^  m_Name: (.*)$")
_PASSED = re.compile(r"^(EditMode|PlayMode) tests: (\d+)/(\d+) passed, 0 failed\.", re.M)


@dataclass(frozen=True)
class Change:
    rel: str
    owner: str  # GameObject fileID
    label: str  # "RedCharacter" or "Rigidbody2D"
    field: str
    old: float
    new: float


def _kind(doc: Any) -> str:
    """The component type: the built-in type, or the script guid of a MonoBehaviour."""
    if doc.type == "MonoBehaviour":
        script = _SCRIPT.search(doc.text)
        return f"MonoBehaviour:{script.group(1)}" if script else "MonoBehaviour"
    return doc.type


def _numbers(text: str) -> dict[str, float]:
    out = {}
    for key, value in _NUMBER_FIELD.findall(text):
        if key in _NOT_MAGNITUDES:
            continue
        try:
            out[key] = float(value)
        except ValueError:
            continue
    return out


def _fmt(value: float) -> str:
    return f"{value:g}"


def big_changes(original: str, current: str, rel: str, labels: Any = None) -> list[Change]:
    """Top-level numbers of a component that changed by more than RATIO of the old value."""
    before = {d.file_id: d for d in ye.documents(original.replace("\r\n", "\n"))}
    out = []
    for doc in ye.documents(current.replace("\r\n", "\n")):
        old_doc = before.get(doc.file_id)
        if old_doc is None or old_doc.type != doc.type:
            continue
        owner = _OWNER.search(doc.text)
        if not owner:
            continue
        old_nums, new_nums = _numbers(old_doc.text), _numbers(doc.text)
        for key, new in new_nums.items():
            old = old_nums.get(key)
            if old is None or old == new or {old, new} <= {0.0, 1.0}:
                continue
            if abs(new - old) > RATIO * max(abs(old), 1e-9):
                label = labels(doc) if labels else _kind(doc)
                out.append(Change(rel, owner.group(1), label, key, old, new))
    return out


def outlier(value: float, others: list[float]) -> tuple[float, float] | None:
    """(low, high) of the others when `value` lies well outside them, else None."""
    if len(others) < MIN_OTHERS:
        return None
    low, high = min(others), max(others)
    if set(others) | {value} <= {0.0, 1.0}:
        return None
    if value > high + MARGIN * max(high - low, abs(high)):
        return low, high
    if value < low - MARGIN * max(high - low, abs(low)):
        return low, high
    return None


class CompensationNote:
    def __init__(self, project: Path, guid_name: Any = None) -> None:
        self.project = Path(project)
        self.root = self.project / "Assets"
        self.guid_name = guid_name  # guid -> script class name, for the note's labels
        self.originals: dict[str, str] | None = None
        self.done = False
        self.stats: dict[str, Any] = {"checked": False, "big_changes": 0, "noted": []}

    # --- files ---------------------------------------------------------------------

    def _files(self) -> dict[str, Path]:
        out: dict[str, Path] = {}
        if not self.root.is_dir():
            return out
        tests = os.path.normcase(str(self.root / "Tests"))
        for base, dirs, names in os.walk(self.root):
            if os.path.normcase(base) == tests:
                dirs.clear()
                continue
            for name in names:
                if name.lower().endswith(SUFFIXES):
                    full = Path(base) / name
                    out[full.relative_to(self.project).as_posix()] = full
        return out

    @staticmethod
    def _read(path: Path) -> str | None:
        try:
            if path.stat().st_size > MAX_FILE_BYTES:
                return None
            return path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None

    def snapshot(self) -> None:
        """The YAML files before the agent's first tool call (once)."""
        if self.originals is not None:
            return
        taken: dict[str, str] = {}
        total = 0
        for rel, path in self._files().items():
            text = self._read(path)
            if text is None:
                continue
            total += len(text)
            if total > MAX_TOTAL_BYTES:
                taken = {}
                break
            taken[rel] = text
        self.originals = taken

    # --- the note --------------------------------------------------------------------

    def after_run(self, arguments: Any, observation: str) -> str:
        """The note for the first all-green run of a whole mode, or ""."""
        if self.done or not self.originals:
            return ""
        if isinstance(arguments, dict) and arguments.get("test_names"):
            return ""
        match = _PASSED.search(observation or "")
        if not match or match.group(2) != match.group(3) or match.group(3) == "0":
            return ""
        self.stats["checked"] = True
        current = {rel: self._read(path) for rel, path in self._files().items()}
        text = self.note(self.originals, {k: v for k, v in current.items() if v is not None})
        # Done at the first green run with a big change (an early green run of a mode with
        # nothing changed yet must not switch the note off).
        if self.stats["big_changes"]:
            self.done = True
        return text

    def _label(self, kind: str) -> str:
        if kind.startswith("MonoBehaviour:"):
            guid = kind.split(":", 1)[1]
            if self.guid_name is None:
                from frognano.harness.leaf_unity.prefab_fields import GuidIndex

                guids = GuidIndex(self.project)

                def name_of(g: str) -> str | None:
                    path = guids.path(g)
                    return Path(path).stem if path else None

                self.guid_name = name_of
            try:
                name = self.guid_name(guid)
            except Exception:  # noqa: BLE001 - only a label
                name = None
            return name or "MonoBehaviour"
        return kind

    def note(self, originals: dict[str, str], current: dict[str, str]) -> str:
        changes: list[Change] = []
        for rel, text in current.items():
            old = originals.get(rel)
            if old is not None and old != text:
                changes.extend(big_changes(old, text, rel))
        self.stats["big_changes"] = len(changes)
        if not changes:
            return ""
        # The project's values per (component kind, field), from the files as they are now.
        values: dict[tuple[str, str], list[tuple[str, str, float]]] = {}
        docs_by_file: dict[str, list[Any]] = {}
        for rel, text in current.items():
            docs = ye.documents(text.replace("\r\n", "\n"))
            docs_by_file[rel] = docs
            for doc in docs:
                if doc.class_id == 1:
                    continue
                kind = _kind(doc)
                for key, value in _numbers(doc.text).items():
                    values.setdefault((kind, key), []).append((rel, doc.file_id, value))
        changed_keys = {(c.rel, c.field) for c in changes}
        lines: list[str] = []
        for change in changes:
            docs = docs_by_file.get(change.rel, [])
            old_docs = {d.file_id: d for d in ye.documents(originals[change.rel].replace("\r\n", "\n"))}
            for doc in docs:
                owner = _OWNER.search(doc.text)
                if not owner or owner.group(1) != change.owner:
                    continue
                kind = _kind(doc)
                old_doc = old_docs.get(doc.file_id)
                old_nums = _numbers(old_doc.text) if old_doc is not None else {}
                for key, value in _numbers(doc.text).items():
                    if (change.rel, key) in changed_keys or old_nums.get(key) != value:
                        continue  # the agent changed it
                    others = [
                        v
                        for rel, fid, v in values.get((kind, key), [])
                        if not (rel == change.rel and fid == doc.file_id)
                    ]
                    bounds = outlier(value, others)
                    if bounds is None:
                        continue
                    label = self._label(kind)
                    lines.append(
                        f"[harness] You changed {self._label(change.label)}.{change.field} a "
                        f"lot ({_fmt(change.old)} -> {_fmt(change.new)}) to make the tests "
                        f"pass. {label}.{key} = {_fmt(value)} on the same object "
                        f"({change.rel}) is unusual in this project (the other "
                        f"{len(others)} {label} components have {_fmt(bounds[0])} to "
                        f"{_fmt(bounds[1])}). If that value is the real defect, fix it and "
                        f"undo your change to {change.field}."
                    )
                    self.stats["noted"].append(f"{change.rel}:{label}.{key}")
                    if len(lines) >= MAX_LISTED:
                        return "\n".join(lines)
        return "\n".join(lines)
