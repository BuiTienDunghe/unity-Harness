"""What the test runs say about the agent's changes: kept, set aside, or combined.

No I/O and no Unity here: states go in, decisions come out, so every rule can be tested.

Runs are ordered: a project that does not compile is worse than any test result; fewer
failing tests are better. A change is judged against the state it was made on:

- better: it stays, and is the new best state;
- the same tests fail, and what they report or log changed: it had an effect and stays for now;
- nothing changed, or it got worse: it is SET ASIDE. That does not mean it is wrong. When a
  fault has two places, the first correct repair often changes nothing, or makes it worse.
  So each set-aside change is tried again together with later changes, by the harness.

A better state can still hold a wrong change that came in with a right one. While a test fails,
each changed file is taken out in turn; when that does better, its change is dropped for good.

A change the agent makes again after it was set aside stays: it means it.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Container, Iterator
from dataclasses import dataclass, field
from functools import lru_cache

from frognano.harness.leaf_unity.refuted_edits import signature
from frognano.harness.leaf_unity.v8.patches import Patch, State, apply, by_file, diff

MAX_ASIDE = 6
MAX_TRIALS = 6  # combinations tried after one result
BROKEN_LIMIT = 3  # changes in a row that do not compile; then the last good state returns

BETTER, MOVED, SAME, WORSE, BROKEN = "better", "moved", "same", "worse", "broken"
DROPPED = "dropped"


_KEYPOINT = "KEYPOINT_FAILED "
_CLOCK = frozenset({"frame", "tick"})  # when the test stopped, not what the game did


@lru_cache(maxsize=1024)
def logged(message: str) -> tuple[tuple[str, str], ...]:
    """What a failing test logged about the game at that moment: ((name, value), ...)."""
    at = message.find(_KEYPOINT)
    if at < 0:
        return ()
    try:
        value, _ = json.JSONDecoder().raw_decode(message[at + len(_KEYPOINT) :].lstrip())
    except ValueError:
        return ()
    state = value.get("state") if isinstance(value, dict) else None
    if not isinstance(state, dict):
        return ()
    return tuple((str(k), str(v)) for k, v in state.items() if str(k).lower() not in _CLOCK)


def log_changes(before: "Result", after: "Result") -> list[tuple[str, str, str, str]]:
    """(test, name, value before, value after) of what the tests failing in both runs logged."""
    old = {name: dict(logged(message)) for name, message in before.failures}
    out = []
    for name, message in after.failures:
        now, then = dict(logged(message)), old.get(name) or {}
        out += [(name, key, then[key], now[key]) for key in now if key in then and then[key] != now[key]]
    return out


@dataclass(frozen=True)
class Result:
    """One run of all visible tests, or why it could not run."""

    failures: tuple[tuple[str, str], ...] = ()  # (full test name, message)
    total: int = 0
    errors: tuple[str, ...] = ()  # compile errors; the tests did not run

    @property
    def compiles(self) -> bool:
        return not self.errors

    @property
    def green(self) -> bool:
        return self.compiles and self.total > 0 and not self.failures

    @property
    def names(self) -> frozenset[str]:
        return frozenset(name for name, _ in self.failures)

    @property
    def rank(self) -> tuple[int, int]:
        """Lower is better."""
        return (0, len(self.failures)) if self.compiles else (1, 0)

    @property
    def said(self) -> tuple[tuple[str, str], ...]:
        return signature(self.failures)


@lru_cache(maxsize=4096)
def _sha(data: bytes) -> bytes:
    return hashlib.sha256(data).digest()  # a bytes object keeps its own hash, so a repeat is cheap


def digest(state: State) -> str:
    seen = hashlib.sha256()
    for rel in sorted(state):
        seen.update(rel.encode() + b"\0" + _sha(state[rel]))
    return seen.hexdigest()


def compare(result: Result, before: Result) -> str:
    if not result.compiles:
        return BROKEN
    if result.rank < before.rank:
        return BETTER
    if result.said == before.said:
        return MOVED if log_changes(before, result) else SAME
    if result.names == before.names:
        return MOVED
    return WORSE


def _undo(patch: Patch) -> Patch:
    return Patch(tuple((rel, after, before) for rel, before, after in patch.files))


@dataclass(frozen=True)
class Trial:
    """A combination to test: `state` holds the agent's change with `used` set-aside changes."""

    state: State
    used: tuple[Patch, ...]
    # Earlier changes that only moved the failure and are not in this combination.
    left_out: tuple[Patch, ...] = ()
    # Changes in the best state that this combination does without; not tried again.
    dropped: tuple[Patch, ...] = ()


@dataclass(frozen=True)
class Decision:
    """What happens to the agent's change, and the state the project has now."""

    kind: str
    state: State
    result: Result
    change: Patch
    # Set-aside changes that a combination has brought back into the project.
    used: tuple[Patch, ...] = ()
    left_out: tuple[Patch, ...] = ()  # earlier changes the combination does without
    combined: bool = False
    repeated: bool = False
    stays: bool = False  # it did not help, and stays in the files (Ledger.revert is off)
    # The files are again those of an earlier test run, so many steps ago (None: the start of the chat).
    undone: bool = False
    ago: int | None = None
    again: tuple[tuple[Patch, int], ...] = ()  # parts of the change that were tested before, and how many steps ago


@dataclass(frozen=True)
class Tried:
    """A change that did not make the project better, and what the run said. Told in a new chat."""

    change: Patch
    kind: str
    before: Result
    after: Result


@dataclass
class Ledger:
    origin: State
    origin_result: Result
    base: State = field(init=False)  # the state the next change is judged against
    base_result: Result = field(init=False)
    best: State = field(init=False)
    best_result: Result = field(init=False)
    aside: list[Patch] = field(default_factory=list)
    moved: list[Patch] = field(default_factory=list)  # in `base`, not in `best`: kept, not proven
    drop_files: bool = True  # try the best state without each changed file
    revert: bool = True  # a change that shows nothing, or makes it worse, leaves the files; False: it stays in them
    # Those of `moved` that showed nothing and are kept only because they were made twice.
    unproven: list[Patch] = field(default_factory=list)
    # `revert` off: changes that did not help and stayed in the files. A later repair can carry them into
    # `best`, so the project is also tested without them.
    stayed: list[Patch] = field(default_factory=list)
    broken: int = 0
    tried: list[Tried] = field(default_factory=list)
    stats: dict[str, int] = field(default_factory=dict)
    _seen_aside: set[str] = field(default_factory=set)
    _halves: list[Patch] = field(default_factory=list)
    step: int = 0  # of the present chat
    _bases: dict[str, int | None] = field(default_factory=dict)  # states the project was in, and the step
    _tested: dict[str, int] = field(default_factory=dict)  # changes to one file, and the step of their run

    def __post_init__(self) -> None:
        self.base = self.best = self.origin
        self.base_result = self.best_result = self.origin_result
        self._new_chat()

    def _new_chat(self) -> None:
        self._bases, self._tested, self.step = {digest(self.base): None}, {}, 0

    def _move(self, state: State, result: Result) -> None:
        self.base, self.base_result = state, result
        self._bases[digest(state)] = self.step

    def _again(self, change: Patch) -> tuple[tuple[Patch, int], ...]:
        """The parts of `change` that a run has seen before in this chat; the whole is remembered."""
        found = []
        for patch in by_file(change):
            rel, _, after = patch.files[0]
            key = digest({rel: after or b""})
            if key in self._tested:
                found.append((patch, self.step - self._tested[key]))
            self._tested[key] = self.step
        return tuple(found)

    def count(self, key: str) -> None:
        self.stats[key] = self.stats.get(key, 0) + 1

    def note(self, change: Patch, kind: str, before: Result, after: Result) -> None:
        """One entry per change: made again, only its last result counts."""
        if change:
            self.tried = [t for t in self.tried if t.change != change] + [Tried(change, kind, before, after)]

    def not_done(self) -> list[Tried]:
        """What was tried and is not in the project now."""
        return [t for t in self.tried if apply(self.base, t.change) != dict(self.base)]

    def halves(self) -> list[Tried]:
        """What had an effect and is in the project, but not in its best state."""
        return [
            t
            for t in self.tried
            if t.kind == MOVED
            and apply(self.base, t.change) == dict(self.base)
            and apply(self.best, t.change) != dict(self.best)
        ]

    # --- combinations ------------------------------------------------------------------

    def trials(self, state: State, result: Result, known: Container[str] = ()) -> Iterator[Trial]:
        """The combinations worth a run after `state` gave `result`, most promising first.
        `known`: digests of states that have been tested."""
        if not result.compiles or result.green:
            return
        change = diff(self.base, state)
        mine = by_file(change)
        newest = [p for p in reversed(self.aside) if p not in mine]
        # (start, patches to add, set-aside ones among them, moved ones left out, files dropped)
        plans: list[tuple[State, tuple[Patch, ...], tuple[Patch, ...], tuple[Patch, ...], tuple[Patch, ...]]] = []
        plans += [(state, (p,), (p,), (), ()) for p in newest[:3]]
        kept = by_file(diff(self.origin, self.best)) if self.drop_files else []
        if len(kept) > 1:
            backs = [(patch, _undo(patch)) for patch in kept]
            plans += [(state, (back,), (), (), (patch,)) for patch, back in backs]
            if newest:
                plans += [(state, (back, *reversed(newest)), tuple(newest), (), (patch,)) for patch, back in backs]
        stayed = [p for p in reversed(self.stayed) if apply(state, p) == dict(state)]
        plans += [(state, (_undo(p),), (), (p,), ()) for p in stayed]
        if len(stayed) > 1:
            plans.append((state, tuple(_undo(p) for p in stayed), (), tuple(stayed), ()))
        for skipped in self.moved:
            rest = tuple(p for p in self.moved if p is not skipped)
            plans.append((self.best, (*rest, *mine), (), (skipped,), ()))
            if newest:  # it may be what kept a set-aside change from working
                plans.append((self.best, (*rest, *reversed(newest), *mine), tuple(newest), (skipped,), ()))
        if len(self.moved) > 1:
            plans.append((self.best, (*reversed(newest), *mine), tuple(newest), tuple(self.moved), ()))
        if len(newest) > 1:
            plans.append((state, tuple(newest), tuple(newest), (), ()))
            for i, first in enumerate(newest):
                plans += [(state, (first, second), (first, second), (), ()) for second in newest[i + 1 :]]
        plans += [(state, (p,), (p,), (), ()) for p in newest[3:]]
        done = {digest(state), digest(self.base), digest(self.best), digest(self.origin)}
        given = 0
        for start, patches, used, left_out, dropped in plans:
            merged: State | None = start
            for patch in patches:
                merged = apply(merged, patch) if merged is not None else None
            key = digest(merged) if merged is not None else ""
            if merged is None or key in done or key in known:
                continue
            done.add(key)
            yield Trial(merged, used, left_out, dropped)
            given += 1
            if given >= MAX_TRIALS:
                return

    # --- decisions ---------------------------------------------------------------------

    def accept(self, state: State, result: Result) -> bool:
        """A better state is kept at once, also while the agent is still editing."""
        if compare(result, self.base_result) != BETTER:
            return False
        self.count("better")
        self._keep(state, result)
        return True

    def win(self, trial: Trial, result: Result, later: Patch | None = None) -> Decision:
        """A combination did better than the kept state: it is the project now. `later`: what
        the agent changed after the state the combination was made from."""
        for patch in trial.left_out:
            self._put_aside(patch)
        self.moved = [p for p in self.moved if p not in trial.left_out]
        self.aside = [p for p in self.aside if p not in trial.used]
        change = diff(self.base, trial.state)
        self._keep(trial.state, result)
        if later:
            self._put_aside(later)
        if trial.dropped:
            self.count("dropped")
            for patch in trial.dropped:
                self.note(patch, DROPPED, self.base_result, result)
        self.count("combined")
        return Decision(BETTER, trial.state, result, change, used=trial.used, left_out=(*trial.left_out, *trial.dropped), combined=True)

    def edited(self, compiles: bool) -> bool:
        """After each change of a script: True when it is time to return to code that compiles."""
        self.broken = 0 if compiles else self.broken + 1
        if self.broken < BROKEN_LIMIT:
            return False
        self.broken = 0
        self.count("broken_returned")
        return True

    def settle(self, state: State, result: Result) -> Decision:
        """The agent has stopped editing: what happens to its change since the kept state."""
        change = diff(self.base, state)
        if not result.compiles:
            self.note(change, BROKEN, self.base_result, result)
        if not change or not result.compiles:
            return Decision(SAME if result.compiles else BROKEN, state, result, change)
        kind = compare(result, self.base_result)
        if kind == BETTER:
            self.accept(state, result)
            return Decision(BETTER, state, result, change)
        again = self._again(change)
        before = digest(state)
        if kind in (MOVED, SAME) and before in self._bases:
            then = self._bases[before]
            self.count("undone")
            self._move(state, result)
            self.moved = by_file(diff(self.best, state))
            self.unproven = [p for p in self.unproven if p in self.moved]
            return Decision(kind, state, result, change, undone=True, ago=None if then is None else self.step - then)
        self.note(change, kind, self.base_result, result)
        if kind == MOVED:
            self.count("moved")
            self._move(state, result)
            self.moved += by_file(change)
            return Decision(MOVED, state, result, change, again=again)
        if not self.revert:
            self.count("stays")
            self.stayed += [p for p in by_file(change) if p not in self.stayed]
            self._move(state, result)
            self.moved += by_file(change)
            self.unproven += by_file(change)
            return Decision(kind, state, result, change, stays=True, again=again)
        key = digest({rel: after or b"" for rel, _, after in change.files})
        if key in self._seen_aside:
            self.count("kept_again")
            self.aside = [p for p in self.aside if p not in by_file(change)]
            self._move(state, result)
            self.moved += by_file(change)
            self.unproven += by_file(change)
            return Decision(kind, state, result, change, repeated=True, again=again)
        self._seen_aside.add(key)
        self.count("set_aside")
        self._put_aside(change)
        return Decision(kind, self.base, self.base_result, change, again=again)

    def _keep(self, state: State, result: Result) -> None:
        self._move(state, result)
        if result.rank < self.best_result.rank:
            self.best, self.best_result = state, result
            self.moved, self.unproven = [], []

    def _put_aside(self, change: Patch) -> None:
        mine = by_file(change)
        self.aside = ([p for p in self.aside if p not in mine] + mine)[-MAX_ASIDE:]

    # --- rounds ------------------------------------------------------------------------

    def next_round(self) -> State:
        """The state a new chat should start from: the best one, with the changes that had an effect
        without turning a test green. They are half repairs until something says otherwise; without
        them the next chat makes them again (mp-dev-02: 50 steps). What showed nothing is set aside.
        `start_from` takes that state once its result is known."""
        self._halves = [p for p in self.moved if p not in self.unproven]
        for patch in self.unproven:
            self._put_aside(patch)
        self.moved, self.unproven = [], []
        self.base, self.base_result = self.best, self.best_result
        self.broken = 0
        self._seen_aside.clear()
        state: State | None = self.best
        for patch in self._halves:
            state = apply(state, patch) if state is not None else None
        return self.best if state is None else state

    def start_from(self, state: State, result: Result | None) -> None:
        """Take the state of `next_round`, unless its result is worse than the best one."""
        halves, self._halves = self._halves, []
        if state != self.best and result is not None and result.rank <= self.best_result.rank:
            self.base, self.base_result, self.moved = state, result, halves
            self._new_chat()
            return
        self._new_chat()
        for patch in halves:
            self._put_aside(patch)
