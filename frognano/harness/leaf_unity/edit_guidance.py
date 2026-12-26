"""Edit guidance for Unity YAML and test runs (v5; unity.yaml_edit_guard, unity.finding_fixes,
unity.new_failure_note, unity.pass_note).

The v4 runs of 2026-12-14 (Qwen3.5-4B and FrogNano-4B, 30 test tasks) left three shared
failure modes that the checks of consistency.py point at but do not resolve:

- An Edit of a prefab or scene whose old_string is a common line ("  m_IsTrigger: 0") matches
  14-99 places; the stock error then offers replace_all, and the agent takes it, turning every
  collider of a block into a trigger (a4-water-trigger, m-start-water-coin, a4-chest-trigger).
  `guard` answers such an Edit with what each matching place is (owner object, component,
  whether it differs from its peers) and a ready Edit for the place(s) that differ.
- A finding names the faulty field but not the value to write: `suggested_value` gives the
  peers' value verbatim, or for an empty local reference the only object of the field's C#
  type in the same file, and `fix_call` a ready Edit with a unique old_string.
- An edit the bug report does not need breaks something else (a5-chest-event: a direct call
  added next to the AnimationEvent drops the coins twice). `ChangeLog` notes a failure that
  first appears after the agent's changes, with those changes listed.

Everything compares the project with itself (peers, the file's own objects), never with the
clean project or the task's tests. A guidance step that fails is skipped: a hint must never
break the episode.
"""

from __future__ import annotations

import difflib
import json
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from frognano.harness.leaf_unity import consistency as cs

MARK = cs.MARK
_MAX_WINDOW = 14
_MAX_LISTED = 4
# replace_all on Unity YAML is refused (once) when it would change at least this many places
# that agree with their peers, and they are not outnumbered by the places that differ.
_MIN_CONFORMING = 2
_YAML = (".prefab", ".unity")
# Share of the peers that must hold a value before it is offered as the fix.
_FIX_AGREEMENT = 0.95
# A C# field type and the built-in component types that can fill it.
_BUILTIN_FAMILIES = {
    "Collider2D": (
        "BoxCollider2D",
        "CircleCollider2D",
        "PolygonCollider2D",
        "CapsuleCollider2D",
        "EdgeCollider2D",
    ),
    "Collider": ("BoxCollider", "SphereCollider", "CapsuleCollider", "MeshCollider"),
    "Renderer": ("SpriteRenderer", "MeshRenderer", "LineRenderer", "TrailRenderer"),
}


# --- places of a YAML file --------------------------------------------------------------


@dataclass
class Place:
    line: int  # 1-based line of the field the match covers
    owner: cs.Obj | None
    comp: cs.Comp | None
    field: str | None
    status: str  # "differs" | "matches" | "unknown"
    mine: str | None = None
    usual: str | None = None
    usual_raw: str | None = None
    agree: int = 0
    total: int = 0
    peers: str = ""

    def label(self) -> str:
        if self.owner is None:
            return f"line {self.line}"
        what = (
            f"{self.comp.type}.{self.field}"
            if self.comp is not None
            else str(self.field)
        )
        return f"line {self.line}: {what} of '{self.owner.path}'"


def _line_map(objects: list[cs.Obj]) -> dict[int, tuple[cs.Obj, cs.Comp | None, str]]:
    out: dict[int, tuple[cs.Obj, cs.Comp | None, str]] = {}
    for obj in objects:
        for attr, (_value, line) in obj.attrs.items():
            out[line] = (obj, None, attr)
        for comp in obj.comps:
            for name, (_norm, _raw, line) in comp.fields.items():
                out.setdefault(line, (obj, comp, name))
    return out


def peer_value(
    peers: cs.Peers, obj: cs.Obj, comp: cs.Comp | None, field: str
) -> tuple[str | None, str | None, str | None, int, int, str]:
    """(this object's value, the peers' usual value, its raw text, agree, total, peer label),
    by the same rules as consistency.Peers.diffs."""
    named = [
        o
        for o in peers.by_stem.get(obj.stem, [])
        if o is not obj and peers.alike(o, obj)
    ]
    label = f"objects named '{obj.stem}...'"
    if comp is None:
        mine = obj.attrs.get(field)
        if mine is None or len(named) < cs._MIN_PEERS:
            return (mine[0] if mine else None), None, None, 0, 0, label
        usual, agree, total = cs._majority(
            o.attrs.get(field, (None, 0))[0] for o in named
        )
        return mine[0], usual, usual, agree, total, label
    if field.split(".")[0] in cs._SKIP_FIELDS or comp.type in cs._NO_FIELD_COMPARE:
        return None, None, None, 0, 0, label
    mine = comp.fields.get(field)
    if comp.type in peers.scripts:
        others = [c for o, c in peers.by_class.get(comp.type, []) if o is not obj]
        label = f"{comp.type} components"
    else:
        others = [c for o in named for c in [o.first(comp.type)] if c is not None]
    if mine is None or len(others) < cs._MIN_PEERS:
        return (mine[0] if mine else None), None, None, 0, 0, label
    usual, agree, total = cs._majority(
        c.fields[field][0] if field in c.fields else None for c in others
    )
    raw = next(
        (
            c.fields[field][1]
            for c in others
            if field in c.fields and c.fields[field][0] == usual
        ),
        None,
    )
    return mine[0], usual, raw, agree, total, label


def places(
    model: cs.ProjectModel, rel: str, text: str, old: str, peers: cs.Peers
) -> list[Place]:
    """Each place `old` occurs in `text` (a prefab or scene of the project), with its owner and
    how its value compares with the owner's peers."""
    parsed = model._parsed(rel)
    objects = [o for o in (parsed.objects if parsed else []) if o.file == rel]
    lines = _line_map(objects)
    out: list[Place] = []
    start = 0
    while True:
        index = text.find(old, start)
        if index < 0:
            break
        first = text.count("\n", 0, index) + 1
        span = old.count("\n") + 1
        hit = next((lines[n] for n in range(first, first + span) if n in lines), None)
        line = next((n for n in range(first, first + span) if n in lines), first)
        if hit is None:
            out.append(Place(first, None, None, None, "unknown"))
        else:
            obj, comp, field = hit
            mine, usual, raw, agree, total, label = peer_value(peers, obj, comp, field)
            if usual is None or mine is None or total < cs._MIN_PEERS:
                status = "unknown"
            elif mine != usual and cs._strong(agree, total):
                status = "differs"
            elif mine == usual:
                status = "matches"
            else:
                status = "unknown"
            out.append(
                Place(
                    line,
                    obj,
                    comp,
                    field,
                    status,
                    mine,
                    usual,
                    raw,
                    agree,
                    total,
                    label,
                )
            )
        start = index + max(len(old), 1)
    return out


# --- a unique old_string around one line -------------------------------------------------


def unique_window(
    text: str, line: int, *, max_lines: int = _MAX_WINDOW
) -> tuple[str, int] | None:
    """The shortest run of whole lines around `line` (1-based) that occurs once in `text`, and
    the index of `line` within it; None when none of up to `max_lines` lines is unique.
    """
    rows = text.split("\n")
    if not 0 < line <= len(rows):
        return None
    target = line - 1
    for size in range(1, max_lines + 1):
        # Prefer windows that end on the line (fields above it name the component), then
        # those that reach further down.
        for above in range(size - 1, -1, -1):
            first = target - above
            last = first + size - 1
            if first < 0 or last >= len(rows):
                continue
            window = "\n".join(rows[first : last + 1])
            if window.strip() and text.count(window) == 1:
                return window, above
    return None


def _call(rel: str, old: str, new: str) -> str:
    return "Edit " + json.dumps(
        {"file_path": rel, "old_string": old, "new_string": new}, ensure_ascii=False
    )


def fix_call(text: str, rel: str, line: int, new_line: str) -> str | None:
    """A ready Edit that changes line `line` of `text` into `new_line`, with a unique old_string."""
    found = unique_window(text, line)
    if found is None:
        return None
    window, above = found
    rows = window.split("\n")
    rows[above] = new_line
    return _call(rel, window, "\n".join(rows))


def _with_value(row: str, value: str) -> str | None:
    match = re.match(r"^(\s*-?\s*\w+:)( .*)?$", row)
    return f"{match.group(1)} {value}" if match else None


# --- unity.yaml_edit_guard -----------------------------------------------------------------


class YamlEditGuard:
    """Answers an Edit of a prefab or scene whose old_string occurs in several places."""

    def __init__(self) -> None:
        self.refused: set[str] = set()
        self.stats = {
            "multi_match": 0,
            "replace_all_refused": 0,
            "replace_all_repeated": 0,
            "replace_all_allowed": 0,
        }

    def check(
        self, model: cs.ProjectModel, rel: str, text: str, arguments: dict[str, Any]
    ) -> str | None:
        """The observation to return instead of running the Edit, or None to run it."""
        if Path(rel).suffix not in _YAML:
            return None
        old = str(arguments.get("old_string") or "")
        new = str(arguments.get("new_string") or "")
        if not old.strip():
            return None
        count = text.count(old)
        replace_all = str(arguments.get("replace_all")).lower() in ("true", "1")
        if count < 2 or (replace_all and count < 3):
            return None
        found = places(model, rel, text, old, cs._peers(model))
        differs = [p for p in found if p.status == "differs"]
        matches = [p for p in found if p.status == "matches"]
        key = json.dumps([rel, old, new, replace_all])
        if replace_all:
            if len(matches) < _MIN_CONFORMING or len(matches) <= 2 * len(differs):
                # Mostly places that differ from their peers (a fault spread over many objects,
                # e.g. a tag lost on a block's ground tiles): run it; after_replace_all says which
                # agreeing places it changed too.
                self.stats["replace_all_allowed"] += 1
                return None
            if key in self.refused:
                self.stats["replace_all_repeated"] += 1
                return None
            self.refused.add(key)
            self.stats["replace_all_refused"] += 1
            head = (
                f"ERROR: not applied: replace_all would change {count} places in {rel}, and "
                f"{len(matches)} of them agree with their peers. {MARK} What each place is:"
            )
        else:
            self.stats["multi_match"] += 1
            head = f"ERROR: old_string matched {count} places in {rel}; nothing was changed. {MARK} What each place is:"
        listing = self._listing(
            text,
            rel,
            old,
            new,
            found,
            differs,
            matches,
            replace_all,
            count,
            model.guids,
        )
        return "\n".join([head, *listing])

    def _listing(
        self,
        text: str,
        rel: str,
        old: str,
        new: str,
        found: list[Place],
        differs: list[Place],
        matches: list[Place],
        replace_all: bool,
        count: int,
        guids: Any,
    ) -> list[str]:
        out: list[str] = []
        if differs:
            out.append(
                f"- {len(differs)} place(s) differ from their peers (where a fault would be):"
            )
            for place in differs[:_MAX_LISTED]:
                out.append(
                    f"  {place.label()} is {cs._shown(place.mine or '', guids)}; "
                    f"{place.agree} of {place.total} {place.peers} have {cs._shown(place.usual or '', guids)}."
                )
                call = self._one_place(text, rel, old, new, place.line)
                if call:
                    out.append(f"    To change only this place: {call}")
            if len(differs) > _MAX_LISTED:
                rest = ", ".join(
                    str(p.line) for p in differs[_MAX_LISTED : _MAX_LISTED + 12]
                )
                out.append(
                    f"  ... and {len(differs) - _MAX_LISTED} more at lines {rest}."
                )
        else:
            out.append("- None of the places differs from its peers.")
        if matches:
            names = []
            for place in matches:
                name = (
                    f"'{place.owner.name}'"
                    if place.owner is not None
                    else f"line {place.line}"
                )
                if name not in names:
                    names.append(name)
            more = f" and {len(names) - 6} more" if len(names) > 6 else ""
            out.append(
                f"- {len(matches)} place(s) agree with their peers ({', '.join(names[:6])}{more}); "
                f"changing them would make them differ."
            )
        unknown = [p for p in found if p.status == "unknown"]
        if unknown:
            where = ", ".join(str(p.line) for p in unknown[:12]) + (
                " ..." if len(unknown) > 12 else ""
            )
            out.append(
                f"- {len(unknown)} place(s) have no peers to compare with (lines {where})."
            )
        out.append(
            "Edit the place you mean with an old_string that occurs once (include the lines around it)."
        )
        return out

    def before_allowed(
        self, model: cs.ProjectModel, rel: str, text: str, arguments: dict[str, Any]
    ) -> str:
        """For a replace_all the guard let through: a note naming the places that agreed with
        their peers (computed on the text before the edit), or ""."""
        if Path(rel).suffix not in _YAML or str(
            arguments.get("replace_all")
        ).lower() not in ("true", "1"):
            return ""
        old = str(arguments.get("old_string") or "")
        if not old.strip() or text.count(old) < 3:
            return ""
        found = places(model, rel, text, old, cs._peers(model))
        matches = [p for p in found if p.status == "matches"]
        if len(matches) < _MIN_CONFORMING:
            return ""
        names = []
        for place in matches:
            name = (
                f"'{place.owner.name}' line {place.line}"
                if place.owner is not None
                else f"line {place.line}"
            )
            if name not in names:
                names.append(name)
        more = f" and {len(names) - 6} more" if len(names) > 6 else ""
        return (
            f"{MARK} {len(matches)} of the {len(found)} places agreed with their peers before this edit and now "
            f"differ: {', '.join(names[:6])}{more}. If they should not have changed, set them back one by one."
        )

    @staticmethod
    def _one_place(text: str, rel: str, old: str, new: str, line: int) -> str | None:
        found = unique_window(text, line)
        if found is None:
            return None
        window, _above = found
        if old not in window:
            # The match spans more than the window: widen the window to the whole match.
            return None
        return _call(rel, window, window.replace(old, new, 1))


# --- unity.finding_fixes -------------------------------------------------------------------


_FIELD_DECL = r"(?:\[[^\]]*\]\s*)*(?:public|protected|private|internal)?\s*(?:readonly\s+)?([A-Za-z_][\w.]*)\s+{name}\s*[;=]"


def field_type(model: cs.ProjectModel, cls: str, field: str) -> str | None:
    """The declared C# type of a serialized field of class `cls` (its own script, or a base
    class among the project's scripts)."""
    scripts = model.scripts()
    seen: set[str] = set()
    while cls and cls not in seen:
        seen.add(cls)
        source = next(
            (text for rel, text in scripts.items() if Path(rel).stem == cls), None
        )
        if source is None:
            return None
        source = cs.strip_comments(source)
        match = re.search(_FIELD_DECL.format(name=re.escape(field)), source)
        if match:
            return match.group(1).split(".")[-1]
        base = re.search(rf"\bclass\s+{re.escape(cls)}\s*:\s*([\w.]+)", source)
        cls = base.group(1).split(".")[-1] if base else ""
    return None


def local_candidates(
    model: cs.ProjectModel, obj: cs.Obj, comp: cs.Comp, field: str
) -> list[tuple[cs.Obj, cs.Comp | None, str]]:
    """Objects or components in the same file that fit the C# type of `field`:
    (owner, component or None for a GameObject, fileID)."""
    ftype = field_type(model, comp.type, field)
    if not ftype:
        return []
    parsed = model._parsed(obj.file)
    objects = [o for o in (parsed.objects if parsed else []) if o.file == obj.file]
    if ftype == "GameObject":
        return [(o, None, o.file_id) for o in objects]
    types = (ftype, *_BUILTIN_FAMILIES.get(ftype, ()))
    return [(o, c, c.file_id) for o in objects for c in o.comps if c.type in types]


def suggested_value(
    model: cs.ProjectModel,
    peers: cs.Peers,
    obj: cs.Obj,
    comp: cs.Comp | None,
    field: str,
) -> tuple[str, str] | None:
    """(raw value to write, why) for a field of `obj` that differs from its peers or is empty."""
    mine, usual, raw, agree, total, label = peer_value(peers, obj, comp, field)
    if mine is None:
        return None
    # A ready value only where the peers are close to unanimous (the checks show a difference
    # from 80 %; a value to copy needs more).
    if (
        usual is not None
        and raw
        and mine != usual
        and cs._strong(agree, total)
        and agree >= _FIX_AGREEMENT * total
        and usual not in ("local", "missing")
    ):
        return raw, f"the value {agree} of {total} {label} have"
    if comp is not None and mine in ("none", "missing"):
        candidates = local_candidates(model, obj, comp, field)
        own = [c for c in candidates if c[0] is obj]
        pick = own if len(own) == 1 else candidates if len(candidates) == 1 else []
        if pick:
            owner, part, file_id = pick[0]
            what = part.type if part is not None else "GameObject"
            where = (
                "on the same object"
                if owner is obj
                else f"on '{owner.path}', the only one in {obj.file}"
            )
            return "{fileID: " + file_id + "}", f"the {what} {where}"
    return None


def fix_for(
    model: cs.ProjectModel,
    peers: cs.Peers,
    obj: cs.Obj,
    comp: cs.Comp | None,
    field: str,
) -> str | None:
    """'Fix: Edit {...} (why)' for one field, or None."""
    value = suggested_value(model, peers, obj, comp, field)
    if value is None:
        return None
    raw, why = value
    line = obj.attrs[field][1] if comp is None else comp.fields[field][2]
    text = model.text(obj.file) or ""
    rows = text.split("\n")
    if not 0 < line <= len(rows):
        return None
    new_line = _with_value(rows[line - 1], raw)
    if new_line is None or new_line == rows[line - 1]:
        return None
    call = fix_call(text, obj.file, line, new_line)
    return f"Fix ({why}): {call}" if call else None


def cross_file_reference(
    model: cs.ProjectModel, fid: str, rel: str
) -> tuple[str, str, str] | None:
    """For a local {fileID: fid} that `rel` does not contain: the one other prefab or asset
    that has an object with that fileID, the object's kind, and the reference written with
    that file's guid; None when no single file has it."""
    anchor = re.compile(rf"^--- !u!\d+ &{re.escape(fid)}\b", re.M)
    assets = model.project / "Assets"
    hits = []
    for path in assets.rglob("*"):
        if path.suffix not in (".prefab", ".asset") or "/Tests/" in path.as_posix():
            continue
        other = model._rel(path)
        if other == rel:
            continue
        text = model.text(other)
        if text and f"&{fid}" in text and anchor.search(text):
            hits.append((other, text))
            if len(hits) > 1:
                return None
    if len(hits) != 1:
        return None
    other, text = hits[0]
    guid = model.guid_of(other)
    if not guid:
        return None
    kind = cs._doc_kind(text, fid, model.guids) or "object"
    kind = kind.split(":")[-1]
    # The type number the project's own references to that file use (3 for prefabs, 2 for
    # native assets); 3 when nothing refers to it yet.
    kinds = Counter()
    for referrer in model.referrers(guid, skip=other)[:20]:
        kinds.update(
            re.findall(rf"guid: {guid}, type: (-?\d+)", model.text(referrer) or "")
        )
    type_id = (
        kinds.most_common(1)[0][0]
        if kinds
        else ("3" if other.endswith(".prefab") else "2")
    )
    return other, kind, f"{{fileID: {fid}, guid: {guid}, type: {type_id}}}"


# --- unity.new_failure_note ----------------------------------------------------------------


_DIGITS = re.compile(r"\d+(?:\.\d+)?")


_VIOLATED = re.compile(r'"violated"\s*:\s*"([^"]*)"')


def _headline(message: str) -> str:
    """A failure message's first line; for a keypoint failure, what it says was violated."""
    match = _VIOLATED.search(message or "")
    if match:
        return match.group(1)[:100]
    return (message or "").strip().split("\n", 1)[0][:100]


def failure_signature(test: str, message: str) -> str:
    """The test and what its failure says, without numbers; for a keypoint failure only its
    "violated" text, so the same check failing on another object is not a new failure.
    """
    return f"{test} | {_DIGITS.sub('#', _headline(message))}"


def describe_edit(rel: str, before: str | None, old: str, new: str) -> str:
    """One line: the file and the lines an Edit added or removed."""
    name = Path(rel).name
    where = ""
    if before and old and old in before:
        where = f" line {before.count(chr(10), 0, before.index(old)) + 1}"
    removed, added = [], []
    for row in difflib.ndiff(old.split("\n"), new.split("\n")):
        if row.startswith("- ") and row[2:].strip():
            removed.append(row[2:].strip())
        elif row.startswith("+ ") and row[2:].strip():
            added.append(row[2:].strip())
    parts = []
    if removed:
        parts.append(
            "removed "
            + "; ".join(f"`{r[:70]}`" for r in removed[:2])
            + (" ..." if len(removed) > 2 else "")
        )
    if added:
        parts.append(
            "added "
            + "; ".join(f"`{a[:70]}`" for a in added[:2])
            + (" ..." if len(added) > 2 else "")
        )
    return f"{name}{where}: " + (", ".join(parts) if parts else "edited")


def describe_tool_change(name: str, arguments: dict[str, Any]) -> str:
    keep = {k: v for k, v in arguments.items() if k not in ("search_method",)}
    text = json.dumps(keep, ensure_ascii=False)
    return f"{name} {text[:160]}{'...' if len(text) > 160 else ''}"


class ChangeLog:
    """The agent's changes between full test runs, and failures that first appear after them."""

    def __init__(self) -> None:
        self.pending: list[str] = []
        self.seen: set[str] | None = None
        self.notes = 0

    def record(self, description: str) -> None:
        if description and description not in self.pending:
            self.pending.append(description)

    def after_run(self, failures: list[tuple[str, str]]) -> str:
        """`failures`: (test, message) of a full run. The note, or "" (first run: baseline)."""
        signatures = {failure_signature(t, m): (t, m) for t, m in failures}
        if self.seen is None:
            self.seen = set(signatures)
            self.pending.clear()
            return ""
        new = [signatures[s] for s in signatures if s not in self.seen]
        self.seen |= set(signatures)
        changes, self.pending = self.pending, []
        if not new or not changes:
            return ""
        self.notes += 1
        tests = "; ".join(f"{t} ({_headline(m)})" for t, m in new[:3])
        lines = [
            f"{MARK} New failure(s), not in the earlier runs: {tests}.",
            "Your changes since the previous run:",
            *(f"  - {c}" for c in changes[-6:]),
            "One of them may have caused it: undo a change the bug report does not need, or correct the value of one it needs.",
        ]
        return "\n".join(lines)


PASS_NOTE = (
    f"{MARK} All {{total}} visible tests pass. If the bug report's symptoms are fixed, finish now: "
    "reply with a short summary of the fix, without a tool call. More test runs or edits are not needed."
)

# unity.green_minimality: the same run, when the note above it lists changes the tests do not need.
PASS_NOTE_UNDO = (
    f"{MARK} All {{total}} visible tests pass, but not every change of yours is needed (see above): "
    "undo the changes listed above, run the tests again, then finish."
)

# v8-clean (unity.semantic_diff_gate): brief root-cause check before finishing to reduce fake/test-gaming fixes.
PASS_NOTE_SEMANTIC_GATE = (
    f"{MARK} All {{total}} visible tests pass. Before finishing, verify two things: "
    "(1) your diff directly fixes the root cause described in the bug report (not a workaround or compensating constant), and "
    "(2) no unrelated files or logic were altered. If both hold, reply with a short summary of the fix without a tool call."
)
