"""unity.undo_harmful (v7): an edit without which fewer visible tests fail does not stay in the project.

A small model often changes several places before it runs the tests. When one of the changes is the fix and another one
breaks something, the run still fails, and the model goes on looking for a fault that it has already repaired (seen on a
development fault: the faulty condition was corrected, and one test kept failing because of a value changed one step
earlier). unity.undo_refuted does not see this: the run got better, not worse.

After a full run that still fails, when at least two of the project's own files differ from the original project and the run
does not say the same as the first one, the changed files are put back to their original text one at a time (assets first,
at most MAX_PER_RUN) and the tests run again:

- a strict subset of the tests still fails, or none: the file stays original, and the next one is tried on top;
- anything else: the agent's text returns.

The last changed file is never tried, a state is never tried twice, created and deleted files are left alone, and any error
puts the agent's text back. Only the project's own original text is ever written; nothing here knows a game.
"""

from __future__ import annotations

import hashlib
import logging
import re
import time
from collections.abc import Callable
from pathlib import Path

from frognano.harness.leaf_unity.green_minimality import MIN_PROBE_SEC, MIN_REMAINING_SEC, RESERVE_SEC
from frognano.harness.leaf_unity.refuted_edits import RefutedEdits, now_lines, signature

logger = logging.getLogger(__name__)

Failures = list[tuple[str, str]]  # (test, message)

MIN_TURNS = 2  # turns left after this one: look at the result, finish
MAX_PER_RUN = 3
MAX_PROBES = 6
BUDGET_SEC = 240.0


def _short(name: str) -> str:
    return name.rsplit(".", 1)[-1]


def _kinds(failures: Failures) -> set[tuple[str, str]]:
    """Each failing test with the first line of what it says, numbers aside."""
    return {(name, re.sub(r"\d+(?:[.,]\d+)?", "#", said.strip().split("\n", 1)[0])) for name, said in failures}


def note(files: list[str], fixed: list[str], left: list[str], *, neutral: bool = False) -> str:
    listed = " and ".join(files)
    many = len(files) > 1
    result = (
        "every visible test passes"
        if not left
        else f"{', '.join(fixed)} {'pass' if len(fixed) > 1 else 'passes'}, and only {', '.join(left)} still "
        f"{'fail' if len(left) > 1 else 'fails'}"
    )
    if neutral and left:
        return (
            f"[harness] The harness ran the tests again without your changes to {listed}: {result}. "
            f"{'These files are' if many else 'That file is'} back at the original text for now; do not repeat the exact "
            "same change there. Fewer tests fail with your other changes alone, so keep those for now and look for what is "
            "still missing."
        )
    return (
        f"[harness] One of your changes did harm. The harness ran the tests again without your changes to {listed}: "
        f"{result}. {'These files are' if many else 'That file is'} already back at the original text; do not make "
        f"{'those changes' if many else 'that change'} again. Your other changes are kept"
        + (". Run the tests once to confirm, then finish." if not left else ", and they are part of the fix.")
    )


class HarmfulEdits:
    def __init__(
        self,
        project: Path,
        probe: Callable[..., Failures | None],
        resync: Callable[..., None],
        *,
        clock: Callable[[], float] = time.monotonic,
        targeted: bool = False,
        newest_first: bool = False,
        show_lines: bool = False,
        neutral: bool = False,
        confirm: bool = False,
    ) -> None:
        self.project = Path(project)
        # probe(mode, stop_at, test_names=None): failing tests of one more run; None on compile error.
        self.probe = probe
        self.resync = resync
        self.clock = clock
        self.targeted = bool(targeted)
        self.newest_first = bool(newest_first)
        self.show_lines = bool(show_lines)
        self.neutral = bool(neutral)
        self.confirm = bool(confirm)  # unity.confirm_targeted
        self.edit_order: Callable[[], list[str]] | None = None
        # Which files count, and writing a file back with retries, are the same as there.
        self._files = RefutedEdits(project, lambda *_: False, resync)
        self.deadline: float | None = None
        self.touched = False
        self.origin: dict[str, bytes] | None = None
        self.origin_said: dict[str, tuple[tuple[str, str], ...]] = {}
        self._tried: set[tuple[str, str]] = set()  # (file probed, state of all changed files)
        # After a restore: what the last run says now, and the files it ran on (for unity.undo_refuted).
        self.result: tuple[Failures, dict[str, bytes]] | None = None
        self.kept: list[str] = []  # the files of that restore
        self.stats: dict[str, object] = {
            "probes": 0,
            "targeted_fast_rejects": 0,
            "targeted_doubts": 0,
            "restored": [],
            "green": 0,
            "errors": 0,
        }

    def after_run(self, mode: str, failures: Failures, turns_left: int | None = None) -> str:
        """Called with every full run whose result could be read. The note for the agent, or ""."""
        self.touched, self.result, self.kept = False, None, []
        now = self._files._read()
        if now is None:
            return ""
        if self.origin is None:
            self.origin = now
        said = signature(failures)
        first = self.origin_said.setdefault(mode, said)
        if not failures or said == first or (turns_left is not None and turns_left < MIN_TURNS):
            return ""
        changed = [rel for rel, data in now.items() if self.origin.get(rel) not in (None, data)]
        if len(changed) < 2 or int(self.stats["probes"]) >= MAX_PROBES:  # type: ignore[call-overload]
            return ""
        budget = BUDGET_SEC
        if self.deadline is not None:
            remaining = self.deadline - self.clock()
            if remaining < MIN_REMAINING_SEC:
                return ""
            budget = min(budget, remaining - RESERVE_SEC)
        return self._try(mode, failures, changed, now, self.clock() + budget)

    def _state(self, rel: str, changed: list[str], now: dict[str, bytes]) -> tuple[str, str]:
        digest = hashlib.sha256()
        for name in sorted(changed):
            digest.update(name.encode() + b"\0" + hashlib.sha256(now[name]).digest())
        return rel, digest.hexdigest()

    def _order_candidates(self, changed: list[str]) -> list[str]:
        if self.newest_first and self.edit_order is not None:
            order = self.edit_order()
            if order:
                rank = {rel: idx for idx, rel in enumerate(order)}
                return sorted(
                    changed,
                    key=lambda r: (-rank.get(r, -1), r.lower().endswith(".cs"), r),
                )
        return sorted(changed, key=lambda r: (r.lower().endswith(".cs"), r))

    def _try(self, mode: str, failures: Failures, changed: list[str], now: dict[str, bytes], stop_at: float) -> str:
        assert self.origin is not None
        before = {name for name, _ in failures}
        agent = now
        failing, kept = failures, []
        for rel in self._order_candidates(changed)[:MAX_PER_RUN]:
            if (
                not failing
                or len(changed) - len(kept) <= 1
                or int(self.stats["probes"]) >= MAX_PROBES  # type: ignore[call-overload]
                or stop_at - self.clock() < MIN_PROBE_SEC
            ):
                break
            state = self._state(rel, changed, now)
            if state in self._tried:
                continue
            self._tried.add(state)
            self.stats["probes"] = int(self.stats["probes"]) + 1  # type: ignore[call-overload]
            self.touched = True
            path = self.project / rel
            try:
                since = int(time.time() * 1000) - 50
                path.write_bytes(self.origin[rel])
                if rel.lower().endswith(".cs"):
                    self.resync(stop_at, compiled_since_ms=since)
                else:
                    self.resync(stop_at)
                if self.targeted and failing:
                    target_names = [n for n, _ in failing]
                    fast = self.probe(mode, stop_at, test_names=target_names)
                    # A run of a few tests right after a reload can fail with an error left over from the open scene, on right
                    # code too (seen in RedRunner, 2026-12-27). What no whole run has said is checked with the whole mode.
                    doubt = self.confirm and fast is not None and bool(_kinds(fast) - _kinds(failing))
                    if fast and doubt:
                        self.stats["targeted_doubts"] = int(self.stats["targeted_doubts"]) + 1  # type: ignore[call-overload]
                    elif fast is None or not ({n for n, _ in fast} < {n for n, _ in failing}):
                        self.stats["targeted_fast_rejects"] = int(self.stats["targeted_fast_rejects"]) + 1  # type: ignore[call-overload]
                        if not self._files._files._put_back(path, now[rel]):
                            break
                        continue
                result = self.probe(mode, stop_at)
            except Exception:  # noqa: BLE001 - no answer: the agent's text returns
                self.stats["errors"] = int(self.stats["errors"]) + 1  # type: ignore[call-overload]
                logger.warning("undo_harmful: probe of %s failed", rel, exc_info=True)
                self._files._files._put_back(path, now[rel])
                break
            if result is not None and {n for n, _ in result} < {n for n, _ in failing}:
                failing, now = result, {**now, rel: self.origin[rel]}
                kept.append(rel)
            elif not self._files._files._put_back(path, now[rel]):
                break
        if not kept:
            return ""
        self.result, self.kept = (failing, now), kept
        self.stats["restored"] = [*self.stats["restored"], *kept]  # type: ignore[misc]
        self.stats["green"] = int(self.stats["green"]) + (not failing)  # type: ignore[call-overload]
        left = {name for name, _ in failing}
        shown = now_lines({rel: (self.origin[rel], agent[rel]) for rel in kept}) if self.show_lines else ""
        return note(kept, sorted(_short(n) for n in before - left), sorted(_short(n) for n in left), neutral=self.neutral) + shown
