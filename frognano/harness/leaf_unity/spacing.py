"""vf-hehe (from v8-final): whitespace-tolerant C# Edit matching (`unity.edit_respace`).

Applies a script Edit when `old_string` matches exactly one span in the file up to
whitespace differences, re-indenting `new_string` to match the file's style.
Scripts only (.cs): YAML asset indentation is semantically significant.
"""

from __future__ import annotations

import difflib

from frognano.harness.leaf_unity.edit_feedback import whitespace_matches
from frognano.harness.leaf_unity.edit_reindent import TAB_COLUMNS, _columns, _lead


def _norm(line: str) -> str:
    return " ".join(line.split())


def _shifted(lead: str, columns: int) -> str:
    if columns > 0:
        return lead + ("\t" * max(1, columns // TAB_COLUMNS) if "\t" in lead else " " * columns)
    while columns < 0 and lead:
        columns += TAB_COLUMNS if lead[-1] == "\t" else 1
        lead = lead[:-1]
    return lead


def respaced(text: str, old: str, new: str) -> tuple[str, str, tuple[int, int]] | None:
    """Return `(exact_old, reindented_new, (first, last))`, or None when not a unique match."""
    if not old.strip() or old in text:
        return None
    spans = whitespace_matches(text, old)
    if len(spans) != 1:
        return None
    first, last = spans[0]
    there = text.splitlines()[first - 1 : last]
    ends = old.endswith("\n")
    was = old.strip("\r\n").split("\n")
    now = new.strip("\r\n").split("\n") if new.strip() else []
    while was and not was[-1].strip():
        was.pop()
    while was and not was[0].strip():
        was.pop(0)
    if len(was) != len(there):
        return None
    exact = "\n".join(there) + ("\n" if ends else "")
    if text.count(exact) != 1:
        return None
    middle = len(was) > 1 and not _lead(was[0]) and bool(_lead(there[0]))
    known = [i for i, line in enumerate(was) if line.strip() and not (middle and i == 0)] or [0]

    def indent(line: str, near: int) -> str:
        lead = _lead(line)
        like = min(known, key=lambda i: (_lead(was[i]) != lead, abs(i - near)))
        return _shifted(_lead(there[like]), _columns(lead) - _columns(_lead(was[like])))

    out: list[str] = []
    matcher = difflib.SequenceMatcher(None, [_norm(x) for x in was], [_norm(x) for x in now], autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        for offset, line in enumerate(now[j1:j2]):
            at = min(i1 + offset, len(was) - 1)
            if not line.strip():
                out.append("")
            elif tag == "equal" and _lead(line) == _lead(was[at]):
                out.append(there[at])
            elif middle and j1 + offset == 0 and not _lead(line):
                out.append(_lead(there[0]) + line.strip())
            else:
                out.append(indent(line, at) + line.strip())
    return exact, "\n".join(out) + ("\n" if ends and out else ""), (first, last)


def respace_note(first: int, last: int) -> str:
    return (
        f"old_string matched lines {first}-{last} only with different white space; it was applied there, "
        "with new_string indented like the file."
    )
