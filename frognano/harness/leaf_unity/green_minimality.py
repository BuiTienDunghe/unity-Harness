"""v61 (unity.green_minimality): changes that the green visible tests do not need.

The v6 held-out run left earlier C# hacks in place after the real fix; the visible tests went
green, the pass note said "finish", and the hidden suite failed. With the flag on, a full run in
which every visible test passes, after an earlier failing full run of the same mode, with at
least two pre-existing files changed since the episode's start, is followed (on the host
workspace, no new tool) by extra runs of the same mode with changed files put back to their
original text, cumulatively: the files are tried in order (C# first, at most three); a file whose
original text keeps the tests green stays original while the next one is tried on top, and a file
that turns them red gets the agent's text back at once. The last changed file is never tried, so
the agent's work is never undone entirely, and every state the probing ends in has been run green.

With `revert` (unity.green_minimality_revert) the files found unneeded stay restored to their
original bytes and the note says so; without it every file gets the agent's bytes back and the note
asks the agent to undo them. Any error (a refresh or scene reload that fails, a test run that is
lost or runs out of time, a file that cannot be written) stops the probing, puts every file back as
the agent left it and gives no note.

The originals are a snapshot of the text files under Assets/ (not Assets/Tests) taken after the
pretest, so Edit, Write, Bash and manage_* changes are all seen. Only files that existed at the
start and still exist are ever rewritten; created and deleted files are never touched (.meta
files and guids are left alone).
"""

from __future__ import annotations

import logging
import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

TEXT_SUFFIXES = frozenset(
    {
        ".cs",
        ".prefab",
        ".unity",
        ".asset",
        ".anim",
        ".mat",
        ".controller",
        ".overridecontroller",
        ".shader",
        ".cginc",
        ".asmdef",
        ".json",
        ".txt",
        ".physicsmaterial2d",
        ".physicmaterial",
    }
)
MAX_FILE_BYTES = 8_000_000
MAX_TOTAL_BYTES = 200_000_000
MAX_FILES = 3
# Two changed pre-existing files at least (one of them always stays as the agent left it).
MIN_CHANGED = 2
# Time: no check with less than MIN_REMAINING_SEC left in the episode; the probing may use
# min(BUDGET_SEC, remaining - RESERVE_SEC), and each probe needs MIN_PROBE_SEC of that left.
BUDGET_SEC = 300.0
MIN_REMAINING_SEC = 240.0
RESERVE_SEC = 180.0
MIN_PROBE_SEC = 60.0
# Turns left after the current one: auto-revert needs one (to finish), note-only four (undo,
# test, finish).
MIN_TURNS_REVERT = 1
MIN_TURNS_NOTE = 4
# The first check plus one re-check (revert mode) or one repeat of the note (note-only).
MAX_CHECKS = 2
PUT_BACK_TRIES = 10


@dataclass(frozen=True)
class Verdict:
    """Files whose changes the green run does not need; `restored`: the harness put their
    original bytes back (revert mode), else the agent is asked to undo them."""

    files: tuple[str, ...]
    restored: bool


def _listed(files: list[str] | tuple[str, ...]) -> str:
    files = list(files)
    if len(files) <= 2:
        return " and ".join(files)
    return ", ".join(files[:-1]) + f" and {files[-1]}"


def revert_note(files: list[str] | tuple[str, ...]) -> str:
    """Revert mode: the harness restored `files` (project-relative Assets/... paths)."""
    if len(files) == 1:
        return (
            f"[harness] The visible tests also pass without your changes to {files[0]}, so the "
            "harness restored that file to its original content (your edits there are gone; "
            "Read it again before editing it). Do not re-apply them."
        )
    return (
        f"[harness] The visible tests also pass without your changes to {_listed(files)}, so "
        "the harness restored those files to their original content (your edits there are "
        "gone; Read them again before editing them). Do not re-apply them."
    )


def note_for(files: list[str] | tuple[str, ...]) -> str:
    """Note-only mode: the agent should undo the changes to `files` (Assets/... paths)."""
    if len(files) == 1:
        return (
            f"[harness] The visible tests also pass without your changes to {files[0]}. "
            f"Those changes are not needed: undo them (restore the original {files[0]}) "
            "before you finish."
        )
    return (
        "[harness] The visible tests also pass without your changes to these files (all of "
        f"them undone together): {', '.join(files)}. Those changes are not needed: undo them "
        "(restore the original files) before you finish."
    )


class GreenMinimality:
    def __init__(
        self,
        project: Path,
        probe: Callable[[str, float], bool],
        resync: Callable[..., None],
        *,
        revert: bool = False,
        max_files: int = MAX_FILES,
        budget_sec: float = BUDGET_SEC,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.project = Path(project)
        self.root = self.project / "Assets"
        # probe(mode, stop_at): True when the whole mode ran and every visible test passed;
        # False when it ran red (or could not start); raises when the outcome is unknown.
        self.probe = probe
        # resync(stop_at[, compiled_since_ms=]): make the Editor import the files as they are
        # now (for a C# file: a script compile must finish after that wall-clock time); raises
        # on failure.
        self.resync = resync
        self.revert = bool(revert)
        self.max_files = max_files
        self.budget_sec = budget_sec
        self.clock = clock
        self.sleep = sleep
        # The episode's end on `clock` (set by the extension from max_total_time_sec), or None.
        self.deadline: float | None = None
        self.originals: dict[str, bytes] | None = None
        self.done = False  # the first check has been used
        self.checks = 0
        # Revert mode: files the harness restored, and those re-checked once already.
        self.restored: list[str] = []
        self._rechecked: set[str] = set()
        # Note-only mode: the flagged files and the agent's bytes at the check.
        self.flagged: dict[str, bytes] = {}
        # True when the last check() wrote to the workspace (the Editor must sync again).
        self.touched = False
        self.stats: dict[str, object] = {
            "checked": False,
            "checks": 0,
            "changed_files": 0,
            "probes": 0,
            "unneeded": [],
            "restored": [],
            "repeats": 0,
            "errors": 0,
            "skipped": None,
            "stopped": None,
            "restore_failed": [],
        }

    # --- snapshot ----------------------------------------------------------------

    def _files(self) -> dict[str, Path]:
        out: dict[str, Path] = {}
        if not self.root.is_dir():
            return out
        tests = os.path.normcase(str(self.root / "Tests"))
        for base, dirs, names in os.walk(self.root):
            if os.path.normcase(base) == tests:
                dirs.clear()
                continue
            for name in names:
                if os.path.splitext(name)[1].lower() in TEXT_SUFFIXES:
                    full = Path(base) / name
                    out[full.relative_to(self.project).as_posix()] = full
        return out

    def snapshot(self) -> None:
        """Remember the text of the project's files now (the faulted project, before the agent).
        Once per episode; later calls do nothing."""
        if self.originals is not None:
            return
        taken: dict[str, bytes] = {}
        total = 0
        try:
            for rel, path in self._files().items():
                try:
                    if path.stat().st_size > MAX_FILE_BYTES:
                        continue
                    data = path.read_bytes()
                except OSError:
                    continue
                total += len(data)
                if total > MAX_TOTAL_BYTES:
                    logger.warning("green_minimality: snapshot over the size limit, off")
                    taken = {}
                    break
                taken[rel] = data
        except Exception:  # noqa: BLE001 - a hint must never break the episode
            logger.warning("green_minimality: snapshot failed", exc_info=True)
            taken = {}
        self.originals = taken

    def changed(self) -> dict[str, tuple[bytes | None, bytes | None]]:
        """rel -> (original, current); None = created (no original) or deleted (no current)."""
        if not self.originals:
            return {}
        now = self._files()
        out: dict[str, tuple[bytes | None, bytes | None]] = {}
        for rel, path in now.items():
            original = self.originals.get(rel)
            try:
                if original is None:
                    if path.stat().st_size <= MAX_FILE_BYTES:
                        out[rel] = (None, path.read_bytes())
                    continue
                current = path.read_bytes()
            except OSError:
                continue
            if current != original:
                out[rel] = (original, current)
        for rel, original in self.originals.items():
            if rel not in now:
                out[rel] = (original, None)
        return out

    # --- the check ---------------------------------------------------------------

    def check(self, mode: str, turns_left: int | None = None) -> Verdict | None:
        """Called on a green full run of `mode` that followed a failing full run of the same mode
        (the caller checks that). The files whose changes the run does not need, or None.
        `turns_left`: the agent's turns after the current one, None when unknown."""
        self.touched = False
        if not self.originals:
            return None
        if not self.done:
            return self._first(mode, turns_left)
        if self.checks >= MAX_CHECKS:
            return None
        if self.revert:
            return self._recheck(mode, turns_left)
        return self._repeat(turns_left)

    def _first(self, mode: str, turns_left: int | None) -> Verdict | None:
        changed = self.changed()
        edits = [rel for rel, (old, _new) in changed.items() if old is not None]
        if len(edits) < MIN_CHANGED:
            return None  # not used up: a later green run may have more changes
        self.done = True
        self.stats["checked"] = True
        self.stats["changed_files"] = len(changed)
        stop_at = self._start(turns_left)
        if stop_at is None:
            return None
        candidates = sorted(
            (rel for rel, (old, new) in changed.items() if old is not None and new is not None),
            key=lambda rel: (not rel.lower().endswith(".cs"), rel),
        )[: self.max_files]
        return self._run(mode, candidates, changed, len(edits), stop_at)

    def _recheck(self, mode: str, turns_left: int | None) -> Verdict | None:
        """Revert mode, a later green run: a restored file that differs from its original again
        (the agent re-applied its edits) is probed once more."""
        assert self.originals is not None
        again: list[str] = []
        for rel in self.restored:
            if rel in self._rechecked:
                continue
            try:
                current = (self.project / rel).read_bytes()
            except OSError:
                continue  # deleted: never probed
            if current != self.originals.get(rel):
                again.append(rel)
        if not again:
            return None
        changed = self.changed()
        edits = [rel for rel, (old, _new) in changed.items() if old is not None]
        again = [rel for rel in again if rel in changed and changed[rel][1] is not None]
        if not again or len(edits) < MIN_CHANGED:
            return None
        stop_at = self._start(turns_left)
        if stop_at is None:
            return None
        self._rechecked.update(again)
        return self._run(mode, again[: self.max_files], changed, len(edits), stop_at)

    def _repeat(self, turns_left: int | None) -> Verdict | None:
        """Note-only mode, a later green run: the note again for the flagged files the agent has
        not touched since (no probing)."""
        still = []
        for rel, data in self.flagged.items():
            try:
                if (self.project / rel).read_bytes() == data:
                    still.append(rel)
            except OSError:
                continue
        if not still:
            return None
        if turns_left is not None and turns_left < MIN_TURNS_NOTE:
            self.stats["skipped"] = "turns"
            return None
        self.checks += 1
        self.stats["checks"] = self.checks
        self.stats["repeats"] = int(self.stats["repeats"]) + 1  # type: ignore[call-overload]
        return Verdict(tuple(still), restored=False)

    def _start(self, turns_left: int | None) -> float | None:
        """Counts a check and gives its stop time on `clock`, or None (skipped: too few turns or
        too little time left in the episode)."""
        self.checks += 1
        self.stats["checks"] = self.checks
        need = MIN_TURNS_REVERT if self.revert else MIN_TURNS_NOTE
        if turns_left is not None and turns_left < need:
            self.stats["skipped"] = "turns"
            return None
        now = self.clock()
        budget = self.budget_sec
        if self.deadline is not None:
            remaining = self.deadline - now
            if remaining < MIN_REMAINING_SEC:
                self.stats["skipped"] = "time"
                return None
            budget = min(budget, remaining - RESERVE_SEC)
        return now + budget

    def _run(
        self,
        mode: str,
        candidates: list[str],
        changed: dict[str, tuple[bytes | None, bytes | None]],
        edits: int,
        stop_at: float,
    ) -> Verdict | None:
        """The cumulative probing. Returns the files kept original (revert) or to undo (note-only),
        or None; on any failure every file is back as the agent left it and there is no verdict."""
        kept: list[str] = []  # original bytes on disk, and the run with them was green
        failed = False
        for rel in candidates:
            if edits - len(kept) <= 1:
                break  # never undo the last changed file
            if stop_at - self.clock() < MIN_PROBE_SEC:
                self.stats["stopped"] = "budget"
                break
            original, current = changed[rel]
            assert original is not None and current is not None
            path = self.project / rel
            self.stats["probes"] = int(self.stats["probes"]) + 1  # type: ignore[call-overload]
            self.touched = True
            try:
                if rel.lower().endswith(".cs"):
                    since = int(time.time() * 1000) - 50
                    path.write_bytes(original)
                    self.resync(stop_at, compiled_since_ms=since)
                else:
                    path.write_bytes(original)
                    self.resync(stop_at)
                green = bool(self.probe(mode, stop_at))
            except Exception:  # noqa: BLE001 - no verdict: put everything back
                self.stats["errors"] = int(self.stats["errors"]) + 1  # type: ignore[call-overload]
                logger.warning("green_minimality: probe of %s failed", rel, exc_info=True)
                kept.append(rel)  # its original bytes may be on disk: restore it below
                failed = True
                break
            if green:
                kept.append(rel)
            elif not self._put_back(path, current):
                failed = True
                break
        if failed or not self.revert:
            restored_all = all(
                self._put_back(self.project / rel, changed[rel][1])  # type: ignore[arg-type]
                for rel in list(kept)
            )
            if self.touched:
                self._final_resync(stop_at)
            if failed or not restored_all or not kept:
                return None
            self.flagged.update({rel: changed[rel][1] for rel in kept})  # type: ignore[misc]
            self.stats["unneeded"] = [*self.stats["unneeded"], *kept]  # type: ignore[misc]
            return Verdict(tuple(kept), restored=False)
        if self.touched:
            self._final_resync(stop_at)
        if not kept:
            return None
        self.restored.extend(rel for rel in kept if rel not in self.restored)
        self.stats["unneeded"] = [*self.stats["unneeded"], *kept]  # type: ignore[misc]
        self.stats["restored"] = [*self.stats["restored"], *kept]  # type: ignore[misc]
        return Verdict(tuple(kept), restored=True)

    def _final_resync(self, stop_at: float) -> None:
        try:
            self.resync(stop_at)
        except Exception:  # noqa: BLE001 - the next tool call syncs again (toolbox._dirty)
            logger.warning("green_minimality: final resync failed", exc_info=True)

    def _put_back(self, path: Path, data: bytes) -> bool:
        """Write `data` and read it back; True when the file holds it."""
        for attempt in range(PUT_BACK_TRIES):
            try:
                path.write_bytes(data)
                if path.read_bytes() == data:
                    return True
            except OSError:
                logger.warning("green_minimality: restoring %s failed, retrying", path)
            self.sleep(min(0.2 * (2**attempt), 2.0))
        logger.error("green_minimality: could not restore %s", path)
        rel = path.relative_to(self.project).as_posix()
        failed = self.stats["restore_failed"]
        if isinstance(failed, list) and rel not in failed:
            failed.append(rel)
        return False
