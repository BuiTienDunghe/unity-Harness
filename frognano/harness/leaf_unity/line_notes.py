"""unity.line_runs (v7): what the recorded line counts say, shown where the model looks.

frognano/unity/line_runs.py makes the Editor write how often each line of the game's scripts ran in
each visible test. After a failing run of the whole mode this module adds the counts of the failing
tests up and states them in two places:

- under the failing run: the methods of the likeliest scripts most of which never ran, with the
  condition that kept them from it, and the lines that set a game clock that stood still;
- on a Read of a script: the same two lines of each of those methods.

They are observations of the run, not findings: a guard that is never true can be right. The notes
say so in the way they are worded, name no cause, and know no game. When a script has changed since
the run, only lines that are still the same are marked.
"""

from __future__ import annotations

import difflib
import json
import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

MARK = "[harness]"
HEADER = (
    "What ran during the failing tests, recorded line by line. Look here first: open each of these lines and decide "
    "whether the condition or value is right for what the method has to do."
)
# Later runs of an attempt, and the first run of a later attempt, when a condition named before was never changed: small
# models read the section, then edit something else again and again (seen on c-gen-awake: eleven edits in two attempts,
# none on the one line it named).
HEADER_AGAIN = (
    "The failing tests still stop at the same place, and {who} never changed `{line}`. Do this next, before any other edit: "
    "read that whole method, say in one sentence what it has to do, and correct that line, or say why it is right as it is."
)
# `if ( x != null )` around a block is how optional things are written; false every time is then no reason to insist.
_OPTIONAL = re.compile(r"^\s*(?:else\s+)?if\s*\(\s*[\w.]+\s*!=\s*null\s*\)\s*\{?\s*$")
MAX_FILES = 8
# Played frames in a row with the game clock at 0, up to the end of a test, that count as stopped.
STOPPED_FRAMES = 5
_CLOCK = re.compile(r"\bTime\s*\.\s*timeScale\s*=(?!=)")
MAX_ROWS = 3
MAX_EVERYWHERE = 2
_ROW = re.compile(r"^(\d+)\. (.*)$")
_IF = re.compile(r"^\s*(?:\}\s*)?(?:else\s+)?if\s*\(")
_BRACES = re.compile(r"^[\s{}();]*(?:else)?[\s{}();]*$")
_COMPILER = re.compile(r"<(\w+)>")


@dataclass
class Method:
    file: str
    name: str  # Class.Method as the source names it
    hits: dict[int, int] = field(default_factory=dict)  # line -> times it ran in the failing tests
    passing: dict[int, int] = field(default_factory=dict)  # the same in the passing tests

    @property
    def first(self) -> int:
        return min(self.hits)

    @property
    def calls(self) -> int:
        return self.hits[self.first]

    @property
    def ran(self) -> bool:
        return any(self.hits.values())


def source_name(full: str) -> str:
    """`Game.Player+<Die>d__4.MoveNext` -> `Player.Die`; `Game.Player.Jump` -> `Player.Jump`."""
    constructor = full.endswith((".ctor", ".cctor"))
    kind, _, method = full.rpartition("." if not constructor else "..")
    outer, *inner = kind.split("+")
    owner = outer.rsplit(".", 1)[-1]
    for part in [*inner, method]:
        found = _COMPILER.search(part)
        if found:
            return f"{owner}.{found.group(1)}"
    return f"{'.'.join([owner, *inner])}.{owner if constructor else method}"


@dataclass
class Run:
    methods: list[Method]
    failed: int
    passed: int
    stopped: int  # failing tests that ended with Time.timeScale at 0


def load(path: Path) -> Run | None:
    """What the Editor recorded of the last run; None without a record or a failing test."""
    try:
        rows = [json.loads(row) for row in path.read_text(encoding="utf-8").splitlines() if row.strip()]
    except (OSError, ValueError):
        return None
    tests = [row for row in rows if "methods" in row]
    failed = [row for row in tests if not row.get("passed")]
    if not failed:
        return None
    table: dict[tuple[str, str], Method] = {}
    for row in tests:
        for file, full, flat in row["methods"]:
            method = table.setdefault((file, full), Method(file, source_name(full)))
            counts = method.passing if row.get("passed") else method.hits
            seen: dict[int, int] = {}
            for line, hits in zip(flat[::2], flat[1::2]):
                seen[line] = max(seen.get(line, 0), hits)
            for line, hits in seen.items():
                counts[line] = counts.get(line, 0) + hits
    return Run(
        [m for m in table.values() if m.hits],
        len(failed),
        len(tests) - len(failed),
        sum(int(row.get("stoppedAtEnd") or 0) >= STOPPED_FRAMES for row in failed),
    )


def _skipped(method: Method, source: list[str]) -> list[tuple[int, int]]:
    """Stretches of a method that did run whose lines never did (lines with braces only left out)."""
    spans: list[tuple[int, int]] = []
    start = last = None
    for line in sorted(method.hits):
        text = source[line - 1] if 0 < line <= len(source) else ""
        if method.hits[line]:
            if start is not None:
                spans.append((start, last or start))
            start = last = None
        elif not _BRACES.match(text):
            start = start or line
            last = line
    if start is not None:
        spans.append((start, last or start))
    return spans


def _branch(method: Method, line: int, source: list[str]) -> int | None:
    """How often the block of the `if` on `line` ran; None when it cannot be told."""
    text = source[line - 1]
    if not _IF.match(text) or text.count("(") != text.count(")"):
        return None
    if text.rstrip().endswith("{"):
        inside = [n for n in sorted(method.hits) if n > line]
        return method.hits[inside[0]] if inside and inside[0] == line + 1 else None
    if text.rstrip().endswith(")"):
        return method.hits.get(line + 1)
    return None


_EXIT = re.compile(r"^\s*(?:return|yield break|throw)\b")
# Statements that never ran: after a `return` taken every time, and in the block of an `if` that was
# never true (a guard with a short block is ordinary code, so that needs more of them).
# A branch on what the player presses says nothing: a test presses only what it needs.
_INPUT = re.compile(r"\b(?:Input|InputManager)\s*\.|\bGet(?:Button|Key|MouseButton|Touch)")
MIN_AFTER_EXIT = 2
MIN_IN_BLOCK = 5


def _guard(method: Method, exit_line: int, source: list[str]) -> int | None:
    """The `if` whose block holds the exit on `exit_line`, when it was true every time."""
    for line in range(exit_line - 1, max(exit_line - 6, 0), -1):
        if line in method.hits and _IF.match(source[line - 1]):
            inside = _branch(method, line, source)
            return line if inside is not None and inside >= method.hits[line] else None
    return None


def cut_short(method: Method, source: list[str]) -> dict[str, Any] | None:
    """What kept most of a method that did run from ever running, or None."""
    if not method.calls or len(method.hits) < 4:
        return None

    def statements(first: int, last: int) -> list[int]:
        return [n for n in sorted(method.hits) if first <= n <= last and not _BRACES.match(source[n - 1])]

    spans = [span for span in _skipped(method, source) if span[1] <= len(source)]
    if spans:
        first, last = spans[-1]
        later = statements(last + 1, max(method.hits))
        before = [n for n in statements(1, first - 1) if method.hits[n]]
        if not later and before and _EXIT.match(source[before[-1] - 1]) and len(statements(first, last)) >= MIN_AFTER_EXIT:
            return {"kind": "exit", "line": before[-1], "guard": _guard(method, before[-1], source),
                    "first": first, "last": last, "size": len(statements(first, last))}
    best = None
    for first, last in spans:
        lines = statements(first, last)
        above = [n for n in statements(1, first - 1) if method.hits[n]]
        if len(lines) < MIN_IN_BLOCK or not above or _INPUT.search(source[above[-1] - 1] + source[lines[0] - 1]) or not _IF.match(source[above[-1] - 1]):
            continue
        if _branch(method, above[-1], source) == 0 and (best is None or len(lines) > best["size"]):
            best = {"kind": "block", "line": above[-1], "guard": above[-1], "first": first, "last": last, "size": len(lines)}
    return best


class LineNotes:
    def __init__(self, project: Path, record: Path) -> None:
        self.project = Path(project)
        self.record = Path(record)
        self.by_file: dict[str, list[Method]] = {}
        self.source: dict[str, list[str]] = {}
        self.marks: dict[str, dict[int, str]] = {}
        self.named: set[str] = set()  # conditions a section of this attempt has named
        self.changed: set[str] = set()  # lines the agent has changed in this attempt
        self.places: list[tuple[str, int, str, str]] = []  # of the last section: file, line, method, text
        self.earlier: list[str] | None = None  # what given-up attempts changed (attempt_notes.py)
        self.failed = self.passed = self.stopped = 0
        self.stats: dict[str, int] = {"runs": 0, "sections": 0, "reads": 0, "lines": 0}

    def _text(self, file: str) -> list[str]:
        try:
            return (self.project / file).read_text(encoding="utf-8-sig", errors="replace").splitlines()
        except OSError:
            return []

    def take(self) -> bool:
        """Read the record of the run that just ended (a failing run of the whole mode)."""
        loaded = load(self.record)
        if loaded is None:
            return False
        methods, self.failed, self.passed, self.stopped = loaded.methods, loaded.failed, loaded.passed, loaded.stopped
        self.marks = {}
        self.by_file = defaultdict(list)
        for method in methods:
            self.by_file[method.file].append(method)
        self.source = {file: self._text(file) for file in self.by_file}
        self.stats["runs"] += 1
        return True

    def clear(self) -> None:
        self.by_file, self.source, self.marks, self.places = {}, {}, {}, []

    # --- on a Read ---------------------------------------------------------------

    def _mark(self, file: str, method: Method, cut: dict[str, Any]) -> None:
        """The two lines of a script that the section under the run is about, for a Read of it."""
        marks = self.marks.setdefault(file, {})
        count = method.hits[cut["line"]]
        if cut["guard"]:
            state = "true" if cut["kind"] == "exit" else "false"
            marks[cut["guard"]] = f"{state} every time in the failing tests ({count} of {count})"
        span = f"line {cut['first']}" if cut["first"] == cut["last"] else f"lines {cut['first']}-{cut['last']}"
        marks[cut["first"]] = f"{span} never ran in the failing tests; the method ran {method.calls} times"

    def annotate(self, file: str, observation: str) -> str:
        """A Read's numbered lines with the notes of the last failing run."""
        notes = self.marks.get(file)
        if not notes:
            return observation
        old, now = self.source.get(file) or [], self._text(file)
        moved = {n: n for n in notes}
        if old != now:
            moved = {}
            for a, b, size in difflib.SequenceMatcher(None, old, now, autojunk=False).get_matching_blocks():
                moved.update({a + k + 1: b + k + 1 for k in range(size)})
        at = {moved[n]: text for n, text in notes.items() if n in moved}
        rows, marked = observation.split("\n"), 0
        for index, row in enumerate(rows):
            found = _ROW.match(row)
            note = at.get(int(found.group(1))) if found else None
            if note:
                rows[index] = f"{row.rstrip()}  // {MARK} {note}"
                marked += 1
        if not marked:
            return observation
        self.stats["reads"] += 1
        self.stats["lines"] += marked
        return "\n".join(rows)

    # --- under a failing run -----------------------------------------------------

    def saw_edit(self, before: str, after: str) -> None:
        """The lines of a script that a change of the agent's replaced."""
        kept = {" ".join(row.split()) for row in after.splitlines()}
        self.changed |= {" ".join(row.split()) for row in before.splitlines()} - kept

    def open_place(self) -> str | None:
        """The first condition a section named that the agent has not changed (idle_note.py)."""
        for file, number, name, line in self.places:
            if line not in self.changed:
                return f"`{line[:140]}` ({name}, {file}:{number})"
        return None

    def _header(self, rows: list[tuple]) -> str:
        """Plain at first; insisting once a named condition was passed over."""
        header = HEADER
        self.places = []
        for file, method, cut, source in rows:
            raw = source[(cut["guard"] or cut["line"]) - 1]
            line = " ".join(raw.split())
            again = line in self.named and line not in self.changed
            before = self.earlier is not None and not any(line in old or old in line for old in self.earlier)
            if header is HEADER and line not in self.changed and (again or before) and not _OPTIONAL.match(raw):
                header = HEADER_AGAIN.format(who="your edits have" if again else "the earlier attempts", line=line[:140])
                self.stats["insisted"] = self.stats.get("insisted", 0) + 1
            self.named.add(line)
            if not _OPTIONAL.match(raw):
                self.places.append((file, cut["guard"] or cut["line"], method.name, line))
        return header

    def section(self, order: list[str]) -> str:
        """Methods of the likeliest scripts (`order`, best first) most of which never ran."""
        rows = self._nowhere()
        known = {(row[0], row[1].name) for row in rows}
        for file in order[:MAX_FILES]:
            source = self.source.get(file) or []
            found = [(method, cut_short(method, source)) for method in self.by_file.get(file, [])]
            for method, cut in sorted((x for x in found if x[1]), key=lambda x: -x[1]["size"]):
                if self.passed > self.failed and method.passing.get(method.first) and not method.passing.get(cut["first"]):
                    continue  # most tests pass, and there it is skipped in the same way
                if (file, method.name) in known:
                    continue
                rows.append((file, method, cut, source))
        self.marks = {}
        for file, method, cut, _ in rows[:MAX_ROWS]:
            self._mark(file, method, cut)
        said = [*self._clock(), *(self._row(*row) for row in rows[:MAX_ROWS])]
        if not said:
            self.places = []
            return ""
        self.stats["sections"] += 1
        return "\n".join([self._header(rows[:MAX_ROWS]), *said])

    def _nowhere(self) -> list[tuple]:
        """Methods of any script that every test, passing or not, leaves at the same exit: what follows never runs.

        A condition that skips a block is ordinary; an exit taken by every call of every test is not: in the records of
        twelve faults of one game it was the faulty line each time it occurred (3 of 3), and it never occurred without one."""
        if not self.passed:
            return []
        rows = []
        for file, methods in self.by_file.items():
            source = self.source.get(file) or []
            for method in methods:
                cut = cut_short(method, source)
                if cut and cut["kind"] == "exit" and cut["guard"] and method.passing.get(method.first) and not any(
                    method.passing.get(line) for line in range(cut["first"], cut["last"] + 1)
                ):
                    rows.append((file, method, {**cut, "everywhere": True}, source))
        self.stats["everywhere"] = self.stats.get("everywhere", 0) + bool(rows)
        return sorted(rows, key=lambda row: -row[2]["size"])[:MAX_EVERYWHERE]

    def _clock(self) -> list[str]:
        """The game clock stood still when the failing tests ended, and the lines that set it."""
        if not self.stopped or self.stopped * 2 < self.failed:
            return []
        places = []
        for file, methods in sorted(self.by_file.items()):
            source = self.source.get(file) or []
            for method in methods:
                for line, count in sorted(method.hits.items()):
                    if count and line <= len(source) and _CLOCK.search(source[line - 1]):
                        places.append(
                            f"{method.name} ({file}:{line}) `{' '.join(source[line - 1].split())[:80]}`, ran {count} time{'s' if count != 1 else ''}"
                        )
        if not places:
            return []
        self.stats["clock"] = self.stats.get("clock", 0) + 1
        return [
            f"- Time.timeScale was 0 (no movement, no physics) at the end of {self.stopped} of the {self.failed} failing tests. "
            f"Lines that set it and ran: {'; '.join(places[:4])}."
        ]

    @staticmethod
    def _row(file: str, method: Method, cut: dict[str, Any], source: list[str]) -> str:
        def quoted(line: int) -> str:
            return f"`{' '.join(source[line - 1].split())[:120]}`"

        times = "the one time" if method.calls == 1 else f"all {method.calls} times"
        head = f"- {method.name} ({file}:{method.first}) ran {method.calls} time{'s' if method.calls != 1 else ''}. "
        rest = f"line {cut['first']} never ran" if cut["first"] == cut["last"] else f"lines {cut['first']}-{cut['last']} never ran"
        rest += f" (they start with {quoted(cut['first'])})"
        if cut["kind"] == "exit":
            cause = f"It was left at line {cut['line']} {quoted(cut['line'])} {times}"
            if cut["guard"]:
                cause += f", because line {cut['guard']} {quoted(cut['guard'])} was true {times}"
            also = " In the passing tests it is the same." if cut.get("everywhere") else ""
            return f"{head}{cause}; {rest}.{also}"
        checks = method.hits[cut["line"]]
        seen = "the one time" if checks == 1 else f"all {checks} times"
        return f"{head}Line {cut['line']} {quoted(cut['line'])} was false {seen} it was checked; {rest}."
