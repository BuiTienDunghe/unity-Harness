"""v61-peer (unity.peer_component_template): with a check that says a component is gone where
its peers have one, show one peer's serialized values of that component.

Case (rr-v5ho-a1-mace-col): the PolygonCollider2D of a Mace was removed and Mace.m_Collider2D
dangles. The check said that 9 of 9 Mace peers point to an object in their file; the model
re-added a PolygonCollider2D, whose default shape (traced from the sprite) differs from the
peers' hand-made 8 points, and the hazard test still failed. The template is the peers' own
data (the most common body among them), never the original game's or a solution's.

Two finding shapes are handled (consistency.py):
- a reference that dangles: "<rel>:<line> MonoBehaviour.<field> on '<obj>' points to fileID N"
  or a peer diff "<Class>.<field> is a fileID that is not in the file at line <line>";
  the peers are the other components of that class whose field points into their own file;
- a missing component: "'<path>' (<rel>:<line>) ... has no <Type> (line N); k of n ... have 1";
  the peers are the objects of the same name stem that have that type.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

from frognano.unity import yaml_edits as ye

MAX_LINES = 25
MAX_CHARS = 1200
_MIN_PEERS = 2

# Bookkeeping and physics-layer fields: the same on every component, and not the shape.
_SKIP_KEYS = {
    "m_ObjectHideFlags",
    "m_CorrespondingSourceObject",
    "m_PrefabInstance",
    "m_PrefabAsset",
    "m_GameObject",
    "m_Script",
    "m_Name",
    "m_EditorClassIdentifier",
    "m_IncludeLayers",
    "m_ExcludeLayers",
    "m_LayerOverridePriority",
    "m_ForceSendLayers",
    "m_ForceReceiveLayers",
    "m_ContactCaptureLayers",
    "m_CallbackLayers",
    "m_SpriteTilingProperty",
    # Tiled copies in the blocks have 1, the prefab in Prefabs/Enemies 0; the shape is the same.
    "m_AutoTiling",
    "serializedVersion",
}
_KEY = re.compile(r"^  (\w+):")
_DANGLING = re.compile(
    r"^(?P<rel>Assets/.+?\.(?:prefab|unity)):(?P<line>\d+) \w+\.(?P<field>\w+)"
    r"(?: on '[^']*')? points to fileID"
)
_DIFF_MISSING = re.compile(
    r"\((?P<rel>Assets/.+?\.(?:prefab|unity)):\d+\) differs from its peers: "
    r"(?P<cls>\w+)\.(?P<field>\w+) is a fileID that is not in the file at line (?P<line>\d+)"
)
_DIFF_COUNT = re.compile(
    r"\((?P<rel>Assets/.+?\.(?:prefab|unity)):(?P<objline>\d+)\) differs from its peers: "
    r"has no (?P<type>\w+) \(line \d+\)"
)


def compact_body(doc_text: str) -> list[str]:
    """The component's own lines (header and bookkeeping fields dropped)."""
    rows = doc_text.replace("\r\n", "\n").split("\n")[2:]
    out: list[str] = []
    skipping = False
    for row in rows:
        if not row.strip():
            continue
        key = _KEY.match(row)
        if key:
            skipping = key.group(1) in _SKIP_KEYS
        elif not row.startswith("   "):
            skipping = False
        if not skipping:
            out.append(row)
    return out


def _doc(model: Any, rel: str, file_id: str) -> Any | None:
    text = model.text(rel)
    if text is None:
        return None
    return next((d for d in ye.documents(text) if d.file_id == str(file_id)), None)


def _owner(model: Any, rel: str, line: int) -> tuple[Any, Any] | None:
    """(object, component) of the file whose component starts last at or before `line`."""
    parsed = model._parsed(rel)  # noqa: SLF001 - same package
    if parsed is None:
        return None
    best = None
    for obj in parsed.objects:
        for comp in obj.comps:
            if comp.line <= line and (best is None or comp.line > best[1].line):
                best = (obj, comp)
    return best


# Only components whose values are the object's own data (shape, physics); not an object,
# its Transform or a script, whose values belong to that peer.
_NOT_TEMPLATED = {"GameObject", "Transform", "RectTransform", "MonoBehaviour", "PrefabInstance"}


def _pick(cands: list[tuple[str, str, list[str], str]], prefer_name: str) -> str:
    """cands: (type, file, body, object name). Peers with the same object name as the broken
    one ("Mace 256", not the larger "Mace") if there are any, else all; among them the most
    common (type, body), shown from the first file in order."""
    cands = [c for c in cands if c[0] not in _NOT_TEMPLATED]
    same = [c for c in cands if c[3] == prefer_name]
    pool = same or cands
    if len(pool) < (1 if same else _MIN_PEERS):
        return ""
    (ctype, body), count = Counter((t, tuple(b)) for t, _f, b, _n in pool).most_common(1)[0]
    if not same and count < _MIN_PEERS:
        return ""
    files = sorted(f for t, f, b, _n in pool if t == ctype and tuple(b) == body)
    peers = f"objects named '{prefer_name}'" if same else "peers"
    return render(ctype, files[0], list(body), count, len(pool), peers)


def render(
    ctype: str, rel: str, body: list[str], agree: int, total: int, peers: str = "peers"
) -> str:
    head = f"  The peers' {ctype} ({agree} of {total} {peers} have these values)."
    if len(body) > MAX_LINES or sum(len(row) + 5 for row in body) > MAX_CHARS:
        # Half a shape is worse than none: name the file only.
        return (
            f"{head[:-1]}: too long to show. Re-adding it with default values loses its "
            f"shape; copy the values of the {ctype} in {rel}."
        )
    return "\n".join(
        [
            f"{head} Re-adding it with default values loses this shape; copy these values "
            f"from {rel}:",
            *("    " + row for row in body),
        ]
    )


def for_reference(model: Any, rel: str, line: int, field: str) -> str:
    """Template for a dangling `field` at `rel`:`line`: the component the peers' field
    points to."""
    owner = _owner(model, rel, line)
    if owner is None:
        return ""
    obj, comp = owner
    own = comp.fields.get(field)
    if own is None or own[2] != line:
        return ""  # the line is not this component's field (e.g. a GameObject's list)
    cands: list[tuple[str, str, list[str], str]] = []
    from frognano.harness.leaf_unity import consistency

    peers = consistency._peers(model)  # noqa: SLF001
    for pobj, pcomp in peers.by_class.get(comp.type, []):
        if pcomp is comp or (pobj.file == obj.file and pcomp.file_id == comp.file_id):
            continue
        value = pcomp.fields.get(field)
        if not value:
            continue
        ref = re.match(r"\{fileID: (-?\d+)\}$", value[1])
        if not ref or ref.group(1) == "0":
            continue
        doc = _doc(model, pobj.file, ref.group(1))
        if doc is None:
            continue
        cands.append((doc.type, pobj.file, compact_body(doc.text), pobj.name))
    return _pick(cands, obj.name)


def for_missing(model: Any, rel: str, obj_line: int, ctype: str) -> str:
    """Template for an object at `rel`:`obj_line` without a `ctype` its name peers have."""
    parsed = model._parsed(rel)  # noqa: SLF001
    if parsed is None:
        return ""
    obj = next((o for o in parsed.objects if o.line == obj_line), None)
    if obj is None:
        return ""
    from frognano.harness.leaf_unity import consistency

    peers = consistency._peers(model)  # noqa: SLF001
    cands = []
    for pobj in peers.by_stem.get(obj.stem, []):
        if pobj is obj or (pobj.file == obj.file and pobj.file_id == obj.file_id):
            continue
        pcomp = pobj.first(ctype)
        if pcomp is None:
            continue
        doc = _doc(model, pobj.file, pcomp.file_id)
        if doc is not None:
            cands.append((doc.type, pobj.file, compact_body(doc.text), pobj.name))
    return _pick(cands, obj.name)


def template_for(model: Any, text: str) -> str:
    """The template for one finding's text, or ""."""
    match = _DIFF_MISSING.search(text)
    if match:
        return for_reference(model, match["rel"], int(match["line"]), match["field"])
    match = _DANGLING.search(text)
    if match:
        return for_reference(model, match["rel"], int(match["line"]), match["field"])
    match = _DIFF_COUNT.search(text)
    if match:
        return for_missing(model, match["rel"], int(match["objline"]), match["type"])
    return ""


def attach(model: Any, findings: list[Any]) -> None:
    """Put a template on the first finding that has one (one per section)."""
    for finding in findings:
        try:
            template = template_for(model, finding.text)
        except Exception:  # noqa: BLE001 - a hint must never break the episode
            template = ""
        if template:
            finding.template = template
            return
