"""Facts about one Edit: what it did to the braces of a script, and where a refused old_string
first differs from the file. Compared, not guessed; nothing here says what to write."""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass

from frognano.harness.leaf_unity.edit_feedback import most_similar
from frognano.harness.leaf_unity.v8.compile_help import _braces
from frognano.harness.leaf_unity.v8.patches import spans

_TOKEN = re.compile(r"\w+|[^\w\s]")
_SHOWN = 6  # tokens of a difference


@dataclass(frozen=True)
class ScriptEdit:
    """An Edit of a script that was carried out."""

    path: str
    step: int
    lines: str  # in the file after it
    opened: int  # `{` more than before
    closed: int

    @property
    def unbalanced(self) -> bool:
        return self.opened != self.closed


def script_edit(path: str, step: int, before: str, after: str) -> ScriptEdit:
    (open0, close0), (open1, close1) = _braces(before), _braces(after)
    return ScriptEdit(path, step, spans(before.encode(), after.encode()), open1 - open0, close1 - close0)


def first_difference(text: str, old: str) -> str:
    """For an old_string the file does not have: the first token that differs from the most similar
    lines, or "" when there is no single such place."""
    places = most_similar(text, old)
    if len(places) != 1:
        return ""
    first, last = places[0]
    there: list[tuple[str, int]] = []
    for number, line in enumerate(text.splitlines()[first - 1 : last], first):
        there += [(token, number) for token in _TOKEN.findall(line)]
    mine = _TOKEN.findall(old)
    theirs = [token for token, _ in there]
    for kind, i1, i2, j1, j2 in difflib.SequenceMatcher(None, mine, theirs, autojunk=False).get_opcodes():
        if kind == "equal" or (i1 == 0 and not i2) or (i1 == len(mine) and j2 == len(theirs)):
            continue  # the window of similar lines may begin or end elsewhere
        line = there[min(j1, len(there) - 1)][1]
        have, want = _some(theirs[j1:j2]), _some(mine[i1:i2])
        if kind == "insert":
            return f"First difference, line {line}: the file has `{have}`, old_string does not."
        if kind == "delete":
            return f"First difference, line {line}: old_string has `{want}`, the file does not."
        return f"First difference, line {line}: `{want}` in old_string, `{have}` in the file."
    return ""


def _some(tokens: list[str]) -> str:
    return " ".join(tokens[:_SHOWN]) + (" ..." if len(tokens) > _SHOWN else "")
