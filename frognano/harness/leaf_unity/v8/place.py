"""Which place an Edit means, when its old_string is in the file several times.

A prefab says `m_IsTrigger: 1` once per object. In the v8 runs up to 2026-12-26, 11 Edits of prefabs were
refused with line numbers only ("different whitespace at lines 5718, 6022"), and LFM3 wrote the number it
meant into old_string ("5718.   m_IsTrigger: 1"), where it was taken off as text that is not in the file.

The number now chooses the place: the one copied from Read or Search, or the argument `line`. Without one,
nothing is changed and each place is named by its line and its object. No place is ever guessed.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

from frognano.harness.leaf_unity.edit_feedback import whitespace_matches
from frognano.harness.leaf_unity.edit_reindent import reindented
from frognano.harness.leaf_unity.v8.copied import NotThere, _unique
from frognano.harness.leaf_unity.v8.spacing import respaced

MAX_LISTED = 12
CHOOSE = "Give the number as `line` to edit one of them."
_COPIED = re.compile(r"^\s*(?:Assets/[^:\n]+:(\d+): ?|(\d+)\.(?: |$))")


@dataclass(frozen=True)
class Place:
    first: int  # lines, from 1
    last: int
    old: str  # as the file has it
    new: str
    start: int  # offset in the text


def copied_line(text: str, old: str) -> int | None:
    """The line number in front of the first line of old_string, as Read and Search print it."""
    found = None if old in text else _COPIED.match(old.lstrip("\n"))
    return int(found[1] or found[2]) if found else None


def places(text: str, old: str, new: str) -> tuple[list[Place], bool]:
    """Where old_string is, and whether only with other spacing."""
    if not old.strip():
        return [], False
    if old in text:
        out, at = [], text.find(old)
        while at >= 0:
            first = text.count("\n", 0, at) + 1
            out.append(Place(first, first + old.rstrip("\n").count("\n"), old, new, at))
            at = text.find(old, at + len(old))
        return out, False
    lines, out = text.split("\n"), []
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line) + 1)
    for first, last in whitespace_matches(text, old):
        there = "\n".join(lines[first - 1 : last]) + "\n"
        found = reindented(there, old, new) or respaced(there, old, new)
        if found is None:
            return [], True  # not the same edit in every place
        out.append(Place(first, last, found[0], found[1], offsets[first - 1] + there.index(found[0])))
    return out, True


def listed(
    text: str, found: list[Place], owner_of: Callable[[int], str], known: dict[int, str]
) -> list[str]:
    """Each place (up to MAX_LISTED) with its line number and peer fact or owner."""
    lines = text.split("\n")
    rows = []
    for place in found[:MAX_LISTED]:
        more = next((known[n] for n in range(place.first, place.last + 1) if n in known), "")
        rows.append(f"- line {place.first}: {more or owner_of(place.first) or lines[place.first - 1].strip()[:80]}")
    if len(found) > MAX_LISTED:
        rows.append(f"- {len(found) - MAX_LISTED} more places, at lines {', '.join(str(p.first) for p in found[MAX_LISTED : MAX_LISTED + 20])}")
    return rows


def choose(
    text: str, old: str, new: str, line: int | None, owner_of: Callable[[int], str], facts: Callable[[Place], dict[int, str]]
) -> tuple[str, str] | None:
    """(old_string, new_string) for the one place that is meant; None when the Edit can be tried as it is.
    Raises NotThere with the list of places when it is not said which. `facts`: for some lines, a fact that also names the object."""
    found, spacing = places(text, old, new)
    if len(found) < 2:
        return None
    mine = [p for p in found if line is not None and p.first <= line <= p.last]
    if len(mine) == 1:
        pair = _unique(text, mine[0].start, mine[0].old, mine[0].new)
        if text.count(pair[0]) == 1:
            return pair
    rows = listed(text, found, owner_of, facts(found[0]))
    head = f"old_string is in {len(found)} places{' (with other spacing)' if spacing else ''}:"
    wrong = f"Line {line} is not one of them. " if line is not None and not mine else ""
    raise NotThere("\n".join([head, *rows, wrong + CHOOSE]))
