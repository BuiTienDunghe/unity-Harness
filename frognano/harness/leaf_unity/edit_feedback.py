"""What an Edit shows besides its one-line result (unity.edit_feedback).

Leaf's Edit answers "Edited <path> (1 replacement)." or an error, and nothing
of the file. On P5 (docs/reports/c1c2-edit-feedback-2026-12-10.md) Qwen read
the file again after 35 of its 67 successful edits, mostly a short window
around the change, and 10 of its 14 failed edits differed from the file only
in whitespace, each at one place. So:

- after a successful Edit, the edited lines with CONTEXT_LINES around them,
  numbered as Read numbers them (C1);
- after "old_string was not found", where the file has the same text with
  other whitespace, else the most similar lines when they are at least
  SIMILAR_MIN alike (C2); after "matched N times", the line of each match.

The first line of the observation is never changed (the analysis code reads
it); the note goes after it. Everything here is a pure function of the file
before and after the edit and of the call's arguments. It shows only the file
the agent chose to edit, which a Read would show it anyway. C1 shows the lines
around the edit. C2 searches the whole file, so it can point to a place the
agent did not name, for example a prefab override in a scene. Nothing comes
from the code-asset graph, and the note works the same way at F0..F4.
"""

from __future__ import annotations

import difflib
from typing import Any

from frognano.harness.leaf.tool_runner import _truthy

CONTEXT_LINES = 10
MAX_LINES = 60
MAX_PLACES = 3
SIMILAR_MIN = 0.9
# A line of old_string found more often than this is too common to anchor a
# similar window on (a scene repeats `objectReference: {fileID: 0}` thousands
# of times).
ANCHOR_MAX_HITS = 50
# Windows scored at most; past it the search gives up (no note) rather than
# keep the episode waiting.
MAX_WINDOWS = 20000


def numbered(lines: list[str], first: int, last: int) -> str:
    """Lines first..last (1-based, inclusive), as Read shows them."""
    first, last = max(1, first), min(len(lines), last)
    return "\n".join(f"{n}. {lines[n - 1]}" for n in range(first, last + 1))


def line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def applied(
    before: str, arguments: dict[str, Any]
) -> tuple[str, list[tuple[int, int]]] | None:
    """The file after the edit as Leaf's runner makes it, and where each
    new_string landed (character spans), or None if the runner refuses it."""
    old = str(arguments.get("old_string") or "")
    new = str(arguments.get("new_string") or "")
    if not old:
        return None
    count = before.count(old)
    replace_all = _truthy(arguments.get("replace_all"))
    if count == 0 or (count != 1 and not replace_all):
        return None
    starts, at = [], before.find(old)
    while at >= 0:
        starts.append(at)
        if not replace_all:
            break
        at = before.find(old, at + len(old))
    shift = len(new) - len(old)
    spans = [(s + i * shift, s + i * shift + len(new)) for i, s in enumerate(starts)]
    after = before.replace(old, new) if replace_all else before.replace(old, new, 1)
    return after, spans


def success_note(before: str, after: str, arguments: dict[str, Any]) -> str | None:
    """C1: the edited lines and their surroundings, after the edit."""
    result = applied(before, arguments)
    if result is None or result[0] != after:
        return None  # the file is not what this edit alone would make it
    lines = after.splitlines()
    if not lines:
        return None
    blocks: list[list[int]] = []
    for start, end in result[1]:
        lo = line_of(after, start)
        hi = line_of(after, max(start, end - 1)) if end > start else lo
        first, last = max(1, lo - CONTEXT_LINES), min(len(lines), hi + CONTEXT_LINES)
        if blocks and first <= blocks[-1][1] + 1:
            blocks[-1][1] = max(blocks[-1][1], last)
        else:
            blocks.append([first, last])
    parts = []
    for first, last in blocks[:MAX_PLACES]:
        shown = min(last, first + MAX_LINES - 1)
        part = f"Lines {first}-{shown} after the edit:\n{numbered(lines, first, shown)}"
        if shown < last:
            part += f"\n[lines {shown + 1}-{last} not shown]"
        parts.append(part)
    if len(blocks) > MAX_PLACES:
        parts.append(f"[{len(blocks) - MAX_PLACES} more edited places not shown]")
    return "\n".join(parts)


def _norm(line: str) -> str:
    return " ".join(line.split())


def _wanted(old: str) -> list[str]:
    want = [_norm(line) for line in old.splitlines()]
    while want and not want[0]:
        want.pop(0)
    while want and not want[-1]:
        want.pop()
    return want


def whitespace_matches(text: str, old: str) -> list[tuple[int, int]]:
    """Line ranges where the file has old_string's lines with other spacing."""
    want = _wanted(old)
    if not want:
        return []
    normed = [_norm(line) for line in text.splitlines()]
    n = len(want)
    return [
        (i + 1, i + n)
        for i in range(len(normed) - n + 1)
        if normed[i] == want[0] and normed[i : i + n] == want
    ]


def most_similar(text: str, old: str) -> list[tuple[int, int]]:
    """The windows of lines most like old_string, if at least SIMILAR_MIN alike:
    every window that ties for the best ratio, as non-overlapping line ranges.

    Only windows that share a line with old_string are scored, anchored on
    its rarer lines (a single-line old_string is compared with every line of
    about its length): enough near a 0.9 threshold, and fast on a 60 000-line
    scene."""
    want = _wanted(old)
    if not want:
        return []
    normed = [_norm(line) for line in text.splitlines()]
    target = "\n".join(want)
    n = len(want)
    if n == 1:
        starts: list[int] | range = range(len(normed))
        sizes: tuple[int, ...] = (1,)
    else:
        index: dict[str, list[int]] = {}
        for i, line in enumerate(normed):
            if len(line) >= 3:
                index.setdefault(line, []).append(i)
        anchors = [(j, index[line]) for j, line in enumerate(want) if line in index]
        if not anchors:
            return []
        rare = [(j, hits) for j, hits in anchors if len(hits) <= ANCHOR_MAX_HITS]
        if not rare:
            rare = [min(anchors, key=lambda item: len(item[1]))]
        found: set[int] = set()
        for j, hits in rare:
            for i in hits:
                found.update(range(i - j - 1, i - j + 2))
        starts = sorted(s for s in found if 0 <= s < len(normed))
        sizes = (n - 1, n, n + 1)
        if len(starts) * len(sizes) > MAX_WINDOWS:
            return []
    best = SIMILAR_MIN
    scored: list[tuple[float, int, int]] = []
    for start in starts:
        for size in sizes:
            if size < 1 or start + size > len(normed):
                continue
            window = "\n".join(normed[start : start + size])
            shorter, longer = sorted((len(target), len(window)))
            if 2 * shorter < SIMILAR_MIN * (shorter + longer):
                continue  # real_quick_ratio, without building a matcher
            matcher = difflib.SequenceMatcher(None, target, window, autojunk=False)
            if (
                matcher.real_quick_ratio() < SIMILAR_MIN
                or matcher.quick_ratio() < SIMILAR_MIN
            ):
                continue
            ratio = matcher.ratio()
            if ratio >= best - 1e-9:
                best = max(best, ratio)
                scored.append((ratio, start + 1, start + size))
    places: list[tuple[int, int]] = []
    for _, lo, hi in sorted(w for w in scored if w[0] >= best - 1e-9):
        if places and lo <= places[-1][1]:
            continue  # overlaps a window already kept
        places.append((lo, hi))
    return sorted(places)


def _ranges(spans: list[tuple[int, int]], limit: int = 10) -> str:
    shown = [f"{a}-{b}" if b > a else str(a) for a, b in spans[:limit]]
    more = f" and {len(spans) - limit} more" if len(spans) > limit else ""
    return ", ".join(shown) + more


def failure_note(text: str, arguments: dict[str, Any], error: str) -> str | None:
    """C2: where the file is closest to old_string, for Edit's two refusals."""
    old = str(arguments.get("old_string") or "")
    if not old:
        return None
    lines = text.splitlines()
    if "matched" in error:
        starts = []
        at = text.find(old)
        while at >= 0:
            starts.append(line_of(text, at))
            at = text.find(old, at + len(old))
        if len(starts) < 2:
            return None
        return f"old_string starts at lines {_ranges([(s, s) for s in starts])}."
    if "not found" not in error:
        return None
    spans = whitespace_matches(text, old)
    if len(spans) == 1:
        a, b = spans[0]
        return (
            f"The file has this text with different whitespace at lines {a}-{b}:\n"
            f"{numbered(lines, a, b)}"
        )
    if spans:
        return f"The file has this text with different whitespace at lines {_ranges(spans)}."
    places = most_similar(text, old)
    if len(places) == 1:
        a, b = places[0]
        return (
            f"The most similar lines in the file are {a}-{b}:\n"
            f"{numbered(lines, a, b)}"
        )
    if places:
        return f"The most similar lines in the file are at lines {_ranges(places)}."
    return None


def edit_note(
    before: str, after: str | None, arguments: dict[str, Any], observation: str
) -> str | None:
    """The note for one Edit call, from the file before and after it."""
    first = observation.lstrip().splitlines()[0] if observation.strip() else ""
    if first.startswith("Edited ") and after is not None:
        return success_note(before, after, arguments)
    if first.startswith("ValueError: old_string"):
        return failure_note(before, arguments, first)
    return None
