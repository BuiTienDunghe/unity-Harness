"""Apply an Edit whose old_string differs from the file only in indentation (R5).

Leaf's Edit replaces an exact string. In the loop pilot 76 of 88 failed Edits
(Qwen 72 of 81) were refused because old_string differed from the file only in
whitespace (docs/reports/failure-analysis-remedies-2026-12-12.md, 2.1d); in 62
of the 76 the only difference was the indentation, shifted by the same number
of columns on every line. C2 (edit_feedback.py) already shows the agent the
file's lines; this goes one step further for that safe case only and applies
the edit, with new_string shifted the same way.

`reindented` returns None, and the Edit is refused as before, unless all of
these hold:

- old_string is not in the file as is, and its lines (blank lines at either end
  dropped) match exactly one place in the file when whitespace is ignored
  (edit_feedback.whitespace_matches);
- on every non-blank line, old_string and the file agree once leading and
  trailing whitespace are removed (no difference inside a line);
- old_string has no blank line before its first non-blank line;
- one indentation of old_string always maps to one indentation of the file, and
  the shift in columns (a tab counts 4) is the same on every non-blank line;
- every line of new_string can be indented: with the file's own indentation
  where old_string used the same indentation, else by the same shift, written in
  tabs or spaces as the file's matched lines are (refused when they mix both or
  the shift would go below column 0).

Nothing here reads anything but the file the agent chose to edit and the call's
own arguments, so it is the same at F0..F4.
"""

from __future__ import annotations

from frognano.harness.leaf_unity.edit_feedback import whitespace_matches

TAB_COLUMNS = 4


def _lead(line: str) -> str:
    return line[: len(line) - len(line.lstrip(" \t"))]


def _columns(ws: str) -> int:
    return sum(TAB_COLUMNS if ch == "\t" else 1 for ch in ws)


def reindented(text: str, old: str, new: str) -> tuple[str, str, tuple[int, int]] | None:
    """(old_string as the file has it, new_string shifted, (first, last) line)."""
    if not old or old in text:
        return None
    spans = whitespace_matches(text, old)
    if len(spans) != 1:
        return None
    first, last = spans[0]
    old_lines = old.split("\n")
    if old_lines[0].strip() == "":
        return None
    trailing_newline = old.endswith("\n")
    while old_lines and old_lines[-1].strip() == "":
        old_lines.pop()
    file_lines = text.splitlines()[first - 1 : last]
    if len(old_lines) != len(file_lines):
        return None
    mapping: dict[str, str] = {}
    shifts: set[int] = set()
    for mine, theirs in zip(old_lines, file_lines):
        if mine.strip() == "" and theirs.strip() == "":
            continue
        if mine.strip(" \t\r") != theirs.strip(" \t\r"):
            return None
        a, b = _lead(mine), _lead(theirs)
        if mapping.setdefault(a, b) != b:
            return None
        shifts.add(_columns(b) - _columns(a))
    if len(shifts) != 1:
        return None
    shift = shifts.pop()
    used = "".join(mapping.values())
    if "\t" in used and " " in used:
        unit = None
    elif "\t" in used:
        unit = "\t"
    else:
        unit = " "
    shifted = []
    for line in new.split("\n"):
        if line.strip() == "":
            shifted.append(line)
            continue
        lead = _lead(line)
        if lead in mapping:
            shifted.append(mapping[lead] + line[len(lead) :])
            continue
        columns = _columns(lead) + shift
        if columns < 0 or unit is None:
            return None
        if unit == "\t":
            if columns % TAB_COLUMNS:
                return None
            indent = "\t" * (columns // TAB_COLUMNS)
        else:
            indent = " " * columns
        shifted.append(indent + line[len(lead) :])
    exact = "\n".join(file_lines)
    if trailing_newline:
        exact += "\n"
    if text.count(exact) != 1:
        # Not there as is (the file uses \r\n, or has no newline at the end) or
        # there twice (Edit would refuse it): leave it to the agent.
        return None
    return exact, "\n".join(shifted), (first, last)


def reindent_note(first: int, last: int) -> str:
    return (
        f"old_string matched lines {first}-{last} only with different indentation; "
        "it was applied there, with new_string indented the same way."
    )
