"""Heterogeneous SQLite Code-Asset Graph and Unified PPR Fault Localizer.

Implements Step 4 of PLAN.md in push-based mode (keeping the fixed 7-tool Unity
action space unchanged):

- Code nodes (C# scripts under Assets/, excluding Assets/Tests and Assets/Editor):
  classes, methods/properties, serialized/member fields, inheritance, calls,
  field accesses, and string literals (tags, layers, Animator parameters).
- Asset nodes (Unity YAML .prefab, .unity, .asset, .anim under Assets/):
  GameObjects, attached Components (with MonoBehaviour script GUID resolution),
  serialized fields, Scene PrefabInstance overrides (`m_Modifications`) with
  Effective Value Resolution (`scene override -> prefab default -> C# default`),
  AnimationEvents in `.anim` clips, and BFS reachability from the active scene
  (suppressing unused distractor prefabs).
- Unified ranking (`localize`):
  `scope="code"` (F3) runs Personalized PageRank restricted strictly to the C#
  code subgraph G_code.
  `scope="all"` (F4, Runtime-to-Asset Mapping) runs the exact same seed + PPR
  algorithm over the full heterogeneous graph G_full, propagating suspicion
  across `ATTACHES_SCRIPT`, `BINDS_FIELD`, `REFERENCES_ASSET`, and `OVERRIDES`
  edges together with task-independent Unity structural anomaly priors.
"""

from __future__ import annotations

import contextlib
import contextvars
import json
import math
import re
import sqlite3
from collections import Counter, defaultdict, deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from frognano.harness.leaf_unity import game_profile, peer_flags
from frognano.harness.leaf_unity.prefab_fields import GuidIndex, _fields
from frognano.unity import yaml_edits as ye

_CAMEL_BOUNDARY = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
_TOKEN_SPLIT = re.compile(r"[^A-Za-z0-9]+")
_ASSET_GUID_RE = re.compile(r"guid:\s*([0-9a-f]{32})")
_SCRIPT_GUID_RE = re.compile(r"m_Script:\s*\{fileID:\s*\d+,\s*guid:\s*([0-9a-f]{32}),")
_COMPONENT_REF_RE = re.compile(r"(?m)^  - (?:component|\d+):\s*\{fileID:\s*(-?\d+)\}")
_LOCAL_FILEID_RE = re.compile(r"\{fileID:\s*(-?\d+)\}")
_MOD_ITEM_RE = re.compile(
    r"    - target:\s*\{fileID:\s*(-?\d+),\s*guid:\s*([0-9a-f]{32}),[^}]*\}\s*\n"
    r"      propertyPath:\s*([^\n]+)\n"
    r"      value:\s*([^\n]*)\n"
    r"      objectReference:\s*(\{[^\n]*\})",
    re.MULTILINE,
)
_ANIM_EVENT_RE = re.compile(
    r"  - time:\s*([^\n]+)\n(?:    [^\n]+\n)*?    functionName:\s*([^\n]*)",
    re.MULTILINE,
)
_QUOTED_NAME_RE = re.compile(r"'([^'\n]{1,64})'|\"([^\"\n]{1,64})\"")
_MISSING_COMP_RE = re.compile(
    r"There is no '(?P<comp>\w+)' attached to the \"(?P<obj>[^\"]+)\" game object"
)
_UNASSIGNED_REF_RE = re.compile(
    r"The variable (?P<field>\w+) of (?P<cls>\w+) has not been assigned"
)
_STATE_KEY_RE = re.compile(
    r"^(?P<cls>[A-Z]\w*)\.(?P<field>\w+)(?:@(?P<obj>[\w ()-]+))?$"
)

_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "after",
        "all",
        "are",
        "as",
        "at",
        "be",
        "before",
        "between",
        "both",
        "by",
        "can",
        "cannot",
        "check",
        "did",
        "do",
        "does",
        "each",
        "expected",
        "fail",
        "failed",
        "false",
        "for",
        "frame",
        "frames",
        "from",
        "game",
        "got",
        "has",
        "have",
        "in",
        "into",
        "is",
        "it",
        "its",
        "less",
        "make",
        "makes",
        "more",
        "must",
        "no",
        "none",
        "not",
        "of",
        "on",
        "once",
        "one",
        "only",
        "or",
        "over",
        "press",
        "pressing",
        "seed",
        "seeds",
        "set",
        "should",
        "side",
        "sides",
        "so",
        "some",
        "still",
        "than",
        "that",
        "the",
        "their",
        "then",
        "there",
        "these",
        "this",
        "three",
        "to",
        "too",
        "touch",
        "touched",
        "touching",
        "true",
        "twice",
        "two",
        "up",
        "value",
        "was",
        "well",
        "when",
        "where",
        "while",
        "with",
        "within",
        "wrong",
    }
)

_CS_KEYWORDS = frozenset(
    {
        "abstract",
        "as",
        "base",
        "bool",
        "break",
        "byte",
        "case",
        "catch",
        "char",
        "checked",
        "class",
        "const",
        "continue",
        "decimal",
        "default",
        "delegate",
        "do",
        "double",
        "else",
        "enum",
        "event",
        "explicit",
        "extern",
        "false",
        "finally",
        "fixed",
        "float",
        "for",
        "foreach",
        "get",
        "goto",
        "if",
        "implicit",
        "in",
        "int",
        "interface",
        "internal",
        "is",
        "lock",
        "long",
        "namespace",
        "new",
        "null",
        "object",
        "operator",
        "out",
        "override",
        "params",
        "private",
        "protected",
        "public",
        "readonly",
        "ref",
        "return",
        "sbyte",
        "sealed",
        "set",
        "short",
        "sizeof",
        "stackalloc",
        "static",
        "string",
        "struct",
        "switch",
        "this",
        "throw",
        "true",
        "try",
        "typeof",
        "uint",
        "ulong",
        "unchecked",
        "unsafe",
        "ushort",
        "using",
        "var",
        "virtual",
        "void",
        "volatile",
        "while",
        "yield",
    }
)

_PLACEMENT_OVERRIDE_PREFIXES = (
    "m_LocalPosition.",
    "m_LocalRotation.",
    "m_LocalEulerAnglesHint.",
    "m_RootOrder",
    "m_AnchoredPosition.",
    "m_SizeDelta.",
    "m_AnchorMin.",
    "m_AnchorMax.",
    "m_Pivot.",
    "m_Name",
)

_SKIPPED_YAML_FIELDS = frozenset(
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

_BORING_BUILTIN_COMPONENTS = frozenset(
    {
        "Transform",
        "RectTransform",
        "CanvasRenderer",
        "ParticleSystem",
        "ParticleSystemRenderer",
        "AudioSource",
        "AudioListener",
        "SpriteRenderer",
        "MeshFilter",
        "MeshRenderer",
        "FixedJoint2D",
        "HingeJoint2D",
        "SpringJoint2D",
        "DistanceJoint2D",
        "SliderJoint2D",
        "WheelJoint2D",
        "RelativeJoint2D",
        "TargetJoint2D",
        "FrictionJoint2D",
    }
)

_COLLIDER_TYPES = frozenset(
    {
        "BoxCollider2D",
        "CircleCollider2D",
        "CapsuleCollider2D",
        "PolygonCollider2D",
        "EdgeCollider2D",
        "CompositeCollider2D",
        "BoxCollider",
        "SphereCollider",
        "CapsuleCollider",
        "MeshCollider",
    }
)

_REF_FIELD_TYPES = frozenset(
    {
        "GameObject",
        "Transform",
        "RectTransform",
        "Rigidbody2D",
        "Rigidbody",
        "Collider2D",
        "Collider",
        "BoxCollider2D",
        "CircleCollider2D",
        "CapsuleCollider2D",
        "Animator",
        "SpriteRenderer",
        "AudioSource",
        "ParticleSystem",
    }
)


def tokenize_identifier(text: str) -> list[str]:
    """Split camelCase / PascalCase / snake_case text into lowercase semantic stems."""
    if not text:
        return []
    cleaned = re.sub(r"^m_", "", text)
    spaced = _CAMEL_BOUNDARY.sub(" ", cleaned)
    tokens: list[str] = []
    silent = game_profile.active().stopwords
    for raw in _TOKEN_SPLIT.split(spaced):
        word = raw.lower().strip()
        if len(word) < 2 or word.isdigit() or word in _STOPWORDS or word in silent:
            continue
        tokens.append(_stem(word))
    return tokens


_STEM_SYNONYMS = {
    "kill": "die",
    "dead": "die",
    "death": "die",
    "dying": "die",
    "died": "die",
    "velocity": "speed",
    "faster": "speed",
    "fast": "speed",
    "accelerate": "speed",
}


# unity.localize_text_fixes: set while a graph built with text_fixes indexes or ranks.
_TEXT_FIXES: contextvars.ContextVar[bool] = contextvars.ContextVar("_TEXT_FIXES", default=False)


def _stem(word: str) -> str:
    own = game_profile.active().synonyms
    if word in _STEM_SYNONYMS or word in own:
        return own.get(word) or _STEM_SYNONYMS[word]
    if _TEXT_FIXES.get() and len(word) > 4 and word.endswith("eed"):
        # "speed", "need", "seed": the "-ed" rule below would leave "spe", "ne", "se".
        return word
    if len(word) > 5 and word.endswith("ies"):
        word = word[:-3] + "y"
    elif len(word) > 5 and word.endswith("ing"):
        word = word[:-3]
    elif len(word) > 4 and word.endswith("ed"):
        word = word[:-2]
    elif len(word) > 4 and word.endswith("es") and not word.endswith(("ses", "xes")):
        word = word[:-1]
    elif len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        word = word[:-1]
    return own.get(word) or _STEM_SYNONYMS.get(word, word)


@dataclass(frozen=True)
class CounterexampleInput:
    """Normalized runtime failure signal fed into F2/F3/F4."""

    test_name: str = ""
    keypoint: str = ""
    violated: str = ""
    expected: str = ""
    actual: str = ""
    tick: int | None = None
    state: dict[str, Any] | None = None
    rules: tuple[str, ...] = ()
    project_frame: str = ""  # "Class.Method in /app/Assets/...cs:line"
    raw_message: str = ""
    raw_stack: str = ""
    is_exception: bool = False


@dataclass(frozen=True)
class RankedLocation:
    """One localized fault candidate in code or serialized Unity assets."""

    node_id: str
    kind: str  # "code" | "asset"
    subkind: str
    file: str
    score: float
    symbol: str | None = None
    line: int | None = None
    file_id: str | None = None
    type: str | None = None
    object: str | None = None
    component: str | None = None
    field: str | None = None
    value: str | None = None
    prefab_default: str | None = None
    why: str = ""

    def render(self) -> str:
        if self.kind == "code":
            where = f"{self.file}:{self.line}" if self.line else self.file
            label = f"{where} {self.symbol or ''}".strip()
            return f"{label} ({self.why})" if self.why else label
        parts = [self.file]
        if self.object:
            parts.append(f"GameObject '{self.object}'")
        comp = self.component or self.type
        if comp and self.field:
            val = f" = {self.value}" if self.value not in (None, "") else ""
            if (
                self.prefab_default not in (None, "")
                and self.prefab_default != self.value
            ):
                val += f" [prefab default: {self.prefab_default}]"
            parts.append(f"{comp}.{self.field}{val}")
        elif comp:
            parts.append(comp)
        elif self.field:
            val = f" = {self.value}" if self.value not in (None, "") else ""
            parts.append(f"{self.field}{val}")
        body = " > ".join(parts)
        return f"{body} ({self.why})" if self.why else body

    def to_dict(self) -> dict[str, Any]:
        payload = {
            "kind": self.kind,
            "subkind": self.subkind,
            "file": self.file,
            "score": round(self.score, 4),
            "symbol": self.symbol,
            "line": self.line,
            "file_id": self.file_id,
            "type": self.type,
            "object": self.object,
            "component": self.component,
            "field": self.field,
            "value": self.value,
            "prefab_default": self.prefab_default,
            "why": self.why,
        }
        return {k: v for k, v in payload.items() if v not in (None, "")}


@dataclass
class _Node:
    id: str
    kind: str  # "code" | "asset"
    subkind: str
    file: str
    name: str
    symbol: str | None = None
    line: int | None = None
    file_id: str | None = None
    type: str | None = None
    object_name: str | None = None
    object_path: str | None = None
    component: str | None = None
    field: str | None = None
    value: str | None = None
    prefab_default: str | None = None
    reachable: bool = True
    anomaly: float = 0.0
    anomaly_why: str = ""
    tokens: tuple[str, ...] = ()


class CodeAssetGraph:
    """SQLite-backed heterogeneous graph over a Unity workspace's C# and YAML assets."""

    def __init__(
        self,
        project: Path,
        *,
        open_scene: str | None = None,
        sqlite_path: Path | str = ":memory:",
        shared_anomalies: bool = False,
        anomaly_peer_filter: bool = False,
        text_fixes: bool = False,
        referenced_duplicate_filter: bool | None = None,
    ) -> None:
        self.project = Path(project)
        # v61-peer (unity.referenced_duplicate_filter): a second collider of one type that a
        # script field points to is by design, not a duplicate; see _all_referenced. None:
        # as set for the episode (peer_flags.py).
        if referenced_duplicate_filter is None:
            referenced_duplicate_filter = peer_flags.enabled("referenced_duplicate_filter")
        self.referenced_duplicate_filter = bool(referenced_duplicate_filter)
        # unity.localize_text_fixes (2026-12-20, phase0/runs/nlp-localize-2026-12-20): methods
        # declared without an access modifier are indexed, "speed"-like words keep their "-eed",
        # a float Min == Max pair is not an empty range, and ties are broken by node id.
        self.text_fixes = bool(text_fixes)
        # v4 P1 (unity.consistency): an "anomaly" that most objects of the same name stem
        # share is the project's norm, not a fault; its score is dropped.
        self.shared_anomalies = bool(shared_anomalies)
        # v6 (unity.anomaly_peer_filter): see _identical_stack and _discount_shared_anomalies.
        self.anomaly_peer_filter = bool(anomaly_peer_filter)
        self._stem_counts: Counter[str] = Counter()
        self.open_scene = (
            open_scene.replace("\\", "/").lstrip("/") if open_scene else None
        )
        self.conn = sqlite3.connect(str(sqlite_path))
        self._init_schema()
        self.guids = GuidIndex(self.project)
        self.nodes: dict[str, _Node] = {}
        self.out_edges: dict[str, list[tuple[str, str, float]]] = defaultdict(list)
        self.in_edges: dict[str, list[tuple[str, str, float]]] = defaultdict(list)
        self.class_by_name: dict[str, str] = {}  # ClassName -> class node_id
        self.class_bases: dict[str, list[str]] = defaultdict(list)
        self.class_fields: dict[tuple[str, str], str] = {}  # (Class, field) -> node_id
        self.field_defaults: dict[tuple[str, str], str] = {}
        self.field_types: dict[tuple[str, str], str] = {}
        self.code_literals: dict[str, set[str]] = defaultdict(
            set
        )  # literal -> node_ids
        self.prefab_doc_lookup: dict[
            tuple[str, str], tuple[str, str, dict[str, str]]
        ] = {}
        # (prefab_path, doc_file_id) -> (object_name, component_label, fields_dict)
        self._components_by_file: dict[str, list[str]] = defaultdict(list)
        self._pending_asset_refs: list[tuple[str, str]] = []
        self.reachable_files: set[str] = set()
        self.idf: dict[str, float] = {}
        with self._text_mode():
            self._build()

    def close(self) -> None:
        self.conn.close()

    @contextlib.contextmanager
    def _text_mode(self):
        token = _TEXT_FIXES.set(self.text_fixes)
        try:
            yield
        finally:
            _TEXT_FIXES.reset(token)

    def _init_schema(self) -> None:
        self.conn.executescript("""
            CREATE TABLE IF NOT EXISTS nodes (
                id TEXT PRIMARY KEY,
                kind TEXT NOT NULL,
                subkind TEXT NOT NULL,
                file TEXT NOT NULL,
                name TEXT NOT NULL,
                symbol TEXT,
                line INTEGER,
                file_id TEXT,
                type TEXT,
                object_name TEXT,
                component TEXT,
                field TEXT,
                value TEXT,
                prefab_default TEXT,
                reachable INTEGER NOT NULL DEFAULT 1,
                anomaly REAL NOT NULL DEFAULT 0.0,
                anomaly_why TEXT
            );
            CREATE TABLE IF NOT EXISTS edges (
                src TEXT NOT NULL,
                dst TEXT NOT NULL,
                rel TEXT NOT NULL,
                weight REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_nodes_kind ON nodes(kind);
            CREATE INDEX IF NOT EXISTS idx_nodes_file ON nodes(file);
            CREATE INDEX IF NOT EXISTS idx_edges_src ON edges(src);
            CREATE INDEX IF NOT EXISTS idx_edges_dst ON edges(dst);
            """)

    def _add_node(self, node: _Node) -> None:
        self.nodes[node.id] = node

    def _add_edge(
        self, src: str, dst: str, rel: str, weight: float = 1.0, *, bidir: bool = True
    ) -> None:
        if src == dst or src not in self.nodes or dst not in self.nodes:
            return
        self.out_edges[src].append((dst, rel, weight))
        self.in_edges[dst].append((src, rel, weight))
        if bidir:
            back_w = weight * 0.75
            self.out_edges[dst].append((src, f"REV_{rel}", back_w))
            self.in_edges[src].append((dst, f"REV_{rel}", back_w))

    # --- graph construction --------------------------------------------------

    def _build(self) -> None:
        assets_dir = self.project / "Assets"
        if not assets_dir.is_dir():
            return
        # Force GuidIndex population once.
        self.guids.path("")

        cs_files: list[Path] = []
        prefab_files: list[Path] = []
        scene_files: list[Path] = []
        so_files: list[Path] = []
        anim_files: list[Path] = []

        for path in sorted(assets_dir.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(self.project).as_posix()
            if (
                rel.startswith("Assets/Tests/")
                or "/Tests/" in rel
                or rel.startswith("Assets/Editor/")
                or "/Editor/" in rel
            ):
                continue
            suffix = path.suffix.lower()
            if suffix == ".cs":
                cs_files.append(path)
            elif suffix == ".prefab":
                prefab_files.append(path)
            elif suffix == ".unity":
                scene_files.append(path)
            elif suffix == ".asset":
                so_files.append(path)
            elif suffix == ".anim":
                anim_files.append(path)

        parsed_cs = [self._index_csharp(path) for path in cs_files]
        self._wire_csharp_relations(parsed_cs)

        self.reachable_files = self._compute_reachable_assets(scene_files)

        # Index prefabs and ScriptableObjects before scenes so PrefabInstance
        # overrides in scenes can look up prefab_default values immediately.
        for path in prefab_files:
            self._index_yaml_asset(path, asset_kind="prefab")
        for path in so_files:
            self._index_yaml_asset(path, asset_kind="scriptable_object")
        for path in scene_files:
            self._index_yaml_asset(path, asset_kind="scene")
        for path in anim_files:
            self._index_anim_asset(path)

        for src_fid, target_asset in self._pending_asset_refs:
            for dst_id in self._components_by_file.get(target_asset, ())[:8]:
                self._add_edge(src_fid, dst_id, "REFERENCES_ASSET", 0.9)

        self._compute_cohort_anomalies()
        if self.shared_anomalies:
            self._discount_shared_anomalies()
        self._compute_idf()
        self._flush_sqlite()

    def _compute_reachable_assets(self, scene_files: list[Path]) -> set[str]:
        """BFS over GUID references starting from open_scene (or all scenes)."""
        seeds: list[str] = []
        if self.open_scene and (self.project / self.open_scene).is_file():
            seeds.append(self.open_scene)
        else:
            seeds.extend(p.relative_to(self.project).as_posix() for p in scene_files)
        if not seeds:
            return set()
        visited = set(seeds)
        queue = deque(seeds)
        while queue:
            rel = queue.popleft()
            full = self.project / rel
            if not full.is_file() or full.suffix.lower() == ".cs":
                continue
            try:
                text = full.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for guid in set(_ASSET_GUID_RE.findall(text)):
                target = self.guids.path(guid)
                if target and target not in visited:
                    visited.add(target)
                    if not target.endswith(".cs"):
                        queue.append(target)
        return visited

    # --- C# parsing & wiring -------------------------------------------------

    def _index_csharp(self, path: Path) -> dict[str, Any]:
        rel = path.relative_to(self.project).as_posix()
        raw = path.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
        if self.text_fixes:
            raw = _add_missing_modifiers(raw)
        clean = _strip_cs_comments(raw)
        lines = clean.split("\n")
        raw_lines = raw.split("\n")

        class_decl = re.compile(
            r"\b(?:public|internal|protected|private|abstract|sealed|partial|static|\s)*"
            r"\b(?:class|struct)\s+([A-Za-z_]\w*)(?:\s*:\s*([^{]+))?"
        )
        field_decl = re.compile(
            r"^\s*(?:\[[^\]]+\]\s*)*"
            r"(?:(?:public|protected|private|internal|static|readonly|const|new)\s+)+"
            r"([A-Za-z_][\w<>,.\[\]\s?]*?)\s+([A-Za-z_]\w*)"
            r"(?:\s*=\s*([^;]+))?;\s*$"
        )
        method_decl = re.compile(
            r"^\s*(?:\[[^\]]+\]\s*)*"
            r"(?:(?:public|protected|private|internal|static|virtual|override|abstract|async|new|sealed|extern)\s+)+"
            r"(?:[A-Za-z_][\w<>,.\[\]?]*\s+)+([A-Za-z_]\w*)\s*\(([^)]*)\)"
        )
        prop_decl = re.compile(
            r"^\s*(?:(?:public|protected|private|internal|static|virtual|override|new)\s+)+"
            r"([A-Za-z_][\w<>,.\[\]?]*)\s+([A-Za-z_]\w*)\s*\{?"
        )

        classes_info: list[dict[str, Any]] = []
        idx = 0
        total = len(lines)
        while idx < total:
            match = class_decl.search(lines[idx])
            if not match:
                idx += 1
                continue
            cls_name = match.group(1)
            bases_raw = match.group(2) or ""
            bases = [
                b.strip().split("<")[0].split(".")[-1]
                for b in bases_raw.split(",")
                if b.strip()
            ]
            cls_line = idx + 1
            open_line, close_line = _brace_span(lines, idx)
            if close_line <= open_line:
                idx += 1
                continue
            cls_id = f"code:class:{rel}:{cls_name}"
            self.class_by_name[cls_name] = cls_id
            self.class_bases[cls_name].extend(bases)
            self._add_node(
                _Node(
                    id=cls_id,
                    kind="code",
                    subkind="class",
                    file=rel,
                    name=cls_name,
                    symbol=cls_name,
                    line=cls_line,
                    tokens=tuple(tokenize_identifier(cls_name)),
                )
            )

            fields: list[dict[str, Any]] = []
            members: list[dict[str, Any]] = []
            # Scan direct members inside class braces (depth == 1 relative to class).
            depth = 0
            started = False
            j = open_line
            pending_serialize = False
            while j <= close_line and j < total:
                line = lines[j]
                if "[SerializeField" in raw_lines[j]:
                    pending_serialize = True
                if depth == 1:
                    m_meth = method_decl.match(line)
                    if m_meth and m_meth.group(1) not in _CS_KEYWORDS:
                        m_name = m_meth.group(1)
                        m_open, m_close = _brace_span(lines, j)
                        body_end = m_close if m_close >= m_open else j
                        body_text = "\n".join(raw_lines[j : body_end + 1])
                        clean_body = "\n".join(lines[j : body_end + 1])
                        members.append(
                            {
                                "name": m_name,
                                "kind": "method",
                                "line": j + 1,
                                "body": clean_body,
                                "raw_body": body_text,
                            }
                        )
                        pending_serialize = False
                        if m_close > j:
                            # Advance directly to m_close; brace depth returns to 1.
                            j = m_close + 1
                            continue
                    else:
                        f_match = field_decl.match(line)
                        if (
                            f_match
                            and "(" not in (line.split("=")[0])
                            and f_match.group(2) not in _CS_KEYWORDS
                        ):
                            f_type = f_match.group(1).strip().split(".")[-1]
                            f_name = f_match.group(2).strip()
                            f_default = (f_match.group(3) or "").strip()
                            is_pub = bool(re.search(r"\bpublic\b", line))
                            fields.append(
                                {
                                    "name": f_name,
                                    "type": f_type,
                                    "default": f_default,
                                    "line": j + 1,
                                    "serialized": pending_serialize or is_pub,
                                }
                            )
                            pending_serialize = False
                        elif "{" in line or (
                            j + 1 < total and lines[j + 1].strip().startswith("{")
                        ):
                            p_match = prop_decl.match(line)
                            if (
                                p_match
                                and "(" not in line
                                and p_match.group(2) not in _CS_KEYWORDS
                            ):
                                p_name = p_match.group(2)
                                p_open, p_close = _brace_span(lines, j)
                                if p_close >= p_open:
                                    members.append(
                                        {
                                            "name": p_name,
                                            "kind": "property",
                                            "line": j + 1,
                                            "body": "\n".join(lines[j : p_close + 1]),
                                            "raw_body": "\n".join(
                                                raw_lines[j : p_close + 1]
                                            ),
                                        }
                                    )
                                    pending_serialize = False
                                    j = p_close + 1
                                    continue

                for ch in line:
                    if ch == "{":
                        depth += 1
                        started = True
                    elif ch == "}":
                        depth -= 1
                if started and depth <= 0:
                    break
                j += 1

            classes_info.append(
                {
                    "file": rel,
                    "class": cls_name,
                    "class_id": cls_id,
                    "bases": bases,
                    "fields": fields,
                    "members": members,
                }
            )
            idx = close_line + 1

        return {"file": rel, "classes": classes_info}

    def _wire_csharp_relations(self, parsed_files: list[dict[str, Any]]) -> None:
        all_classes = [cls for item in parsed_files for cls in item["classes"]]

        # 1. Create field and method/property nodes.
        method_nodes: dict[tuple[str, str], tuple[str, str, str]] = {}
        prop_backing: dict[tuple[str, str], list[str]] = defaultdict(list)

        for cls in all_classes:
            cls_name = cls["class"]
            cls_id = cls["class_id"]
            rel = cls["file"]
            for base in cls["bases"]:
                base_id = self.class_by_name.get(base)
                if base_id:
                    self._add_edge(cls_id, base_id, "INHERITS", 0.7)

            for fld in cls["fields"]:
                f_name = fld["name"]
                f_id = f"code:field:{rel}:{cls_name}.{f_name}"
                self.class_fields[(cls_name, f_name)] = f_id
                if fld["default"]:
                    self.field_defaults[(cls_name, f_name)] = fld["default"]
                self.field_types[(cls_name, f_name)] = fld["type"]
                self._add_node(
                    _Node(
                        id=f_id,
                        kind="code",
                        subkind="code_field",
                        file=rel,
                        name=f_name,
                        symbol=f"{cls_name}.{f_name}",
                        line=fld["line"],
                        type=fld["type"],
                        field=f_name,
                        value=fld["default"] or None,
                        tokens=tuple(
                            tokenize_identifier(cls_name) + tokenize_identifier(f_name)
                        ),
                    )
                )
                self._add_edge(cls_id, f_id, "CONTAINS", 0.5)

            for mem in cls["members"]:
                m_name = mem["name"]
                if mem["kind"] == "property":
                    # Record property -> backing field mapping so method calls to
                    # `JumpStrength` or `MaxRunSpeed` link directly to `m_JumpStrength`!
                    for ident in set(re.findall(r"\b[A-Za-z_]\w*\b", mem["body"])):
                        if (cls_name, ident) in self.class_fields:
                            prop_backing[(cls_name, m_name)].append(ident)
                    continue
                m_id = f"code:method:{rel}:{cls_name}.{m_name}"
                body_tokens = tokenize_identifier(cls_name) + tokenize_identifier(
                    m_name
                )
                # Extract string literals inside method for tag/Animator matching
                for lit in re.findall(r'"([^"\n]{2,40})"', mem["raw_body"]):
                    self.code_literals[lit].add(m_id)
                    body_tokens.extend(tokenize_identifier(lit))
                method_nodes[(cls_name, m_name)] = (m_id, mem["body"], rel)
                self._add_node(
                    _Node(
                        id=m_id,
                        kind="code",
                        subkind="method",
                        file=rel,
                        name=m_name,
                        symbol=f"{cls_name}.{m_name}",
                        line=mem["line"],
                        tokens=tuple(body_tokens),
                    )
                )
                self._add_edge(cls_id, m_id, "CONTAINS", 0.65)

        # 2. Wire method -> accessed fields (including inherited & property-backed)
        #    and method -> called methods / referenced classes.
        methods_by_name: dict[str, list[str]] = defaultdict(list)
        for (c_name, m_name), (m_id, _, _) in method_nodes.items():
            methods_by_name[m_name].append(m_id)

        for (cls_name, m_name), (m_id, body, _) in method_nodes.items():
            idents = set(re.findall(r"\b[A-Za-z_]\w*\b", body))
            hierarchy = self._ancestors_of(cls_name)
            extra_toks: list[str] = list(self.nodes[m_id].tokens)
            for ident in idents:
                if ident in _CS_KEYWORDS or ident == m_name:
                    continue
                # Field access (direct or inherited)
                for anc in hierarchy:
                    f_id = self.class_fields.get((anc, ident))
                    if f_id:
                        self._add_edge(m_id, f_id, "ACCESSES_FIELD", 1.15)
                        extra_toks.extend(tokenize_identifier(ident))
                        break
                # Property access -> backing field
                for anc in hierarchy:
                    for backing in prop_backing.get((anc, ident), ()):
                        f_id = self.class_fields.get((anc, backing))
                        if f_id:
                            self._add_edge(m_id, f_id, "ACCESSES_FIELD", 1.1)
                            extra_toks.extend(tokenize_identifier(backing))
                    # Method call
                if ident in methods_by_name and len(methods_by_name[ident]) <= 6:
                    for dst_m in methods_by_name[ident]:
                        self._add_edge(m_id, dst_m, "CALLS", 0.75)
                    extra_toks.extend(tokenize_identifier(ident))
                # Unity collision / trigger / lifecycle semantic tokens on callbacks
                if ident in (
                    "OnCollisionEnter2D",
                    "OnCollisionStay2D",
                    "OnTriggerEnter2D",
                    "OnTriggerStay2D",
                ):
                    extra_toks.extend(["touch", "contact", "collide"])
                # Class reference
                dst_cls = self.class_by_name.get(ident)
                if dst_cls and ident != cls_name:
                    self._add_edge(m_id, dst_cls, "REFERENCES_TYPE", 0.45)
            if m_name in (
                "OnCollisionEnter2D",
                "OnCollisionStay2D",
                "OnTriggerEnter2D",
                "OnTriggerStay2D",
            ):
                extra_toks.extend(["collide", "contact"])
            self.nodes[m_id].tokens = tuple(extra_toks)

    def _ancestors_of(self, cls_name: str) -> list[str]:
        seen: list[str] = []
        queue = deque([cls_name])
        while queue:
            cur = queue.popleft()
            if cur in seen:
                continue
            seen.append(cur)
            for base in self.class_bases.get(cur, ()):
                if base not in seen:
                    queue.append(base)
        return seen

    def _resolve_code_field(
        self, cls_name: str, field_name: str
    ) -> tuple[str | None, str | None, str | None]:
        """Find (field_node_id, default_value, field_type) on cls_name or its base classes."""
        for anc in self._ancestors_of(cls_name):
            key = (anc, field_name)
            if key in self.class_fields:
                return (
                    self.class_fields[key],
                    self.field_defaults.get(key),
                    self.field_types.get(key),
                )
        return None, None, None

    # --- Unity YAML asset parsing & anomaly priors ---------------------------

    def _index_yaml_asset(self, path: Path, *, asset_kind: str) -> None:
        rel = path.relative_to(self.project).as_posix()
        try:
            text = path.read_text(encoding="utf-8", errors="replace").replace(
                "\r\n", "\n"
            )
        except OSError:
            return
        if not text.startswith("%YAML") and "--- !u!" not in text:
            return
        is_reachable = (not self.reachable_files) or (rel in self.reachable_files)
        docs = {doc.file_id: doc for doc in ye.documents(text)}
        lines = _doc_lines(text)

        # Map GameObject fileID -> name and component fileIDs
        go_names: dict[str, str] = {}
        go_components: dict[str, list[str]] = {}
        for doc in docs.values():
            if doc.type == "GameObject":
                m_name = re.search(r"(?m)^  m_Name: (.*)$", doc.text)
                go_names[doc.file_id] = m_name.group(1).strip() if m_name else ""
                go_components[doc.file_id] = _COMPONENT_REF_RE.findall(doc.text)
                self._stem_counts[_name_stem(go_names[doc.file_id])] += 1

        # Pre-scan collider trigger states and component counts per GameObject
        go_collider_triggers: dict[str, list[str]] = defaultdict(list)
        go_comp_types: dict[str, Counter[str]] = defaultdict(Counter)
        go_collider_fields: dict[tuple[str, str], list[dict[str, str]]] = defaultdict(list)
        go_collider_ids: dict[tuple[str, str], list[str]] = defaultdict(list)
        script_refs: set[str] = (
            _script_refs(docs.values()) if self.referenced_duplicate_filter else set()
        )
        for go_id, comp_ids in go_components.items():
            for cid in comp_ids:
                cdoc = docs.get(cid)
                if cdoc is None:
                    continue
                ctype = self._component_label(cdoc)
                go_comp_types[go_id][ctype] += 1
                if cdoc.type in _COLLIDER_TYPES:
                    cfields = dict(_fields(cdoc.text))
                    go_collider_triggers[go_id].append(cfields.get("m_IsTrigger", "0"))
                    go_collider_fields[(go_id, ctype)].append(cfields)
                    go_collider_ids[(go_id, ctype)].append(cid)

        # Index GameObjects (inactive state / duplicate components / tag / layer)
        for doc in docs.values():
            if doc.type != "GameObject":
                continue
            gfields = dict(_fields(doc.text))
            obj_name = go_names.get(doc.file_id, "")
            is_active = gfields.get("m_IsActive", "1").strip()
            tag = gfields.get("m_TagString", "").strip()
            layer = gfields.get("m_Layer", "0").strip()
            dup_types = [
                t
                for t, cnt in go_comp_types[doc.file_id].items()
                if cnt > 1
                and t in _COLLIDER_TYPES
                and not (
                    self.anomaly_peer_filter
                    and _identical_stack(go_collider_fields.get((doc.file_id, t), []))
                )
                and not (
                    self.referenced_duplicate_filter
                    and _all_referenced(go_collider_ids.get((doc.file_id, t), []), script_refs)
                )
            ]
            if self.text_fixes and dup_types:
                # Intentional dual colliders (e.g. Coin Rigidbody2D with both a trigger
                # and a solid BoxCollider2D referenced by its MonoBehaviour) are not faults.
                referenced_fids: set[str] = set()
                for cid in go_components.get(doc.file_id, ()):
                    cdoc = docs.get(cid)
                    if cdoc is not None and cdoc.type == "MonoBehaviour":
                        referenced_fids.update(
                            re.findall(r"\{fileID:\s*(-?\d+)\}", cdoc.text)
                        )
                filtered_dups: list[str] = []
                for t in dup_types:
                    type_cids = [
                        cid
                        for cid in go_components.get(doc.file_id, ())
                        if docs.get(cid) is not None
                        and self._component_label(docs[cid]) == t
                    ]
                    if sum(1 for cid in type_cids if cid in referenced_fids) < 2:
                        filtered_dups.append(t)
                dup_types = filtered_dups
            # Only create explicit GameObject nodes when interesting (inactive,
            # duplicate collider, non-Untagged tag, or root prefab object) to
            # keep graph compact.
            has_gameplay_comp = any(
                (
                    docs.get(cid)
                    and self._component_label(docs[cid])
                    not in _BORING_BUILTIN_COMPONENTS
                )
                for cid in go_components.get(doc.file_id, ())
            )
            if not has_gameplay_comp:
                continue
            if is_active == "0" or dup_types or (tag and tag != "Untagged"):
                anom = 0.0
                whys: list[str] = []
                if is_active == "0":
                    anom += 0.9
                    whys.append("GameObject is inactive (m_IsActive=0)")
                if dup_types:
                    anom += 1.1
                    whys.append(f"duplicate {dup_types[0]} attached")
                go_node_id = f"asset:go:{rel}:{doc.file_id}"
                field_name = "m_IsActive" if is_active == "0" else None
                val = is_active if is_active == "0" else (tag or layer)
                toks = tokenize_identifier(Path(rel).stem) + tokenize_identifier(
                    obj_name
                )
                if tag and tag != "Untagged":
                    toks.extend(tokenize_identifier(tag))
                self._add_node(
                    _Node(
                        id=go_node_id,
                        kind="asset",
                        subkind="game_object",
                        file=rel,
                        name=obj_name or Path(rel).stem,
                        line=lines.get(doc.file_id),
                        file_id=doc.file_id,
                        type="GameObject",
                        object_name=obj_name,
                        component="GameObject",
                        field=field_name,
                        value=val,
                        reachable=is_reachable,
                        anomaly=anom,
                        anomaly_why="; ".join(whys),
                        tokens=tuple(toks),
                    )
                )
                if tag in self.code_literals:
                    for m_id in self.code_literals[tag]:
                        self._add_edge(go_node_id, m_id, "MATCHES_LITERAL", 0.9)

        # Index Components & their serialized fields (and ScriptableObjects)
        for doc in docs.values():
            if (
                doc.type in ("GameObject", "PrefabInstance")
                or doc.type in _BORING_BUILTIN_COMPONENTS
            ):
                continue
            if doc.type.endswith("Settings") and asset_kind == "scene":
                # RenderSettings / LightmapSettings / NavMeshSettings in scene
                continue
            comp_label = self._component_label(doc)
            script_cls = (
                comp_label.split(":", 1)[1]
                if comp_label.startswith("MonoBehaviour:")
                else None
            )
            if doc.type == "MonoBehaviour" and not script_cls:
                continue
            # Skip Unity UI / EventSystem built-in MonoBehaviours unless in project scripts
            if (
                script_cls
                and script_cls not in self.class_by_name
                and doc.type == "MonoBehaviour"
            ):
                continue

            go_match = re.search(
                r"(?m)^  m_GameObject:\s*\{fileID:\s*(-?\d+)\}", doc.text
            )
            go_id = go_match.group(1) if go_match else "0"
            obj_name = go_names.get(go_id, "") if go_id != "0" else Path(rel).stem
            doc_fields = dict(_fields(doc.text))
            if asset_kind == "prefab":
                self.prefab_doc_lookup[(rel, doc.file_id)] = (
                    obj_name,
                    comp_label,
                    doc_fields,
                )

            comp_node_id = f"asset:comp:{rel}:{doc.file_id}"
            comp_anom = 0.0
            comp_why = ""
            if doc_fields.get("m_Enabled", "1").strip() == "0":
                comp_anom = 1.0
                comp_why = f"{comp_label} is disabled (m_Enabled=0)"
            comp_tokens = (
                tokenize_identifier(Path(rel).stem)
                + tokenize_identifier(obj_name)
                + tokenize_identifier(script_cls or comp_label)
            )
            self._add_node(
                _Node(
                    id=comp_node_id,
                    kind="asset",
                    subkind="component",
                    file=rel,
                    name=f"{obj_name}.{script_cls or comp_label}",
                    line=lines.get(doc.file_id),
                    file_id=doc.file_id,
                    type=comp_label,
                    object_name=obj_name,
                    component=comp_label,
                    field="m_Enabled" if comp_anom > 0 else None,
                    value="0" if comp_anom > 0 else None,
                    reachable=is_reachable,
                    anomaly=comp_anom,
                    anomaly_why=comp_why,
                    tokens=tuple(comp_tokens),
                )
            )
            self._components_by_file[rel].append(comp_node_id)
            if go_id != "0" and f"asset:go:{rel}:{go_id}" in self.nodes:
                self._add_edge(
                    f"asset:go:{rel}:{go_id}", comp_node_id, "HAS_COMPONENT", 0.8
                )
            if script_cls and script_cls in self.class_by_name:
                self._add_edge(
                    comp_node_id, self.class_by_name[script_cls], "ATTACHES_SCRIPT", 1.1
                )

            # Index gameplay-relevant serialized fields on this component
            for fname, fval in doc_fields.items():
                if fname in _SKIPPED_YAML_FIELDS:
                    continue
                if doc.type in _COLLIDER_TYPES and fname not in (
                    "m_Enabled",
                    "m_IsTrigger",
                    "m_UsedByEffector",
                    "m_Size",
                    "m_Radius",
                ):
                    continue
                if doc.type == "Rigidbody2D" and fname not in (
                    "m_BodyType",
                    "m_Simulated",
                    "m_GravityScale",
                    "m_Constraints",
                ):
                    continue
                if doc.type == "Animator" and fname not in (
                    "m_Enabled",
                    "m_Controller",
                    "m_UpdateMode",
                ):
                    continue

                code_fid, cs_default, cs_type = (
                    self._resolve_code_field(script_cls, fname)
                    if script_cls
                    else (None, None, None)
                )
                # Skip pure audio/particle/visual reference fields on MonoBehaviours
                if cs_type in (
                    "AudioSource",
                    "ParticleSystem",
                    "SpriteRenderer",
                    "AudioClip",
                    "Sprite",
                ):
                    continue

                anom, awhy = self._score_field_anomaly(
                    fname=fname,
                    fval=fval,
                    doc_fields=doc_fields,
                    cs_default=cs_default,
                    cs_type=cs_type,
                    collider_triggers=go_collider_triggers.get(go_id, ()),
                    comp_type=doc.type,
                )
                f_node_id = f"asset:field:{rel}:{doc.file_id}:{fname}"
                ftoks = comp_tokens + tokenize_identifier(fname)
                self._add_node(
                    _Node(
                        id=f_node_id,
                        kind="asset",
                        subkind="asset_field",
                        file=rel,
                        name=f"{obj_name}.{fname}",
                        line=lines.get(doc.file_id),
                        file_id=doc.file_id,
                        type=comp_label,
                        object_name=obj_name,
                        component=comp_label,
                        field=fname,
                        value=_short_val(fval),
                        reachable=is_reachable,
                        anomaly=anom,
                        anomaly_why=awhy,
                        tokens=tuple(ftoks),
                    )
                )
                self._add_edge(comp_node_id, f_node_id, "HAS_FIELD", 0.85)
                if code_fid:
                    self._add_edge(f_node_id, code_fid, "BINDS_FIELD", 1.35)

                # Asset GUID reference edges (e.g. TerrainGenerator.m_Settings -> Generation Settings.asset)
                for ref_guid in set(_ASSET_GUID_RE.findall(fval)):
                    target_asset = self.guids.path(ref_guid)
                    if target_asset and target_asset != rel:
                        self._pending_asset_refs.append((f_node_id, target_asset))

        # Index Scene PrefabInstance overrides (`m_Modifications`) with Effective Value Resolution!
        for doc in docs.values():
            if doc.type != "PrefabInstance":
                continue
            for m_mod in _MOD_ITEM_RE.finditer(doc.text):
                target_fid, prefab_guid, prop_path, val, obj_ref = m_mod.groups()
                prop = prop_path.strip()
                if prop.startswith(_PLACEMENT_OVERRIDE_PREFIXES):
                    continue
                prefab_rel = self.guids.path(prefab_guid) or ""
                obj_name, comp_label, pfields = self.prefab_doc_lookup.get(
                    (prefab_rel, target_fid),
                    (
                        Path(prefab_rel).stem if prefab_rel else "PrefabInstance",
                        "PrefabInstance",
                        {},
                    ),
                )
                prefab_def = pfields.get(prop)
                eff_val = val.strip() if val.strip() != "" else obj_ref.strip()
                script_cls = (
                    comp_label.split(":", 1)[1]
                    if comp_label.startswith("MonoBehaviour:")
                    else None
                )
                code_fid, _, _ = (
                    self._resolve_code_field(script_cls, prop)
                    if script_cls
                    else (None, None, None)
                )
                anom = 0.0
                whys: list[str] = []
                if prefab_def is not None and _short_val(prefab_def) != _short_val(
                    eff_val
                ):
                    anom += 1.25
                    whys.append(
                        f"scene override ({_short_val(eff_val)}) differs from prefab default ({_short_val(prefab_def)})"
                    )
                else:
                    anom += 0.45
                    whys.append("scene override on PrefabInstance")
                ov_id = f"asset:override:{rel}:{doc.file_id}:{target_fid}:{prop}"
                toks = (
                    tokenize_identifier(obj_name)
                    + tokenize_identifier(script_cls or comp_label)
                    + tokenize_identifier(prop)
                )
                self._add_node(
                    _Node(
                        id=ov_id,
                        kind="asset",
                        subkind="scene_override",
                        file=rel,
                        name=f"{obj_name}.{prop}",
                        line=lines.get(doc.file_id),
                        file_id=doc.file_id,
                        type="PrefabInstance",
                        object_name=obj_name,
                        component=comp_label,
                        field=prop,
                        value=_short_val(eff_val),
                        prefab_default=(
                            _short_val(prefab_def) if prefab_def is not None else None
                        ),
                        reachable=is_reachable,
                        anomaly=anom,
                        anomaly_why="; ".join(whys),
                        tokens=tuple(toks),
                    )
                )
                if code_fid:
                    self._add_edge(ov_id, code_fid, "BINDS_FIELD", 1.45)
                prefab_field_id = f"asset:field:{prefab_rel}:{target_fid}:{prop}"
                if prefab_field_id in self.nodes:
                    self._add_edge(ov_id, prefab_field_id, "OVERRIDES", 1.2)

    def _index_anim_asset(self, path: Path) -> None:
        rel = path.relative_to(self.project).as_posix()
        try:
            text = path.read_text(encoding="utf-8", errors="replace").replace(
                "\r\n", "\n"
            )
        except OSError:
            return
        if "m_Events:" not in text:
            return
        is_reachable = (not self.reachable_files) or (rel in self.reachable_files)
        for idx, match in enumerate(_ANIM_EVENT_RE.finditer(text)):
            fn_name = match.group(2).strip()
            node_id = f"asset:anim:{rel}:{idx}"
            matched_methods = [
                n.id
                for n in self.nodes.values()
                if n.kind == "code" and n.subkind == "method" and n.name == fn_name
            ]
            anom = 1.1 if (not fn_name or not matched_methods) else 0.0
            why = (
                f"AnimationEvent functionName {fn_name!r} matches no C# method"
                if anom > 0
                else f"AnimationEvent calls {fn_name}"
            )
            self._add_node(
                _Node(
                    id=node_id,
                    kind="asset",
                    subkind="anim_event",
                    file=rel,
                    name=f"{Path(rel).stem}.m_Events[{idx}]",
                    type="AnimationClip",
                    object_name=Path(rel).stem,
                    component="AnimationClip",
                    field="functionName",
                    value=fn_name or "(empty)",
                    reachable=is_reachable,
                    anomaly=anom,
                    anomaly_why=why,
                    tokens=tuple(
                        tokenize_identifier(Path(rel).stem)
                        + tokenize_identifier(fn_name)
                        + ["anim", "event"]
                    ),
                )
            )
            for m_id in matched_methods:
                self._add_edge(node_id, m_id, "CALLS", 1.0)

    def _component_label(self, doc: ye.Doc) -> str:
        script = _SCRIPT_GUID_RE.search(doc.text)
        if not script:
            return doc.type
        script_path = self.guids.path(script.group(1))
        if not script_path:
            return doc.type
        return f"MonoBehaviour:{Path(script_path).stem}"

    def _score_field_anomaly(
        self,
        *,
        fname: str,
        fval: str,
        doc_fields: dict[str, str],
        cs_default: str | None,
        cs_type: str | None,
        collider_triggers: list[str] | tuple[str, ...],
        comp_type: str,
    ) -> tuple[float, str]:
        score = 0.0
        reasons: list[str] = []
        val = fval.strip()
        if self.text_fixes and "max" in fname.lower() and cs_type != "int":
            # Random.Range(float, float) includes both ends: Min == Max is a fixed value.
            twin = fname.replace("Maximum", "Minimum").replace("Max", "Min")
            if twin != fname and twin in doc_fields:
                hi, lo = _to_float(val), _to_float(doc_fields[twin])
                if hi is not None and lo is not None and hi == lo:
                    doc_fields = {k: v for k, v in doc_fields.items() if k != twin}

        # 1. Null serialized reference on a gameplay reference field
        if val == "{fileID: 0}" and (
            cs_type in _REF_FIELD_TYPES
            or (cs_type and cs_type in self.class_by_name)
            or any(
                k in fname.lower()
                for k in (
                    "prefab",
                    "check",
                    "target",
                    "body",
                    "collider",
                    "spawn",
                    "path",
                    *game_profile.active().reference_words,
                )
            )
        ):
            score += 1.15
            reasons.append("unassigned reference ({fileID: 0})")

        # 2. Disabled component flag
        if fname == "m_Enabled" and val == "0":
            score += 1.05
            reasons.append("component disabled (m_Enabled=0)")

        # 3. Trigger / Collider mismatch on same GameObject (SPEX constraint rule)
        if (
            "trigger" in fname.lower()
            and comp_type == "MonoBehaviour"
            and collider_triggers
        ):
            has_trigger_col = any(t.strip() == "1" for t in collider_triggers)
            has_solid_col = any(t.strip() == "0" for t in collider_triggers)
            if val == "0" and has_trigger_col and not has_solid_col:
                score += 1.35
                reasons.append(f"{fname}=0 conflicts with Collider2D.m_IsTrigger=1")
            elif val == "1" and has_solid_col and not has_trigger_col:
                score += 1.35
                reasons.append(f"{fname}=1 conflicts with Collider2D.m_IsTrigger=0")

        # 4. Min/Max degenerate or inverted range on the same component
        low_name = fname.lower()
        if "max" in low_name:
            twin_candidates = [
                fname.replace("Maximum", "Minimum").replace("Max", "Min"),
            ]
            for twin in twin_candidates:
                if twin != fname and twin in doc_fields:
                    num_max = _to_float(val)
                    num_min = _to_float(doc_fields[twin])
                    if num_max is not None and num_min is not None:
                        if num_max <= num_min:
                            score += 1.35
                            reasons.append(
                                f"inverted/empty range ({twin}={num_min:g}, {fname}={num_max:g})"
                            )
                        elif cs_type == "int" and (num_max - num_min) <= 1:
                            score += 1.25
                            reasons.append(
                                f"narrow integer range [{num_min:g}, {num_max:g}) yields only one value"
                            )

        # 5. Non-positive value where C# default is strictly positive (and value != -1 sentinel)
        num_val = _to_float(val)
        num_def = _to_float(cs_default) if cs_default else None
        if (
            num_val is not None
            and num_def is not None
            and num_def > 0
            and num_val <= 0
            and num_val != -1.0
        ):
            score += 0.95
            reasons.append(f"non-positive value ({num_val:g}, C# default {num_def:g})")

        return score, "; ".join(reasons)

    def _compute_cohort_anomalies(self) -> None:
        """Detect live-prefab statistical outliers within the same (component, field) cohort."""
        cohorts: dict[tuple[str, str], list[tuple[str, float]]] = defaultdict(list)
        for node in self.nodes.values():
            if (
                node.kind == "asset"
                and node.subkind == "asset_field"
                and node.reachable
                and node.component
                and node.field
            ):
                num = _to_float(node.value)
                if num is not None:
                    cohorts[(node.component, node.field)].append((node.id, num))

        for (_, _), members in cohorts.items():
            if len(members) < 4:
                continue
            counts = Counter(val for _, val in members)
            majority_val, majority_count = counts.most_common(1)[0]
            if majority_count < len(members) - 1:
                continue
            for nid, val in members:
                if val != majority_val:
                    node = self.nodes[nid]
                    node.anomaly += 0.65
                    note = f"unique outlier ({val:g}) among {len(members)} live instances (peers: {majority_val:g})"
                    node.anomaly_why = (
                        f"{node.anomaly_why}; {note}" if node.anomaly_why else note
                    )

    def _discount_shared_anomalies(self) -> None:
        """v4 P1: drop the anomaly score of a value most peers share. Peers are the
        objects of the same name stem ("Chest Big", "Chest Big (2)", ...); a flagged
        (component, field, value) or GameObject reason found on at least 3 of them and on
        at least half is their norm (every big chest has m_RandomForceYMinimum equal to
        m_RandomForceYMaximum)."""
        groups: dict[tuple[str, str, str, str], list[_Node]] = defaultdict(list)
        for node in self.nodes.values():
            if node.kind != "asset" or node.anomaly <= 0 or not node.object_name:
                continue
            if node.subkind == "game_object":
                signature = node.anomaly_why
            elif node.subkind in ("asset_field", "component", "scene_override"):
                signature = node.value or ""
            else:
                continue
            key = (
                _name_stem(node.object_name),
                node.component or "",
                node.field or "",
                signature,
            )
            groups[key].append(node)
        for (stem, _component, _field, _signature), members in groups.items():
            peers = self._stem_counts.get(stem, 0)
            # v6: with the peer filter, 3 peers with the same reason are enough (not half).
            if len(members) >= 3 and peers and (
                len(members) >= 0.5 * peers or self.anomaly_peer_filter
            ):
                for node in members:
                    node.anomaly = 0.0
                    node.anomaly_why = ""

    def _expand_anchor_tokens(self) -> None:
        """IR anchor-text expansion: propagate referrer object tokens across asset refs.

        Bridges lexical gaps such as 'mace' -> PathPoint.speed where the target
        component/field does not mention the referrer's name directly.
        """
        incoming_tokens: dict[str, set[str]] = defaultdict(set)
        for src_id, edges in self.out_edges.items():
            src_node = self.nodes.get(src_id)
            if src_node is None or src_node.kind != "asset":
                continue
            anchor = tokenize_identifier(src_node.object_name)
            if not anchor:
                continue
            for dst_id, rel, _w in edges:
                if rel in ("references", "instantiates", "override_of"):
                    incoming_tokens[dst_id].update(anchor)
        # Propagate 1 hop further from referenced component/GO to its child asset_fields
        for dst_id, toks in list(incoming_tokens.items()):
            for child_id, rel, _w in self.out_edges.get(dst_id, ()):
                if rel == "contains":
                    incoming_tokens[child_id].update(toks)
        for nid, extra in incoming_tokens.items():
            node = self.nodes.get(nid)
            if node is not None and extra:
                existing = set(node.tokens)
                added = [t for t in sorted(extra) if t not in existing]
                if added:
                    node.tokens.extend(added)

    def _compute_idf(self) -> None:
        if self.text_fixes:
            self._expand_anchor_tokens()
        df: Counter[str] = Counter()
        total = max(len(self.nodes), 1)
        for node in self.nodes.values():
            for tok in set(node.tokens):
                df[tok] += 1
        self.idf = {
            tok: math.log(1.0 + total / (1.0 + count)) for tok, count in df.items()
        }

    def _flush_sqlite(self) -> None:
        with self.conn:
            self.conn.executemany(
                """
                INSERT OR REPLACE INTO nodes (
                    id, kind, subkind, file, name, symbol, line, file_id, type,
                    object_name, component, field, value, prefab_default,
                    reachable, anomaly, anomaly_why
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        n.id,
                        n.kind,
                        n.subkind,
                        n.file,
                        n.name,
                        n.symbol,
                        n.line,
                        n.file_id,
                        n.type,
                        n.object_name,
                        n.component,
                        n.field,
                        n.value,
                        n.prefab_default,
                        1 if n.reachable else 0,
                        n.anomaly,
                        n.anomaly_why,
                    )
                    for n in self.nodes.values()
                ],
            )
            edge_rows = [
                (src, dst, rel, weight)
                for src, targets in self.out_edges.items()
                for dst, rel, weight in targets
            ]
            self.conn.executemany(
                "INSERT INTO edges (src, dst, rel, weight) VALUES (?, ?, ?, ?)",
                edge_rows,
            )

    # --- unified localization (F3 code-only vs F4 code+asset) ----------------

    def localize(
        self,
        counterexamples: list[CounterexampleInput],
        *,
        scope: str = "all",
        k: int = 5,
    ) -> list[RankedLocation]:
        """Rank likely fault locations using Unified Seed + PPR + Structural Priors.

        `scope="code"` (F3): restricts nodes and edges strictly to `kind == "code"`.
        `scope="all"`  (F4): traverses the full heterogeneous code + asset graph.
        """
        if scope not in ("code", "all"):
            raise ValueError(f"scope must be 'code' or 'all', got {scope!r}")
        with self._text_mode():
            return self._localize(counterexamples, scope=scope, k=k)

    def _localize(
        self,
        counterexamples: list[CounterexampleInput],
        *,
        scope: str,
        k: int,
    ) -> list[RankedLocation]:
        if not counterexamples or not self.nodes:
            return []

        allowed_ids = {
            nid
            for nid, node in self.nodes.items()
            if scope == "all" or node.kind == "code"
        }
        if not allowed_ids:
            return []

        seeds, seed_reasons, seeds_query_tokens = self._extract_seeds(
            counterexamples, allowed_ids
        )
        if not seeds:
            return []

        ppr = self._run_ppr(seeds, allowed_ids, damping=0.80, iterations=12)

        # Combine PPR score with seed affinity, scene reachability, and structural anomalies
        scored: list[tuple[float, RankedLocation]] = []
        max_ppr = max(ppr.values()) if ppr else 1.0
        max_seed = max(seeds.values()) if seeds else 1.0

        for nid in allowed_ids:
            node = self.nodes[nid]
            # Rank actionable leaf nodes: methods (for code) and fields/overrides/components/GOs (for assets)
            if node.kind == "code" and node.subkind != "method":
                continue
            if (
                node.kind == "asset"
                and node.subkind == "component"
                and node.anomaly <= 0
            ):
                # Prefer specific asset_field / scene_override nodes unless the component itself is disabled/missing
                has_field_children = any(
                    rel == "HAS_FIELD" for _, rel, _ in self.out_edges.get(nid, ())
                )
                if has_field_children:
                    continue

            norm_ppr = ppr.get(nid, 0.0) / max(max_ppr, 1e-12)
            norm_seed = seeds.get(nid, 0.0) / max(max_seed, 1e-12)
            reach_mult = 1.0 if node.reachable else 0.25
            domain_mult = _domain_prior(node, seeds_query_tokens)

            # Anomaly boosts nodes that already received graph/seed relevance
            relevance = 0.65 * norm_ppr + 0.35 * norm_seed
            if relevance < 1e-4:
                continue
            anom_boost = (
                node.anomaly * (0.20 + 0.65 * min(norm_ppr * 2.5, 1.0))
                if node.kind == "asset"
                else 0.0
            )
            final_score = reach_mult * domain_mult * (relevance + anom_boost)

            why_parts: list[str] = []
            if nid in seed_reasons:
                why_parts.append(seed_reasons[nid])
            elif node.kind == "asset":
                linked = self._linked_code_symbol(nid)
                if linked:
                    why_parts.append(f"linked to {linked}")
            if node.anomaly_why:
                why_parts.append(node.anomaly_why)
            if not why_parts:
                why_parts.append("connected in dependency graph")

            scored.append(
                (
                    final_score,
                    RankedLocation(
                        node_id=nid,
                        kind=node.kind,
                        subkind=node.subkind,
                        file=node.file,
                        score=final_score,
                        symbol=node.symbol,
                        line=node.line,
                        file_id=node.file_id,
                        type=node.type,
                        object=node.object_name,
                        component=node.component,
                        field=node.field,
                        value=node.value,
                        prefab_default=node.prefab_default,
                        why="; ".join(why_parts),
                    ),
                )
            )

        if self.text_fixes:
            scored.sort(
                # Scores equal up to float noise count as tied (9 decimals).
                key=lambda item: (
                    -round(item[0], 9), item[1].file, item[1].line or 0, item[1].node_id
                )
            )
        else:
            scored.sort(key=lambda item: (-item[0], item[1].file, item[1].line or 0))
        return _select_top_k([loc for _, loc in scored], scope=scope, k=k)

    def _linked_code_symbol(self, asset_nid: str) -> str | None:
        for dst, rel, _ in self.out_edges.get(asset_nid, ()):
            if rel in ("BINDS_FIELD", "ATTACHES_SCRIPT", "CALLS") and dst in self.nodes:
                return self.nodes[dst].symbol
        return None

    def _extract_seeds(
        self,
        counterexamples: list[CounterexampleInput],
        allowed_ids: set[str],
    ) -> tuple[dict[str, float], dict[str, str], Counter[str]]:
        seeds: dict[str, float] = defaultdict(float)
        reasons: dict[str, str] = {}

        query_tokens: Counter[str] = Counter()
        explicit_objects: set[str] = set()
        explicit_blocks: set[str] = set()

        for ce in counterexamples:
            # 1. Explicit project stack frame (`Class.Method in /app/Assets/...cs:line`)
            for frame_text in (ce.project_frame, ce.raw_stack):
                if not frame_text:
                    continue
                for m in re.finditer(
                    r"(?:at\s+)?([A-Za-z0-9_.]+)\s+(?:\[0x[0-9a-f]+\]\s+)?in\s+([^\s:]+):(\d+)",
                    frame_text,
                ):
                    sym_raw, path_raw, line_raw = (
                        m.group(1),
                        m.group(2).replace("\\", "/"),
                        int(m.group(3)),
                    )
                    if "/Assets/Tests/" in path_raw or path_raw.startswith(
                        "Assets/Tests/"
                    ):
                        continue
                    idx = path_raw.find("Assets/")
                    if idx < 0:
                        continue
                    rel_file = path_raw[idx:]
                    short_sym = ".".join(sym_raw.split(".")[-2:])
                    for nid in allowed_ids:
                        node = self.nodes[nid]
                        if node.kind == "code" and node.file == rel_file:
                            if node.symbol == short_sym or (
                                node.line and abs(node.line - line_raw) <= 30
                            ):
                                seeds[nid] += 6.0
                                reasons.setdefault(nid, "in failing stack trace")

            # 2. Explicit rules (`Class.Method`) if provided (e.g. coin-arena)
            for rule in ce.rules:
                for nid in allowed_ids:
                    node = self.nodes[nid]
                    if node.kind == "code" and node.symbol == rule:
                        seeds[nid] += 5.0
                        reasons.setdefault(nid, f"rule {rule} evaluated")

            # 3. Unity MissingComponent / UnassignedReference exceptions
            combined_msg = (
                f"{ce.violated}\n{ce.expected}\n{ce.actual}\n{ce.raw_message}"
            )
            for m_mc in _MISSING_COMP_RE.finditer(combined_msg):
                comp_name, obj_name = m_mc.group("comp"), m_mc.group("obj")
                explicit_objects.add(obj_name.lower())
                for tok in tokenize_identifier(comp_name):
                    query_tokens[tok] += 4
            for m_ur in _UNASSIGNED_REF_RE.finditer(combined_msg):
                fld_name, cls_name = m_ur.group("field"), m_ur.group("cls")
                for nid in allowed_ids:
                    node = self.nodes[nid]
                    if (
                        node.kind == "asset"
                        and node.field == fld_name
                        and node.component == f"MonoBehaviour:{cls_name}"
                    ):
                        seeds[nid] += 8.0
                        reasons.setdefault(
                            nid, "unassigned reference named in exception"
                        )
                    elif (
                        node.kind == "code" and node.symbol == f"{cls_name}.{fld_name}"
                    ):
                        seeds[nid] += 5.0

            # 4. State keys (`Class.field@Obj` in coin-arena; observable keys in RedRunner)
            for skey, sval in (ce.state or {}).items():
                m_sk = _STATE_KEY_RE.match(str(skey))
                if m_sk:
                    cls_n, fld_n, obj_n = (
                        m_sk.group("cls"),
                        m_sk.group("field"),
                        m_sk.group("obj"),
                    )
                    if obj_n:
                        explicit_objects.add(obj_n.lower())
                    for nid in allowed_ids:
                        node = self.nodes[nid]
                        if node.kind == "code" and node.symbol == f"{cls_n}.{fld_n}":
                            seeds[nid] += 4.0
                        elif (
                            node.kind == "asset"
                            and node.field == fld_n
                            and node.component
                            and node.component.endswith(cls_n)
                        ):
                            seeds[nid] += 4.5
                            reasons.setdefault(
                                nid, f"serialized source of {skey}={sval}"
                            )

            # 5. Quoted object names & block names from symptom text
            symptom_text = (
                f"{ce.test_name} {ce.keypoint} {ce.violated} {ce.expected} {ce.actual}"
            )
            for g1, g2 in _QUOTED_NAME_RE.findall(symptom_text):
                quoted = (g1 or g2).strip()
                if quoted:
                    explicit_objects.add(quoted.lower())
            for blk in game_profile.active().container_hint.findall(symptom_text):
                explicit_blocks.add(blk.lower())

            # 6. Weighted semantic tokens from test_name, keypoint, violated, expected
            for tok in tokenize_identifier(ce.test_name):
                query_tokens[tok] += 3
            for tok in tokenize_identifier(ce.keypoint):
                query_tokens[tok] += 3
            for tok in tokenize_identifier(ce.violated):
                query_tokens[tok] += 2
            for tok in tokenize_identifier(ce.expected):
                query_tokens[tok] += 1

        # Score every allowed node by IDF-weighted token overlap + explicit object/block match
        for nid in allowed_ids:
            node = self.nodes[nid]
            overlap = 0.0
            matched_toks: list[str] = []
            node_tok_counts = Counter(node.tokens)
            for tok, q_weight in query_tokens.items():
                if tok in node_tok_counts:
                    idf_w = self.idf.get(tok, 1.0)
                    overlap += (
                        q_weight
                        * idf_w
                        * (1.0 + 0.25 * min(node_tok_counts[tok] - 1, 2))
                    )
                    matched_toks.append(tok)

            if node.kind == "asset":
                file_stem = Path(node.file).stem.lower()
                obj_low = (node.object_name or "").lower()
                field_toks = set(tokenize_identifier(node.field or ""))
                field_matches = bool(field_toks & set(query_tokens)) or node.anomaly > 0
                if file_stem in explicit_blocks:
                    if field_matches or node.subkind in ("component", "game_object"):
                        overlap = overlap * 2.4 + 4.0
                    else:
                        overlap += 0.6
                    reasons.setdefault(
                        nid, f"in failing block '{Path(node.file).stem}'"
                    )
                if obj_low and obj_low in explicit_objects:
                    if field_matches or node.subkind in ("component", "game_object"):
                        overlap = overlap * 2.2 + 4.5
                    else:
                        overlap += 0.8
                    reasons.setdefault(
                        nid, f"matches runtime object '{node.object_name}'"
                    )

            if overlap > 0:
                overlap *= _domain_prior(node, query_tokens)
                seeds[nid] += overlap
                if nid not in reasons and matched_toks:
                    top_toks = ", ".join(dict.fromkeys(matched_toks[:3]))
                    reasons[nid] = f"matches failure terms ({top_toks})"

        return dict(seeds), reasons, query_tokens

    def _run_ppr(
        self,
        seeds: dict[str, float],
        allowed_ids: set[str],
        *,
        damping: float = 0.80,
        iterations: int = 12,
    ) -> dict[str, float]:
        total_seed = sum(seeds.values())
        if total_seed <= 0:
            return {}
        teleport = {nid: val / total_seed for nid, val in seeds.items()}

        # Pre-filter outgoing edges within allowed_ids
        filtered_out: dict[str, list[tuple[str, float]]] = {}
        for nid in allowed_ids:
            edges = [
                (dst, w)
                for dst, _, w in self.out_edges.get(nid, ())
                if dst in allowed_ids
            ]
            w_sum = sum(w for _, w in edges)
            if w_sum > 0:
                filtered_out[nid] = [(dst, w / w_sum) for dst, w in edges]

        scores = dict(teleport)
        for _ in range(iterations):
            nxt: dict[str, float] = {
                nid: (1.0 - damping) * teleport.get(nid, 0.0) for nid in allowed_ids
            }
            dangling_mass = 0.0
            for nid, cur_val in scores.items():
                if cur_val <= 0:
                    continue
                outs = filtered_out.get(nid)
                if not outs:
                    dangling_mass += cur_val
                    continue
                step_mass = damping * cur_val
                for dst, norm_w in outs:
                    nxt[dst] = nxt.get(dst, 0.0) + step_mass * norm_w
            if dangling_mass > 0:
                redist = damping * dangling_mass
                for nid, t_val in teleport.items():
                    nxt[nid] = nxt.get(nid, 0.0) + redist * t_val
            scores = nxt
        return scores


# --- low-level helpers -------------------------------------------------------


def _domain_prior(node: _Node, query_tokens: Counter[str]) -> float:
    rel = node.file
    if rel.startswith(
        ("Assets/Standard Assets/", "Assets/Plugins/", "Assets/TextMesh Pro/")
    ):
        return 0.25
    audio_queried = bool(
        {"audio", "sound", "volume", "music", "mute"} & set(query_tokens)
    )
    if not audio_queried:
        label = f"{rel} {node.symbol or ''} {node.component or ''}".lower()
        if any(
            tag in label
            for tag in ("audiomanager", "audiocontrol", "volumecontrol", "playsound")
        ) or (node.kind == "code" and "sound" in (node.name or "").lower()):
            return 0.20
    return 1.0


def _select_top_k(
    items: list[RankedLocation], *, scope: str, k: int
) -> list[RankedLocation]:
    seen: set[tuple[Any, ...]] = set()
    per_comp: Counter[tuple[str, str | None, str | None]] = Counter()
    deduped: list[RankedLocation] = []
    for loc in items:
        key = (
            loc.kind,
            loc.file,
            loc.symbol,
            loc.file_id,
            loc.object,
            loc.component,
            loc.field,
        )
        if key in seen:
            continue
        seen.add(key)
        if loc.kind == "asset":
            comp_key = (loc.file, loc.object, loc.component)
            if per_comp[comp_key] >= 2:
                continue
            per_comp[comp_key] += 1
        deduped.append(loc)

    selected = deduped[:k]
    if (
        scope == "all"
        and k >= 3
        and selected
        and not any(x.kind == "code" for x in selected)
    ):
        top_code = next((x for x in deduped[k:] if x.kind == "code"), None)
        if top_code is not None:
            selected = [*selected[: k - 1], top_code]
    return selected


_CS_MODIFIERS = frozenset({
    "public", "private", "protected", "internal", "static", "virtual", "override",
    "abstract", "async", "new", "sealed", "extern", "unsafe", "partial", "readonly",
    "const", "volatile",
})
_CS_STATEMENT_WORDS = frozenset({
    "return", "if", "else", "while", "for", "foreach", "switch", "using", "yield",
    "throw", "var", "case", "do", "lock", "await", "goto", "break", "continue", "base",
    "this", "typeof", "sizeof", "default", "get", "set", "add", "remove", "catch", "try",
    "finally", "checked", "unchecked", "fixed", "namespace", "class", "struct", "enum",
    "interface", "delegate", "event", "operator", "implicit", "explicit", "out", "ref",
    "in", "is", "as", "where", "nameof",
})
_MODLESS_DECL_RE = re.compile(
    r"^(?P<ind>\s*)(?P<attr>(?:\[[^\]]+\]\s*)*)"
    r"(?P<rest>(?P<first>[A-Za-z_][\w<>,.\[\]?]*)\s+(?:[A-Za-z_][\w<>,.\[\]?]*\s+)*"
    r"[A-Za-z_]\w*\s*\([^)]*\)?\s*(?:\{.*)?)$"
)


def _add_missing_modifiers(source: str) -> str:
    """Give each `Type Name (...)` declaration line without an access modifier (Unity's
    `void Update ()`) a `private `, keeping every line in place, so the method regex sees it."""
    out = []
    for line in source.split("\n"):
        m = _MODLESS_DECL_RE.match(line.rstrip("\r"))
        if m:
            first = m.group("first")
            head = m.group("rest").split("(", 1)[0]
            if (
                first not in _CS_MODIFIERS
                and first not in _CS_STATEMENT_WORDS
                and "=" not in head
                and not line.rstrip().endswith(";")
                and not line.lstrip().startswith(("//", "/*", "*"))
            ):
                cut = len(m.group("ind")) + len(m.group("attr"))
                line = m.group("ind") + m.group("attr") + "private " + line[cut:]
        out.append(line)
    return "\n".join(out)


_FILE_ID_REF_RE = re.compile(r"\{fileID: (-?\d+)\}")


def _script_refs(docs: Any) -> set[str]:
    """v61-peer: the fileIDs that MonoBehaviour fields of one file point to (in-file
    object references, ``{fileID: N}`` with no guid)."""
    out: set[str] = set()
    for doc in docs:
        if doc.type != "MonoBehaviour":
            continue
        for line in doc.text.split("\n"):
            if "guid:" in line or line.lstrip().startswith(("m_GameObject:", "m_Script:")):
                continue
            out.update(m for m in _FILE_ID_REF_RE.findall(line) if m != "0")
    return out


def _all_referenced(component_ids: list[str], refs: set[str]) -> bool:
    """v61-peer: two or more components of one type on one object, each pointed to by a
    script field (e.g. Coin.m_Collider2D and m_SecondCollider2D): set up by design. An
    extra copy added by a fault is not referenced, so the object stays flagged."""
    return len(component_ids) >= 2 and all(cid in refs for cid in component_ids)


def _identical_stack(fields: list[dict[str, str]]) -> bool:
    """v6: three or more colliders of one type on one object with all fields equal: a
    tile whose collider was copied several times, not one added by a fault."""
    return len(fields) >= 3 and all(f == fields[0] for f in fields[1:])


def _name_stem(name: str) -> str:
    """ "Water (18)" -> "Water": Unity's suffix for duplicated objects removed."""
    return re.sub(r"\s*\(\d+\)$", "", name or "").strip()


def _strip_cs_comments(source: str) -> str:
    """Replace comments and string literal bodies with spaces, preserving line count."""
    out: list[str] = []
    i = 0
    n = len(source)
    while i < n:
        ch = source[i]
        if ch == "/" and i + 1 < n and source[i + 1] == "/":
            nl = source.find("\n", i)
            if nl == -1:
                break
            out.append("\n")
            i = nl + 1
        elif ch == "/" and i + 1 < n and source[i + 1] == "*":
            end = source.find("*/", i + 2)
            segment = source[i : n if end == -1 else end + 2]
            out.append("\n" * segment.count("\n"))
            i = n if end == -1 else end + 2
        elif ch == '"':
            out.append('"')
            i += 1
            while i < n and source[i] != '"':
                if source[i] == "\\" and i + 1 < n:
                    i += 2
                    continue
                if source[i] == "\n":
                    out.append("\n")
                i += 1
            out.append('"')
            i += 1
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _brace_span(lines: list[str], start_line: int) -> tuple[int, int]:
    depth = 0
    open_idx = -1
    for idx in range(start_line, len(lines)):
        for ch in lines[idx]:
            if ch == "{":
                if open_idx == -1:
                    open_idx = idx
                depth += 1
            elif ch == "}":
                depth -= 1
                if open_idx != -1 and depth == 0:
                    return open_idx, idx
        # Method declaration ending with `;` (abstract / interface) without `{`
        if open_idx == -1 and ";" in lines[idx]:
            return start_line, -1
    return open_idx, -1


def _doc_lines(text: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for line_no, line in enumerate(text.split("\n"), start=1):
        if line.startswith("--- !u!"):
            match = re.match(r"--- !u!\d+ &(-?\d+)", line)
            if match:
                out[match.group(1)] = line_no
    return out


def _to_float(value: str | None) -> float | None:
    if value is None:
        return None
    cleaned = value.strip().rstrip("fFdD")
    if not cleaned or "{" in cleaned or "[" in cleaned:
        return None
    try:
        val = float(cleaned)
    except ValueError:
        return None
    return val if math.isfinite(val) else None


def _short_val(value: str | None, limit: int = 80) -> str:
    if value is None:
        return ""
    text = " ".join(str(value).split())
    return text if len(text) <= limit else text[: limit - 3] + "..."
