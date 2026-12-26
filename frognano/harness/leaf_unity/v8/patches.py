"""A change to the project as a patch that can be put on another state of the project.

A state is every text file under Assets/ (path -> bytes). A patch is the difference of two
states. `apply` puts it on a third one: line by line, three-way, so two changes to different
lines of one file combine. When the lines a patch replaces were changed there too, there is
no answer (None); the harness never guesses a merge.
"""

from __future__ import annotations

import difflib
from collections.abc import Mapping
from dataclasses import dataclass

State = Mapping[str, bytes]
_BIG = 4000  # lines; above this difflib may skip frequent lines (scenes have 60,000)


@dataclass(frozen=True)
class Patch:
    """path -> (bytes before, bytes after); None: the file is not there."""

    files: tuple[tuple[str, bytes | None, bytes | None], ...]

    def __bool__(self) -> bool:
        return bool(self.files)

    @property
    def paths(self) -> list[str]:
        return [rel for rel, _, _ in self.files]


def diff(before: State, after: State) -> Patch:
    return Patch(
        tuple(
            (rel, before.get(rel), after.get(rel))
            for rel in sorted({*before, *after})
            if before.get(rel) != after.get(rel)
        )
    )


def apply(base: State, patch: Patch) -> dict[str, bytes] | None:
    """`base` with the patch on it; None when they change the same lines."""
    out = dict(base)
    for rel, before, after in patch.files:
        here = base.get(rel)
        if here == after:
            continue
        if here == before:
            merged = after
        elif here is None or before is None or after is None:
            return None  # created or deleted on one side, changed on the other
        else:
            merged = _merge(before, here, after)
            if merged is None:
                return None
        if merged is None:
            out.pop(rel, None)
        else:
            out[rel] = merged
    return out


def by_file(patch: Patch) -> list[Patch]:
    """One patch per file: a wrong change must not hold back a right one made with it."""
    return [Patch((entry,)) for entry in patch.files]


def changes(old: list[bytes], new: list[bytes]) -> list[tuple[int, int, int, int]]:
    """(start, end, new start, new end) of each run of lines that differs."""
    head = 0
    top = min(len(old), len(new))
    while head < top and old[head] == new[head]:
        head += 1
    tail = 0
    while tail < top - head and old[-1 - tail] == new[-1 - tail]:
        tail += 1
    a, b = old[head : len(old) - tail], new[head : len(new) - tail]
    if not a and not b:
        return []
    matcher = difflib.SequenceMatcher(None, a, b, autojunk=len(a) + len(b) > _BIG)
    return [
        (head + i1, head + i2, head + j1, head + j2)
        for tag, i1, i2, j1, j2 in matcher.get_opcodes()
        if tag != "equal"
    ]


def _merge(before: bytes, here: bytes, after: bytes) -> bytes | None:
    old = before.splitlines(keepends=True)
    ours, theirs = here.splitlines(keepends=True), after.splitlines(keepends=True)
    mine = [(i1, i2, ours[j1:j2]) for i1, i2, j1, j2 in changes(old, ours)]
    other = [(i1, i2, theirs[j1:j2]) for i1, i2, j1, j2 in changes(old, theirs)]
    both = list(mine)
    for start, end, text in other:
        if (start, end, text) in mine:
            continue  # the same change on both sides
        # Two insertions at one place, or replaced lines that overlap: no answer.
        if any(start < e and s < end or start == s or (start == end and s < start < e) for s, e, _ in mine):
            return None
        both.append((start, end, text))
    out: list[bytes] = []
    at = 0
    for start, end, text in sorted(both, key=lambda c: (c[0], c[1])):
        out += old[at:start]
        out += text
        at = end
    out += old[at:]
    return b"".join(out)


def spans(before: bytes | None, after: bytes | None, *, limit: int = 4) -> str:
    """Line numbers of a change, in the text after it: "35-37, 45"."""
    if before is None:
        return "new file"
    if after is None:
        return "deleted"
    found = []
    for i1, i2, j1, j2 in changes(before.splitlines(), after.splitlines()):
        found.append(f"{j1 + 1}-{j2}" if j2 - j1 > 1 else f"{max(j1, 0) + 1}")
    return ", ".join(found[:limit])


def _line(rows: list[bytes], width: int = 110) -> str:
    text = " ".join(" ".join(row.decode("utf-8", "replace").split()) for row in rows).strip()
    return text if len(text) <= width else text[: width - 3].rstrip() + "..."


def in_words(patch: Patch, *, most: int = 3) -> str:
    """What was changed into what: "Assets/A.cs line 16: `return a;` -> `return a && b;`"."""
    parts = []
    for rel, before, after in patch.files[:4]:
        if before is None or after is None:
            parts.append(f"{rel} ({'new file' if before is None else 'deleted'})")
            continue
        old, new = before.splitlines(), after.splitlines()
        rows = []
        for i1, i2, j1, j2 in changes(old, new):
            was, now = _line(old[i1:i2]), _line(new[j1:j2])
            if was == now:
                continue  # white space only
            what = f"`{was}` -> `{now}`" if was and now else (f"added `{now}`" if now else f"removed `{was}`")
            rows.append(f"line {j1 + 1}: {what}")
        more = f"; {len(rows) - most} more places" if len(rows) > most else ""
        parts.append(f"{rel} {'; '.join(rows[:most])}{more}" if rows else f"{rel} (white space only)")
    if len(patch.files) > 4:
        parts.append(f"{len(patch.files) - 4} more files")
    return " AND ".join(parts)


def places(patch: Patch, *, around: int = 2, most: int = 16) -> str:
    """The lines a patch changes, as they are without it, numbered as Read numbers them."""
    parts = []
    for rel, before, after in patch.files[:2]:
        if before is None or after is None:
            continue
        old, new = before.decode("utf-8", "replace").splitlines(), after.decode("utf-8", "replace").splitlines()
        wanted: list[int] = []
        for i1, i2, _, _ in changes(old, new):  # type: ignore[arg-type]
            wanted += [n for n in range(max(0, i1 - around), min(len(old), max(i2, i1 + 1) + around)) if n not in wanted]
        rows, last = [], None
        for n in sorted(wanted)[:most]:
            if last is not None and n != last + 1:
                rows.append("...")
            rows.append(f"{n + 1}. {old[n]}")
            last = n
        if rows:
            parts.append(f"{rel} now:\n" + "\n".join(rows))
    return "\n".join(parts)


def describe(patch: Patch) -> str:
    """"Assets/A.cs (line 12) and Assets/B.prefab (lines 5718)"."""
    parts = []
    for rel, before, after in patch.files[:4]:
        where = spans(before, after)
        word = "" if where in ("new file", "deleted") else ("lines " if "-" in where or "," in where else "line ")
        parts.append(f"{rel} ({word}{where})" if where else rel)
    if len(patch.files) > 4:
        parts.append(f"{len(patch.files) - 4} more files")
    return " and ".join(parts) if len(parts) < 3 else ", ".join(parts[:-1]) + f" and {parts[-1]}"
