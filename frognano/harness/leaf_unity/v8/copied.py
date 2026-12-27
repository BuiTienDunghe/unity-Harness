"""An Edit whose old_string was copied from what a tool printed, not from the file.

Search prints `Assets/A.prefab:12: m_IsTrigger: 1   ('Spike Up', PolygonCollider2D)` and Read
prints `12. text`. The path, the line number and the name in brackets are not in the file, and a
small model copies them: 12 of the 14 refused Edits in the first chat of mp-dev-02. What was
meant is clear, so the additions are taken off. The name in brackets also says which place is
meant when the line itself occurs several times.

Only for an old_string that the file does not have as it is.
"""

from __future__ import annotations

import re
from collections.abc import Callable

from frognano.harness.leaf_unity.edit_feedback import whitespace_matches

_OWNER = re.compile(r"[ \t]*\(('[^'\n]*'(?:, \w+)?)\)[ \t]*$")
_PLACE = re.compile(r"^\s*Assets/[^:\n]+:\d+: ?")
_NUMBER = re.compile(r"^\s*\d+\.(?: |$)")
MAX_CONTEXT = 40


class NotThere(ValueError):
    """The edit is clear, and the file has nothing for it. The text says why."""


def _clean(text: str, *, numbers: bool) -> tuple[str, list[str]]:
    out, owners = [], []
    for line in text.split("\n"):
        bare = _PLACE.sub("", line)
        if numbers:
            bare = _NUMBER.sub("", bare)
        found = _OWNER.search(bare)
        if found:
            owners.append(found.group(1))
            bare = bare[: found.start()]
            if not bare.strip():
                continue  # the name alone on a line of its own
        out.append(bare)
    return "\n".join(out), owners


def as_in_file(text: str, old: str, new: str, owner_of: Callable[[int], str]) -> tuple[str, str] | None:
    """(old_string, new_string) as they are meant, or None when nothing was copied along.
    `owner_of(line)`: the name Search prints for a line of this file."""
    if not old.strip() or old in text:
        return None
    lines = [line for line in old.split("\n") if line.strip()]
    numbers = all(_NUMBER.match(_PLACE.sub("", line)) for line in lines)
    bare, owners = _clean(old, numbers=numbers)
    if bare == old or not bare.strip():
        return None
    replacement, _ = _clean(new, numbers=numbers)
    if replacement == bare:
        if owners:
            raise NotThere("Without the name in brackets, which Search adds, old_string and new_string are the same: nothing to change.")
        return bare, replacement
    if bare not in text:
        return _other_spacing(text, bare, replacement, set(owners), owner_of) or (bare, replacement)
    if len(set(owners)) == 1:
        at = [m.start() for m in re.finditer(re.escape(bare), text)]
        whose = {start: owner_of(text.count("\n", 0, start) + 1) for start in at}
        mine = [start for start, name in whose.items() if name == owners[0]]
        if not mine and all(whose.values()):
            line = text.count("\n", 0, at[0]) + 1
            raise NotThere(
                f"{owners[0]} does not have `{bare.strip()[:80]}` (any more): line {line} is in {whose[at[0]]}. "
                "Read the lines of the object you mean."
            )
        if len(mine) == 1 and len(at) > 1:
            return _unique(text, mine[0], bare, replacement)
    return bare, replacement


def _other_spacing(
    text: str, old: str, new: str, owners: set[str], owner_of: Callable[[int], str]
) -> tuple[str, str] | None:
    """The lines as the file indents them, when the name in brackets leaves one place."""
    spans = whitespace_matches(text, old)
    if len(owners) == 1:
        spans = [span for span in spans if owner_of(span[0]) in owners]
    was, now = old.strip("\n").split("\n"), new.strip("\n").split("\n")
    if len(spans) != 1 or len(was) != len(now):
        return None
    first, last = spans[0]
    lines = text.split("\n")
    there = lines[first - 1 : last]
    if len(there) != len(now):
        return None
    changed = [line[: len(line) - len(line.lstrip())] + wanted.strip() for line, wanted in zip(there, now, strict=True)]
    return _unique(text, sum(len(line) + 1 for line in lines[: first - 1]), "\n".join(there), "\n".join(changed))


def _unique(text: str, start: int, old: str, new: str) -> tuple[str, str]:
    """The same edit with as many lines around it as make its place unique."""
    first, last = start, start + len(old)
    for _ in range(MAX_CONTEXT):
        if text.count(text[first:last]) == 1:
            break
        first = text.rfind("\n", 0, max(first - 1, 0)) + 1
        end = text.find("\n", min(last + 1, len(text)))
        last = end if end >= 0 else len(text)
    return text[first:last], text[first:start] + new + text[start + len(old) : last]
