"""unity.undo_refuted: edits that a failing test run has just refuted do not stay in the project.

A small model that guesses wrong keeps its wrong edit, builds on it and never comes back to the original text. After a full
test run that still fails, this compares the run with the previous full run of the same mode (the run before the first turn
counts) and the files with their state at that run:

- the same tests fail with the same expected and actual values: the edits in between changed nothing the tests can see. The
  files go back to their content at that earlier run, and the result says so. Only when nothing else was changed before:
  on top of an earlier edit, a correct change can look useless because that edit hides it, so everything stays.
- more tests fail than before, and at least two files changed: one good edit may be hidden by a bad one. The changed files are
  put back one at a time (C# first, at most MAX_PROBES) and the tests run again; when that turns every test green the file
  stays original, otherwise the agent's text returns.
- anything else (fewer failures, other values): nothing is touched.

An edit the agent makes again after it was undone is left alone. A run after which files were created or deleted is not used,
nor is a compile error, a busy Editor or a run of selected tests. Only the project's own earlier text is ever written back; no
words, names or values of a game are used.
"""

from __future__ import annotations

import difflib
import hashlib
import logging
import re
import time
from collections.abc import Callable, Iterable
from pathlib import Path

from frognano.harness.leaf_unity.green_minimality import (
    MAX_FILE_BYTES,
    MAX_TOTAL_BYTES,
    MIN_PROBE_SEC,
    MIN_REMAINING_SEC,
    RESERVE_SEC,
    GreenMinimality,
)

logger = logging.getLogger(__name__)

MIN_TURNS = 4  # turns left after this one: read again, edit, test, finish
MAX_PROBES = 2
PROBE_BUDGET_SEC = 240.0
SHOWN_FILES, SHOWN_LINES = 2, 10  # unity.undo_shows_lines
_LINE = re.compile(r"^\s*(?:violated|expected|actual)\s*:", re.I)


def signature(failures: Iterable[tuple[str, str]]) -> tuple[tuple[str, str], ...]:
    """What a run says: each failing test with its message, without frame numbers and observed state."""
    out = []
    for name, message in failures:
        text = message.replace("\r\n", "\n")
        found = re.search(r'"violated":"((?:[^"\\]|\\.)*)","expected":"((?:[^"\\]|\\.)*)","actual":"((?:[^"\\]|\\.)*)"', text)
        if found:
            said = "\n".join(found.groups())
        else:
            lines = text.split("\n")
            kept = [line.strip() for line in lines if _LINE.match(line)]
            said = "\n".join(kept) if kept else text.strip()[:600]
        out.append((name, said))
    return tuple(sorted(out))


def _changed_lines(before: bytes, after: bytes) -> str:
    """Line numbers of the undone text, as it was before the undo: "35-37, 45"."""
    old = before.decode("utf-8", "replace").splitlines()
    new = after.decode("utf-8", "replace").splitlines()
    if len(old) + len(new) > 20000:
        return ""  # a large asset: not worth the time
    spans = []
    for tag, _, _, start, end in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if tag != "equal":
            spans.append(f"{start + 1}-{end}" if end - start > 1 else f"{start + 1}")
    return ", ".join(spans[:4])


def now_lines(files: dict[str, tuple[bytes, bytes]]) -> str:
    """unity.undo_shows_lines: path -> (current restored text, undone text). Shows the restored lines
    so the agent does not keep calling Edit with text that was just reverted."""
    out = []
    for rel, (now, undone) in sorted(files.items())[:SHOWN_FILES]:
        here, gone = (data.decode("utf-8-sig", "replace").splitlines() for data in (now, undone))
        if len(here) + len(gone) > 20000:
            continue
        spans: list[list[int]] = []
        for tag, a, b, _, _ in difflib.SequenceMatcher(None, here, gone, autojunk=False).get_opcodes():
            if tag != "equal":
                first, last = max(a - 1, 0), min(b + 1, len(here))
                if spans and first <= spans[-1][1]:
                    spans[-1][1] = last
                else:
                    spans.append([first, last])
        rows = [i for first, last in spans for i in range(first, last)]
        if rows:
            more = "\n..." if len(rows) > SHOWN_LINES else ""
            out.append(
                f"\n{rel} has these lines now:\n"
                + "\n".join(f"{i + 1}. {here[i][:200]}" for i in rows[:SHOWN_LINES])
                + more
            )
    return "".join(out)


def refuted_note(undone: dict[str, str], *, neutral: bool = False) -> str:
    listed = " and ".join(
        f"{rel} (lines {lines})" if lines else rel for rel, lines in sorted(undone.items())
    )
    many = len(undone) > 1
    if neutral:
        return (
            f"[harness] Your last changes to {listed} did not change any visible test result on their own. The harness "
            f"put {'these files' if many else 'the file'} back to the text before those changes; do not repeat the exact "
            f"same edit alone. The place may still be right with a different value or together with a second fix. "
            f"Read {'them' if many else 'it'} again before editing, or check another place involved in the failing test."
        )
    return (
        f"[harness] Your last changes to {listed} did not change any test result, so they do not fix the bug. The harness "
        f"put {'these files' if many else 'the file'} back to the text before those changes; Read "
        f"{'them' if many else 'it'} again before editing. Do not make the same change again: compare the other lines of "
        "the code involved with what the failing test expects, or look at a place you have not opened yet."
    )


def green_again_note(files: list[str]) -> str:
    """unity.clear_notes: all that is said when the harness has taken back what broke the tests and every visible test
    passes. The failures of the run before that are of a state that no longer exists; a model that still saw them went on
    looking for their cause (c-gen-awake, step 6)."""
    listed, many = " and ".join(files), len(files) > 1
    return (
        f"[harness] The result above is out of date: your changes to {listed} caused it, and the harness has taken "
        f"{'them' if many else 'it'} back. It then ran the tests again: every visible test passes. {listed} "
        f"{'are' if many else 'is'} at the earlier text now; do not change {'them' if many else 'it'} again. Your other changes "
        "are kept, and they are the fix. Run the tests once to confirm, then finish."
    )


def rescued_note(rel: str) -> str:
    return (
        f"[harness] This run is worse than the one before. The harness ran the tests again without your changes to {rel}: "
        f"every visible test passes. {rel} stays at its earlier text (Read it again before editing it); your other changes "
        "are kept."
    )


class RefutedEdits:
    def __init__(
        self,
        project: Path,
        probe: Callable[[str, float], bool],
        resync: Callable[..., None],
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.project = Path(project)
        # Which files count, and writing a file back with retries, are the same as there.
        self._files = GreenMinimality(project, probe, resync)
        self.probe = probe
        self.resync = resync
        self.clock = clock
        self.green_file: str | None = None  # taken back after the last run, and every visible test passes since
        self.deadline: float | None = None
        self.touched = False
        self.show_lines = False  # unity.undo_shows_lines
        self.neutral = False  # unity.neutral_undo_note
        # mode -> (signature, files) of the last full run that was read
        self.last: dict[str, tuple[tuple[tuple[str, str], ...], dict[str, bytes]]] = {}
        self.origin: dict[str, bytes] | None = None  # the files at the first run
        self._undone: set[tuple[str, str]] = set()  # (file, hash of the text that was undone)
        self.probes = 0
        self.stats: dict[str, object] = {
            "undone_runs": 0,
            "undone_files": [],
            "probes": 0,
            "rescued": [],
            "kept_again": 0,
            "kept_masked": 0,
            "errors": 0,
        }

    def _read(self) -> dict[str, bytes] | None:
        out: dict[str, bytes] = {}
        total = 0
        for rel, path in self._files._files().items():
            try:
                if path.stat().st_size > MAX_FILE_BYTES:
                    continue
                out[rel] = path.read_bytes()
            except OSError:
                return None
            total += len(out[rel])
            if total > MAX_TOTAL_BYTES:
                return None
        return out

    def after_run(
        self, mode: str, failures: list[tuple[str, str]], turns_left: int | None = None
    ) -> str:
        """Called with every full run whose result could be read. The note for the agent, or ""."""
        self.touched, self.green_file = False, None
        now = self._read()
        if now is None:
            self.last.pop(mode, None)
            return ""
        if self.origin is None:
            self.origin = now
        said = signature(failures)
        previous = self.last.get(mode)
        self.last[mode] = (said, now)
        if previous is None or not failures:
            return ""
        before_said, before = previous
        changed = {rel for rel, data in now.items() if before.get(rel) not in (None, data)}
        if not changed or set(now) != set(before):
            return ""
        if turns_left is not None and turns_left < MIN_TURNS:
            return ""
        if said == before_said:
            if before != self.origin:
                self.stats["kept_masked"] = int(self.stats["kept_masked"]) + 1  # type: ignore[call-overload]
                return ""
            return self._undo(mode, said, sorted(changed), before, now)
        if len(failures) > len(before_said) and len(changed) > 1:
            return self._rescue(mode, sorted(changed), before, now)
        return ""

    def _undo(
        self,
        mode: str,
        said: tuple[tuple[str, str], ...],
        changed: list[str],
        before: dict[str, bytes],
        now: dict[str, bytes],
    ) -> str:
        marks = {rel: (rel, hashlib.sha256(now[rel]).hexdigest()) for rel in changed}
        again = [rel for rel in changed if marks[rel] in self._undone]
        if again:
            # The agent made the same change on purpose: it stays.
            self.stats["kept_again"] = int(self.stats["kept_again"]) + 1  # type: ignore[call-overload]
            return ""
        undone: dict[str, str] = {}
        self.touched = True
        for rel in changed:
            if not self._files._put_back(self.project / rel, before[rel]):
                for other in undone:  # all or nothing
                    self._files._put_back(self.project / other, now[other])
                self._files._put_back(self.project / rel, now[rel])
                self.stats["errors"] = int(self.stats["errors"]) + 1  # type: ignore[call-overload]
                return ""
            undone[rel] = _changed_lines(before[rel], now[rel])
        self._undone.update(marks.values())
        self.last[mode] = (said, before)
        self.stats["undone_runs"] = int(self.stats["undone_runs"]) + 1  # type: ignore[call-overload]
        self.stats["undone_files"] = [*self.stats["undone_files"], *undone]  # type: ignore[misc]
        shown = now_lines({rel: (before[rel], now[rel]) for rel in undone}) if self.show_lines else ""
        return refuted_note(undone, neutral=self.neutral) + shown

    def _rescue(
        self, mode: str, changed: list[str], before: dict[str, bytes], now: dict[str, bytes]
    ) -> str:
        budget = PROBE_BUDGET_SEC
        if self.deadline is not None:
            remaining = self.deadline - self.clock()
            if remaining < MIN_REMAINING_SEC:
                return ""
            budget = min(budget, remaining - RESERVE_SEC)
        stop_at = self.clock() + budget
        for rel in sorted(changed, key=lambda r: (not r.lower().endswith(".cs"), r)):
            if self.probes >= MAX_PROBES or stop_at - self.clock() < MIN_PROBE_SEC:
                break
            self.probes += 1
            self.stats["probes"] = self.probes
            self.touched = True
            path = self.project / rel
            green = False
            try:
                since = int(time.time() * 1000) - 50
                path.write_bytes(before[rel])
                if rel.lower().endswith(".cs"):
                    self.resync(stop_at, compiled_since_ms=since)
                else:
                    self.resync(stop_at)
                green = bool(self.probe(mode, stop_at))
            except Exception:  # noqa: BLE001 - no answer: the agent's text returns
                self.stats["errors"] = int(self.stats["errors"]) + 1  # type: ignore[call-overload]
                logger.warning("undo_refuted: probe of %s failed", rel, exc_info=True)
                self._files._put_back(path, now[rel])
                break
            if green:
                self.green_file = rel
                self.last[mode] = ((), {**now, rel: before[rel]})
                self.stats["rescued"] = [*self.stats["rescued"], rel]  # type: ignore[misc]
                return rescued_note(rel)
            if not self._files._put_back(path, now[rel]):
                break
        return ""
