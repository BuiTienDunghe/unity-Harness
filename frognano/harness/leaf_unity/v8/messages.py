"""Every sentence v8 tells the model: measurements and the state of the files.

No advice on where or how to repair (decided 2026-12-26: it overfits the harness to its tasks). The only
instructions are on the use of a tool.
"""

from __future__ import annotations

import re

from frognano.harness.leaf_unity.v8.edits import ScriptEdit
from frognano.harness.leaf_unity.v8.ledger import (
    BETTER,
    BROKEN,
    BROKEN_LIMIT,
    DROPPED,
    MOVED,
    SAME,
    Decision,
    Ledger,
    Result,
    Trial,
    Tried,
    log_changes,
)
from frognano.harness.leaf_unity.v8.patches import Patch, by_file, changes, describe, in_words, places
from frognano.harness.leaf_unity.v8.place import CHOOSE
from frognano.harness.leaf_unity.v8.toolbox import short, times

GREEN = "Every visible test passes. The harness has kept this version of the project and ended the task."
NOTEBOOK_HEAD = "[harness] Previous attempt record (not part of the bug report):"
TEST_RESULT_HEAD = "[harness] Current visible test result:"
NO_OP_EDIT = "old_string and new_string are the same; the file is unchanged."

TASK = """{report}

The game is a Unity 2022.3 project in {repo}; scripts, prefabs and scenes are text files under Assets/. You have four tools:
- Read: read a file.
- Search: find text in the files, or files by name.
- Edit: replace text in a file (scripts, prefabs and scenes alike).
- run_tests: run the visible tests and get the result.
The harness compiles the project after each change of a script. It also runs the tests by itself while you think, and tells you the result once you stop editing. It always keeps the best version of the project, so you can try a change without risk.

Fix the project so the game behaves as described. Do not modify anything under Assets/Tests."""


# Approved by the project owner on 2026-12-26. General facts only: nothing about a game or a task.
SYSTEM = """You fix bugs in a Unity 2022.3 game. You have four tools: Read, Search, Edit, run_tests.

About the project:
- Behaviour comes from scripts (.cs) and from values saved in prefabs and scenes. A saved value replaces the default value written in the script.
- One bug can need changes in more than one file.

How to work:
1. Read the failing test: what it expected, what happened, and the values it logged.
2. If a logged value looks wrong, Search its name in scripts, prefabs and scenes.
3. Read the code before you edit it. Make small edits.
4. Call run_tests after an edit. Without a new edit, the result stays the same.

About the harness:
- Lines that start with [harness] tell you what was measured and what happened to your edit.
- "Reverted" does not mean your edit is wrong. The harness keeps it and tries it again with your next edits.

Never change files under Assets/Tests."""

_REVERTS = '- "Reverted" does not mean your edit is wrong. The harness keeps it and tries it again with your next edits.'
_STAYS = "- Your edits stay in the files, also when no more tests pass. To take an edit out, edit the file again."
_BEST = "It always keeps the best version of the project, so you can try a change without risk."
_BEST_STAYS = "It keeps a copy of the best version of the project; your edits stay in the files."


def system(revert: bool) -> str:
    return SYSTEM if revert else SYSTEM.replace(_REVERTS, _STAYS)


def task(short_form: bool, revert: bool) -> str:
    text = TASK_SHORT if short_form else TASK
    return text if revert else text.replace(_BEST, _BEST_STAYS)


# The first message when SYSTEM has told the rest.
TASK_SHORT = """{report}

The project is in {repo}; scripts, prefabs and scenes are text files under Assets/. The harness compiles the project after each change of a script. It also runs the tests by itself while you think, and tells you the result once you stop editing. It always keeps the best version of the project, so you can try a change without risk.

Fix the project so the game behaves as described."""

_ERROR = re.compile(r"(?P<file>[^/\\\s(]+)\((?P<at>\d+,\d+)\): error (?P<code>CS\d+)")
MAX_KEPT, MAX_TRIED, MAX_BROKEN = 3, 6, 2  # lines of the notebook


def count(result: Result) -> str:
    if not result.compiles:
        return "the project does not compile"
    return f"{result.total - len(result.failures)}/{result.total} visible tests pass"


def ago(steps: int) -> str:
    return "in this step" if steps < 1 else f"{steps} step{'s' if steps > 1 else ''} ago"


def change(patch: Patch) -> str:
    return f"your change to {describe(patch)}"


def decision(done: Decision, before: Result, first: Result, tested: Result | None = None) -> str:
    """What the harness did with the agent's change. `before`: the last result told. `tested`: the
    result with the change; when the change was taken out, it is the one shown above this text."""
    now = count(done.result)
    if done.kind == BROKEN:
        return "[harness] Compile failed. Tests not run."
    if done.combined:
        used, left_out = (" and ".join(describe(p) for p in patches) for patches in (done.used, done.left_out))
        what = f" + earlier change to {used}" if used else ""
        what += f", without the earlier change to {left_out}" if left_out else ""
        return f"[harness] Combination tested: last change{what}. {now} (before: {count(before)}). Combination written to the files. Read a file again before you edit it."
    if done.kind == BETTER or done.result.rank < before.rank:
        return f"[harness] {now} (before: {count(before)}). Change kept."
    if not done.change:
        return f"[harness] {now[0].upper()}{now[1:]}."
    if done.undone:
        then = "at the start of this chat" if done.ago is None else f"in the test run {ago(done.ago)}"
        return f"[harness] Files identical to those {then}: {now}. The changes made since then are undone."
    mine = change(done.change)
    if done.repeated:
        steps = min((n for _, n in done.again), default=None)
        when = "made a second time" if steps is None else f"the same as {ago(steps)}"
        return f"[harness] With {mine}, {when}: {now}. Change kept."
    known = "".join(f"The same change to {describe(p)} was tested {ago(n)}. " for p, n in done.again)
    if done.kind == MOVED:
        return f"[harness] {tested_as_before(done.change, done.result)} Logged values: {effect(before, done.result)}. {known}Change kept."
    if done.stays:
        if done.kind == SAME:
            seen = "" if done.result.green else "No logged value changed. "
            return f"[harness] {tested_as_before(done.change, done.result)} {seen}{known}The change is still in the files."
        seen = f"Difference: {differences(before, done.result) or 'other tests fail'}."
        return f"[harness] With {mine}: {now} (before: {count(before)}). {seen} {known}The change is still in the files."
    with_it = tested or done.result
    seen = "no test result or logged value changed" if done.kind == SAME else differences(done.result, with_it)
    text = f"[harness] With {mine}: {count(with_it)}. Without it: {now}. "
    text += f"Difference: {seen}. " if seen else ""
    text += f"{known}Change reverted, queued for a retest with later edits."
    shown = places(done.change)
    return f"{text}\n[harness] {shown}" if shown else text


def tested_as_before(patch: Patch, result: Result) -> str:
    """The run saw the change, and the same tests fail. "6/8 visible tests pass (unchanged)" was read as
    "the harness did not see my change" (LFM3, mp-dev-03, 2026-12-26)."""
    done = "compiled and tested" if any(rel.endswith(".cs") for rel in patch.paths) else "tested"
    failed = len(result.failures)
    same = f"the same {failed} test{'s fail' if failed > 1 else ' fails'} as before it" if failed else "as before it"
    return f"Your change to {describe(patch)} was {done}: {count(result)}, {same}."


def changed_lines(change: Patch, methods: tuple[Any, ...], most: int = 8) -> str:
    """How often the lines the agent wrote ran in the failing tests; "" when none of them is code that runs."""
    hits: dict[str, dict[int, int]] = {}
    for method in methods:
        lines = hits.setdefault(method.file, {})
        for line, count in method.hits.items():
            lines[line] = max(lines.get(line, 0), count)
    rows = []
    for rel, before, after in change.files:
        known = hits.get(rel)
        if not known or before is None or after is None:
            continue
        wrote = [n for _, _, j1, j2 in changes(before.splitlines(), after.splitlines()) for n in range(j1 + 1, j2 + 1) if n in known]
        rows += [f"{rel}:{n} ran {times(known[n])}" for n in wrote]
    if not rows:
        return ""
    more = f"; {len(rows) - most} more lines" if len(rows) > most else ""
    return f"[harness] Changed lines in the failing tests: {'; '.join(rows[:most])}{more}."


def also_tested(trial: Trial, result: Result) -> str:
    """A combination that did better than the files as they are, and was not written to them."""
    what = [f"without the change to {describe(p)}" for p in (*trial.left_out, *trial.dropped)]
    what += [f"with the earlier change to {describe(p)}" for p in trial.used]
    return f"[harness] Also tested: the same files {' and '.join(what)}: {count(result)}. The files were not changed."


def differences(without: Result, with_it: Result) -> str:
    """What a change that was taken out did: tests that only fail with it or without it, and logged values."""
    new = [short(name) for name, _ in with_it.failures if name not in without.names]
    gone = [short(name) for name, _ in without.failures if name not in with_it.names]
    rows = [f"fails only with it: {', '.join(new[:4])}"] if new else []
    rows += [f"passes only with it: {', '.join(gone[:4])}"] if gone else []
    return "; ".join(rows + _values(without, with_it))


def effect(before: Result, after: Result) -> str:
    """"EnemyRespectsCooldown: Enemy.attackCooldown 0 -> 1"."""
    return "; ".join(_values(before, after)) or "the failure message changed"


def _values(before: Result, after: Result) -> list[str]:
    return [f"{short(test)}: {key} {old} -> {new}" for test, key, old, new in log_changes(before, after)[:3]]


def returned(change: Patch | None = None) -> str:
    shown = places(change) if change else ""
    return (
        f"[harness] {BROKEN_LIMIT} edits in a row left the project not compiling. Files restored to the last version that compiles. "
        + (shown or "Read the file again before you edit it.")
    )


def compile_state(errors: tuple[str, ...], edit: ScriptEdit | None, step: int) -> str:
    """One line for a turn on code that does not compile: "GameSimulation.cs(182,9): CS0106"."""
    found = [_ERROR.search(error) for error in errors]
    where = "; ".join(f"{m['file']}({m['at']}): {m['code']}" for m in found[:3] if m)
    since = f" since the edit of {edit.path.rsplit('/', 1)[-1]} {ago(step - edit.step)}" if edit else ""
    return f"[harness] Compile: failing{since}.{f' {where}.' if where else ''}"


def braces(edit: ScriptEdit) -> str:
    return f"    Last edit (lines {edit.lines}): `{{` {edit.opened:+d}, `}}` {edit.closed:+d}."


def unchanged(result: Result) -> str:
    return f"[harness] The files are the same as in the last test run, so the result is the same: {count(result)}."


def outcome(tried: Tried) -> str:
    if tried.kind == BROKEN:
        error = tried.after.errors[0].split("error ", 1)[-1] if tried.after.errors else "compile error"
        return f"it did not compile ({error[:140]})"
    if tried.kind == MOVED:
        return f"same tests failed; logged values: {effect(tried.before, tried.after)}"
    if tried.kind == SAME:
        return "no test result or logged value changed"
    if tried.kind == DROPPED:
        return "more tests passed without it; removed"
    return "more or other tests failed"


def notebook(kept: Patch, ledger: Ledger) -> str:
    """For a new chat, which knows nothing of the earlier ones: only the changes that are still in
    the files, with what was measured for them. Discarded tries are left out so they do not anchor
    the next chat."""
    lines = []
    if kept:
        lines.append(f"Changes kept ({count(ledger.origin_result)} before, {count(ledger.best_result)} now):")
        files = by_file(kept)
        lines += [f"- {in_words(patch)}" for patch in files[:MAX_KEPT]]
        if len(files) > MAX_KEPT:
            lines.append(f"- {len(files) - MAX_KEPT} more files")
    halves = ledger.halves()
    if halves:
        covered: set[str] = set()
        rows: list[str] = []
        for entry in sorted(reversed(halves), key=lambda e: len(e.change.files), reverse=True):
            parts = {in_words(p) for p in by_file(entry.change)}
            if parts <= covered:
                continue
            covered |= parts
            rows.append(f"- {in_words(entry.change)}. Result: {outcome(entry)}.")
        rows.reverse()
        lines.append("Changes in the files, no additional test passed:")
        lines += rows[-MAX_KEPT:]
    return "\n".join(lines)


def next_round(kept: Patch, aside: list[Patch], first: Result, best: Result) -> str:
    """For a new chat: what is already repaired, and what was tried. Measured, no advice."""
    lines = []
    if kept:
        lines.append(f"Changes kept ({count(first)} before, {count(best)} now): {describe(kept)}.")
    if aside:
        tried = "; ".join(describe(p) for p in aside)
        lines.append(f"Changes tested earlier, not in the files, queued for a retest with later edits: {tried}.")
    return "\n".join(lines)


# Sentences of modules that v3-v7 use too. Their text stays as it was for those arms.
_SHARED = (
    (" (where a fault would be)", ""),
    ("; changing them would make them differ", ""),
    (" If they should not have changed, set them back one by one.", ""),
    ("Edit the place you mean with an old_string that occurs once (include the lines around it).", CHOOSE),
    ("Read with offset and limit, or grep, for the part you need.", "Read with offset and limit, or Search, for the part you need."),
)
_READY_EDIT = re.compile(r"\n    To change only this place: [^\n]*")


def technical(text: str) -> str:
    """A tool result without the advice and the ready-made edits of those modules."""
    if "[harness]" not in text:
        return text
    for old, new in _SHARED:
        text = text.replace(old, new)
    return _READY_EDIT.sub("", text)
