"""Runs the tests while the model thinks, tries combinations, and keeps the best state.

One Unity Editor, two threads. The model's thread edits files; a worker thread uses the
Editor, and only while the model is thinking (`think_start` .. `think_end`):

1. the project as the model left it has not been tested: test it;
2. changes are set aside: test them together with the current ones (Ledger.trials).

What the worker finds is only stored. The model's thread decides (`report`): when the model
asks for the tests, or has gone one turn without an edit. Two things do not wait: a better
state is kept at once, and when every visible test passes the task is over (`green_stop`; off: the
model goes on until it stops by itself, and its last state that passes every test is handed in).

Files: during a plain run the worker reads the files once, at the start (`_importing`); after
that the model may edit. During a combination the files on disk are not the model's
(`_trying`); every tool call waits until they are back.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from frognano.harness.leaf_unity.green_minimality import MAX_FILE_BYTES, GreenMinimality
from frognano.harness.leaf_unity.v8 import compile_help, history, messages
from frognano.harness.leaf_unity.v8.edits import ScriptEdit
from frognano.harness.leaf_unity.v8.ledger import BROKEN, Decision, Ledger, Result, Trial, digest
from frognano.harness.leaf_unity.v8.patches import diff
from frognano.harness.leaf_unity.v8.toolbox import Measured, V8Toolbox, short

logger = logging.getLogger(__name__)

FINISH_TRIALS_SEC = 90.0  # combinations still untried when a round ends


class Engine:
    def __init__(
        self,
        toolbox: V8Toolbox,
        *,
        aside: bool = True,
        revert: bool = True,
        background: bool = True,
        compile_check: bool = True,
        green_stop: bool = True,
        drop_files: bool = True,
        notebook: bool = True,
        system_prompt: bool = True,
        full_report: bool = True,
        state_block: bool = True,
        short_refusals: bool = True,
        saved_values: bool = True,
        best: bool = True,
    ) -> None:
        self.toolbox = toolbox
        self.full_report = toolbox.full_report = bool(full_report)
        # What the model is sent besides the answers of its tools (history.py, saved_values.py).
        self.state_block, self.short_refusals, self.saved_values = bool(state_block), bool(short_refusals), bool(saved_values)
        self.state_log: list[dict[str, Any]] = []  # the blocks sent: the trajectory has only the chat itself
        self.aside_on, self.background = bool(aside), bool(background)
        # Off: within a chat only the model changes the files. A combination that does better without
        # passing every test is told, not written; the next chat may start from it.
        self.revert = bool(revert)
        self._spare: tuple[dict[str, bytes], Trial, Measured] | None = None
        self.compile_check, self.green_stop = bool(compile_check), bool(green_stop)
        self.drop_files = bool(drop_files)
        # Off: the tests do not measure what is asked, so the model's last files are handed in, not
        # the state that did best. The same holds when every visible test passes from the start.
        self.best = bool(best)
        self.left_failing: int | None = None  # visible tests that fail on the files left without `best`
        self.notebook, self.system_prompt = bool(notebook), bool(system_prompt)
        self.project = Path(str(toolbox.session.workspace))
        self._files = GreenMinimality(self.project, lambda *_: False, lambda *_: None)
        self._cache: dict[str, tuple[tuple[int, int], bytes]] = {}
        self.mode = "PlayMode"
        self.ledger: Ledger | None = None
        self.first: Measured | None = None
        self.started = time.monotonic()
        self.green: dict[str, bytes] | None = None  # the state in which every visible test passed
        self.green_sec: float | None = None
        self.last_green: dict[str, bytes] | None = None  # the model's last state that passed every visible test
        self.told = Result()  # the last result the model was told
        self._told_facts: set[str] = set()
        self._target: str | None = None
        self._measured: dict[str, Measured | None] = {}
        # Combinations that did better: the state they were made from, the trial, its result.
        self._wins: dict[str, tuple[dict[str, bytes], Trial, Measured]] = {}
        self._good: dict[str, bytes] = {}  # the last state known to compile
        self._errors: dict[str, tuple[str, ...]] = {}  # digest of the scripts -> what the compiler said
        self.step = 0  # of the present chat
        self.last_edit: ScriptEdit | None = None  # the last Edit of a script
        self._broken_by: ScriptEdit | None = None  # the one after which nothing has compiled
        self._tried: set[str] = set()  # combinations tested, whatever came out
        self._news: str | None = None  # digest of a state with a result not told yet
        self._last_scripts: str | None = None  # what the Editor has compiled last
        self._lock = threading.RLock()
        self._thread: threading.Thread | None = None
        self._thinking = self._trying = self._importing = False
        self._idle = threading.Condition(self._lock)
        self._trials: tuple[str, Iterator[Trial]] | None = None
        self.stats: dict[str, Any] = {
            "runs": 0, "run_sec": 0.0, "asked": 0, "trials": 0, "trial_sec": 0.0, "combined": 0,
            "compile_checks": 0, "compile_errors": 0, "waited_sec": 0.0, "lost_runs": 0, "errors": 0,
            "refusals_shortened": 0, "saved_value_notes": 0,
        }

    # --- files -------------------------------------------------------------------------

    def state(self) -> dict[str, bytes]:
        out = {}
        for rel, path in self._files._files().items():
            if path.name.startswith("InitTestScene"):
                continue  # Unity makes this scene for a PlayMode run and deletes it afterwards
            try:
                stat = path.stat()
                if stat.st_size > MAX_FILE_BYTES:
                    continue
                stamp = (stat.st_mtime_ns, stat.st_size)
                cached = self._cache.get(rel)
                if cached is None or cached[0] != stamp:
                    cached = (stamp, path.read_bytes())
                    self._cache[rel] = cached
                out[rel] = cached[1]
            except OSError:
                continue
        return out

    def write(self, state: Any) -> None:
        """Make the files on disk those of `state`."""
        now = self.state()
        for rel, data in state.items():
            if now.get(rel) != data:
                path = self.project / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                if not self._files._put_back(path, data):
                    raise OSError(f"could not write {rel}")
        for rel in now.keys() - state.keys():
            for path in (self.project / rel, self.project / f"{rel}.meta"):
                path.unlink(missing_ok=True)
        self._cache.clear()  # a write can keep the size within one clock tick
        self.toolbox.mark_dirty()

    # --- one run -----------------------------------------------------------------------

    def _scripts(self, state: Any) -> str:
        return digest({rel: data for rel, data in state.items() if rel.lower().endswith((".cs", ".asmdef"))})

    def _run(self, state: Any, names: list[str] | None = None, *, record: bool = True, started: Any = None) -> Measured | None:
        scripts = self._scripts(state)
        try:
            found = self.toolbox.measure(
                self.mode, names, scripts_changed=scripts != self._last_scripts, record=record, started=started
            )
        except Exception:  # noqa: BLE001 - not measured; the episode goes on
            logger.warning("v8: run failed", exc_info=True)
            self.stats["errors"] += 1
            found = None
        self._last_scripts = scripts if found is not None else None
        if found is None:
            self.stats["lost_runs"] += 1
        return found

    def _measure(self, state: dict[str, bytes], started: Any = None) -> Measured | None:
        """The result of the model's own state, from memory or from a run."""
        key = digest(state)
        known = self._measured.get(key)
        if known is not None:
            if known.result.green:  # it may have been a combination until now
                with self._lock:
                    self._passed(state)
            return known
        found = self._run(state, started=started)
        with self._lock:
            self._measured[key] = found
            if found is not None:
                self.stats["runs"] += 1
                self.stats["run_sec"] += found.seconds
                self._news = key
                self._compiled(state, found.result.errors)
                if self.ledger is not None:
                    self.ledger.accept(state, found.result)
                    if found.result.green:
                        self._passed(state)
        return found

    def _compiled(self, state: dict[str, bytes], errors: tuple[str, ...]) -> None:
        """What the compiler said about the model's own files."""
        self._errors[self._scripts(state)] = errors
        if not errors:
            self._good, self._broken_by = state, None
        elif self._broken_by is None:
            self._broken_by = self.last_edit

    def at_step(self, step: int) -> None:
        self.step = step
        if self.ledger is not None:
            self.ledger.step = step

    def _passed(self, state: dict[str, bytes]) -> None:
        """Every visible test passes, and did not with the project as given."""
        if self.first is not None and self.first.result.green:
            return
        self.last_green = dict(state)
        if self.green_sec is None:
            self.green_sec = round(time.monotonic() - self.started, 1)
        self._over(state)

    def _over(self, state: dict[str, bytes]) -> None:
        if self.green is None and self.green_stop:
            self.green = dict(state)
            if self.green_sec is None:
                self.green_sec = round(time.monotonic() - self.started, 1)

    @property
    def over(self) -> bool:
        return self.green is not None

    def begin(self) -> Measured | None:
        """The project as given: the first run, and the state everything is judged against."""
        for mode in ("PlayMode", "EditMode"):
            self.mode = mode
            for attempt in range(3):
                found = self._run(self.state())
                if found is not None:
                    break
                time.sleep(5.0 * attempt)
            if found is None or not found.result.compiles or found.result.total:
                break
        self.first = found
        state = self.state()  # after the run: Unity may have rewritten a file of its own
        if found is None:
            raise RuntimeError("the visible tests could not be run on the project as given")
        result = found.result
        self._good = state
        self.ledger = Ledger(state, result, drop_files=self.drop_files, revert=self.revert)
        self.told = result
        self._measured[digest(state)] = found
        # A project whose visible tests all pass from the start: green says nothing.
        self.best = self.best and not result.green
        self.green_stop = self.green_stop and bool(result.failures or result.errors)
        self.started = time.monotonic()
        return found

    # --- the worker --------------------------------------------------------------------

    def think_start(self) -> None:
        if not self.background or self.ledger is None or self.over:
            return
        with self._lock:
            self._thinking = True
            if self._thread is None:
                self._thread = threading.Thread(target=self._work, name="v8-tests", daemon=True)
                self._thread.start()

    def think_end(self) -> None:
        with self._lock:
            self._thinking = False

    def _work(self) -> None:
        while True:
            with self._lock:
                step = self._next() if self._thinking and not self.over else None
                if step is None:
                    self._thread = None
                    self._idle.notify_all()
                    return
                state, trial = step
                self._trying, self._importing = trial is not None, True
            try:
                if trial is None:
                    self._measure(state, started=self._imported)
                else:
                    self._try(state, trial)
            except Exception:  # noqa: BLE001 - what is known stays; the model goes on
                logger.warning("v8: background step failed", exc_info=True)
                self.stats["errors"] += 1
            finally:
                with self._lock:
                    self._trying = self._importing = False
                    self._idle.notify_all()

    def _imported(self) -> None:
        with self._lock:
            self._importing = False
            self._idle.notify_all()

    def _next(self) -> tuple[dict[str, bytes], Trial | None] | None:
        """(state, None): test the model's state; (state, trial): test a combination."""
        state = self.state()
        key = digest(state)
        if key not in self._measured:
            return state, None
        found = self._measured[key]
        if found is None or not self.aside_on or key in self._wins or self.ledger.base_result.green:
            return None  # nothing can do better than a state that passes every test
        if self._trials is None or self._trials[0] != key:
            self._trials = (key, self.ledger.trials(state, found.result, {*self._measured, *self._tried}))
        trial = next(self._trials[1], None)
        return None if trial is None else (state, trial)

    def _try(self, state: dict[str, bytes], trial: Trial) -> None:
        """Run a combination; the model's files are back on disk when this returns, unless
        every visible test passes."""
        began = time.monotonic()
        key = digest(state)
        kept = self.ledger.base_result
        target = min(kept, self._measured[key].result, key=lambda r: r.rank)
        done = False
        self._tried.add(digest(trial.state))
        try:
            self.write(trial.state)
            self.stats["trials"] += 1
            part = self._run(trial.state, sorted(target.names), record=False)
            if part is None or not part.result.compiles or len(part.result.failures) >= len(target.names):
                return
            whole = self._run(trial.state, record=False)
            if whole is None or whole.result.rank >= target.rank:
                return
            with self._lock:
                self._wins[key] = (state, trial, whole)
                self._measured[digest(trial.state)] = whole
                self._news = key
                if whole.result.green and self.green_stop:
                    self.ledger.win(trial, whole.result)
                    self.stats["combined"] += 1
                    self._over(dict(trial.state))
                    done = True
        finally:
            if not done:
                self.write(state)
            self.stats["trial_sec"] += time.monotonic() - began

    # --- the model's thread --------------------------------------------------------------

    def wait(self, *, whole: bool) -> None:
        """Before a tool call: until the files on disk are the model's; `whole`: until the
        Editor is free as well."""
        began = time.monotonic()
        with self._lock:
            self._thinking = False
            self._idle.wait_for(
                lambda: self._thread is None or not (whole or self._trying),
                timeout=self.toolbox.test_timeout + 300,
            )
        self.stats["waited_sec"] += time.monotonic() - began

    def wait_to_edit(self, path: str) -> None:
        """An edit must not land while the Editor reads the files. A scene is read again when a
        test loads it, so a scene edit waits for the end of the run."""
        began = time.monotonic()
        scene = path.lower().endswith(".unity")
        with self._lock:
            self._thinking = False
            self._idle.wait_for(
                lambda: self._thread is None or not (scene or self._trying or self._importing),
                timeout=self.toolbox.test_timeout + 300,
            )
        self.stats["waited_sec"] += time.monotonic() - began

    def after_edits(self) -> str:
        """At the end of a turn that changed a script: does the project compile? "" when it does,
        or when the Editor is busy (the next run will tell)."""
        if not self.compile_check or self.ledger is None or self.over:
            return ""
        with self._lock:
            if self._thread is not None:
                return ""
        state = self.state()
        scripts = self._scripts(state)
        if scripts == self._last_scripts:
            return ""
        self.stats["compile_checks"] += 1
        try:
            errors = self.toolbox.compile_errors_now()
        except Exception:  # noqa: BLE001 - not known; the next run will tell
            logger.warning("v8: compile check failed", exc_info=True)
            return ""
        self._last_scripts = scripts
        self._compiled(state, tuple(errors))
        if not errors:
            self.ledger.edited(True)
            return ""
        found = Measured(Result(errors=tuple(errors)), self.mode)
        self._measured[digest(state)] = found
        self._news = None
        return self._broken(state, found.result)

    def _broken(self, state: dict[str, bytes], result: Result) -> str:
        self.stats["compile_errors"] += 1
        self.ledger.note(diff(self.ledger.base, state), BROKEN, self.ledger.base_result, result)
        text = self.explain(result)
        edit = self.last_edit
        if edit is not None and edit.unbalanced and any(edit.path in error for error in result.errors):
            text += f"\n{messages.braces(edit)}"
        if self.ledger.edited(False):
            return f"{text}\n{self._restore(state)}"
        return text

    def _restore(self, state: dict[str, bytes]) -> str:
        self.write(self._good)
        self._broken_by = None
        return messages.returned(diff(self._good, state))

    def refused_edit(self) -> str:
        """An Edit of a script was refused. On code that does not compile it counts as a try to repair
        it: mp-dev-04 ended twice in a row of refused Edits, for the file was not what the model thought."""
        if not self.compile_check or self.ledger is None or self.over:
            return ""
        state = self.state()
        if self._errors.get(self._scripts(state)) and self.ledger.edited(False):
            return self._restore(state)
        return ""

    def compile_line(self) -> str:
        """"" when the files compile, or when that is not known."""
        if self.over:
            return ""
        errors = self._errors.get(self._scripts(self.state()))
        return messages.compile_state(errors, self._broken_by, self.step) if errors else ""

    def state_note(self, read: dict[str, bytes | None], *, just_told: bool) -> str:
        """The block at the end of the next request. `read`: the files the model has read, as they were
        then; `just_told`: the last tool result already gives the tests. Call it before `think_start`:
        during a combination the files are not the model's."""
        if not self.state_block or self.ledger is None or self.over:
            return ""
        state = self.state()
        tests, failing = "", []
        if not just_told:
            with self._lock:
                found = self._measured.get(digest(state))
            if found is not None and found.result.compiles:
                tests, failing = messages.count(found.result), [short(name) for name, _ in found.result.failures]
            elif found is not None or self._errors.get(self._scripts(state)):
                tests = "the project does not compile"
            else:
                tests = "not run on these files yet"
        outdated = [rel for rel, seen in read.items() if state.get(rel) != seen]
        note = history.state(diff(self.ledger.origin, state), tests, failing, outdated)
        if note:
            self.state_log.append({"step": self.step, "text": note})
        return note

    def explain(self, result: Result) -> str:
        scripts = {
            rel: data.decode("utf-8", "replace").replace("\r\n", "\n")
            for rel, data in self.state().items()
            if rel.endswith(".cs")
        }

        def reflect(**request: str) -> Any:
            answer = self.toolbox._call("unity_reflect", request)
            data = answer.get("data")
            return data if isinstance(data, dict) else {}

        return "Compile errors (tests not run):\n" + compile_help.explain(list(result.errors), scripts, reflect)

    def report(self, *, asked: bool) -> str:
        """The state of the project, once the model has stopped editing. `asked`: it called
        run_tests, so wait for a result; otherwise only a result that is there is told."""
        assert self.ledger is not None
        if asked:
            self.wait(whole=True)  # first: during a combination the files are not the model's
        state = self.state()
        key = digest(state)
        if asked:
            self.stats["asked"] += 1
            if self.over:
                return messages.GREEN
            found = self._measure(state)
            if found is None:
                return "ERROR: the tests could not be run this time. Call run_tests again."
            if self.over:
                return self._green_text(found)
        else:
            with self._lock:
                if self._trying or self._news != key:
                    return ""
                found = self._measured.get(key)
                if found is not None and found.result.green:
                    self._passed(state)
            if found is None:
                return ""
        fresh, self._news = self._news == key, None
        if not found.result.compiles:
            return self._broken(state, found.result) if fresh else self.explain(found.result)
        with self._lock:
            win = self._best_win(found.result)
            told_win = None
            if win is not None and not self.revert and not (win[2].result.green and self.green_stop):
                self._spare, told_win, win = win, win, None
            if win is not None:
                done = self._take(win, state)
            elif self.aside_on:
                done = self.ledger.settle(state, found.result)
            else:
                done = Decision(BROKEN if not found.result.compiles else "same", state, found.result, diff(state, state))
        self._trials = None  # what is set aside may have changed: new combinations
        if digest(done.state) != key:
            self.wait(whole=False)
            self.write(done.state)
        if done.result.compiles:
            self._good, self._broken_by = dict(done.state), None
        shown = self._measured.get(digest(done.state)) or found
        if told_win is None and not fresh and not done.change and not done.combined and self.told == done.result:
            return f"{self.toolbox.failing(shown, self._first_of(shown))}\n{messages.unchanged(done.result)}"
        text = messages.decision(done, self.told, self.ledger.origin_result, found.result)
        if done.change and self.full_report and not done.combined and (ran := messages.changed_lines(done.change, found.methods)):
            text += f"\n{ran}"
        if told_win is not None:
            text += f"\n{messages.also_tested(told_win[1], told_win[2].result)}"
        self.told = done.result
        taken_out = digest(done.state) != key and not done.combined
        return self.describe(shown, text, tested=found if taken_out else None)

    def _best_win(self, result: Result) -> tuple[dict[str, bytes], Trial, Measured] | None:
        """The best combination so far that beats this result and the kept state."""
        limit = min(result.rank, self.ledger.base_result.rank)
        wins = [w for w in self._wins.values() if w[2].result.rank < limit]
        self._wins.clear()
        return min(wins, key=lambda w: w[2].result.rank) if wins else None

    def _spare_win(self, result: Result) -> tuple[dict[str, bytes], Trial, Measured] | None:
        """The combination told in this chat, if it still beats everything the chat has reached."""
        win, self._spare = self._spare, None
        limit = min(result.rank, self.ledger.best_result.rank)
        return win if win is not None and win[2].result.rank < limit else None

    def _take(self, win: tuple[dict[str, bytes], Trial, Measured], state: dict[str, bytes]) -> Decision:
        self.stats["combined"] += 1
        return self.ledger.win(win[1], win[2].result, later=diff(win[0], state))

    def current(self) -> Measured:
        """What is known of the state the round starts from."""
        assert self.ledger is not None and self.first is not None
        return self._measured.get(digest(self.ledger.base)) or self.first

    def _green_text(self, found: Measured) -> str:
        return f"{self.toolbox.failing(found)}\n{messages.GREEN}"

    def _first_of(self, found: Measured) -> str | None:
        """The failing test to work on: the same one while it fails; else one whose failure is an
        exception, else one of the largest group with the same message."""
        names = [name for name, _ in found.result.failures]
        if self._target in names or not names:
            return self._target if names else None
        said: dict[str, list[str]] = {}
        for name, message in found.result.failures:
            said.setdefault(message[:300], []).append(name)
        groups = sorted(said.items(), key=lambda g: ("[Exception]" not in g[0], -len(g[1])))
        self._target = groups[0][1][0]
        return self._target

    def describe(self, found: Measured, note: str = "", tested: Measured | None = None) -> str:
        """Failing tests, the harness's note, and new facts. `tested`: the
        run with a change that was taken out; its tests are shown, for they say what the change did."""
        first = self._first_of(found)
        rows = [self.toolbox.failing(tested or found, first)]
        if note:
            rows.append(note)
        if found.items:
            self.toolbox.mark_lines(found)
            fresh = [fact for fact in self.toolbox.facts(found) if fact not in self._told_facts]
            self._told_facts.update(fresh)
            if fresh:
                rows.append("Measured in the project:")
                rows += [f"- {fact}" for fact in fresh]
        return "\n".join(rows)

    # --- rounds ------------------------------------------------------------------------

    def finish_round(self, time_left: float) -> bool:
        """After the model has stopped: test what is untested, try what is untried, and leave
        the best state on disk. True when every visible test passes. Without `green_stop` that is the
        model's last state that passed them all: it may have cleaned up after the first one. Without
        `best` the model's files stay, and True only says that there is no next round."""
        assert self.ledger is not None
        self.wait(whole=True)
        if not self.best:
            found = self._measure(self.state())  # for the record: the files stay as they are
            self.left_failing = len(found.result.failures) if found is not None else None
            return True
        until = time.monotonic() + min(max(time_left, 0.0), FINISH_TRIALS_SEC)
        if not self.over:
            state = self.state()
            found = self._measure(state)
            if found is not None and found.result.compiles and not self.over and self.last_green is None:
                win = self._best_win(found.result)
                while win is None and self.aside_on and not self.over and time.monotonic() < until:
                    step = self._next()
                    if step is None or step[1] is None:
                        break
                    self._try(*step)
                    win = self._best_win(found.result)
                if not self.over:
                    win = win or self._spare_win(found.result)
                    if win is not None:
                        self._take(win, state)
                    elif self.aside_on:
                        self.ledger.settle(state, found.result)
        done = self.green if self.green is not None else self.last_green
        self.write(done if done is not None else self.ledger.best)
        return done is not None or (self.ledger.best_result.green and not self.ledger.origin_result.green)

    def polish(self, deadline: float | None) -> list[str]:
        """Every visible test passes: files whose change the result does not need go back."""
        minimality = self.toolbox.minimality
        if minimality is None or self.green is None:
            return []
        minimality.deadline = deadline
        try:
            verdict = minimality.check(self.mode)
        except Exception:  # noqa: BLE001 - the green state stays
            logger.warning("v8: polish failed", exc_info=True)
            self.write(self.green)
            return []
        return list(verdict.files) if verdict is not None and verdict.restored else []

    def next_round(self) -> None:
        """A new chat on the best state."""
        assert self.ledger is not None
        state = self.ledger.next_round()
        found = None
        if state != self.ledger.best:
            self.write(state)
            found = self._measured.get(digest(state)) or self._run(state)
            self._measured[digest(state)] = found
        self.ledger.start_from(state, found.result if found is not None else None)
        self.write(self.ledger.base)
        self._good, self._broken_by, self.last_edit, self.step = dict(self.ledger.base), None, None, 0
        self.told = self.ledger.base_result
        self._told_facts.clear()
        self._news = self._trials = self._spare = None
        self._wins.clear()

    def record(self) -> dict[str, Any]:
        ledger = self.ledger
        rounded = {k: round(v, 1) if isinstance(v, float) else v for k, v in self.stats.items()}
        if ledger is None:
            return rounded
        return {
            **rounded,
            "ledger": dict(ledger.stats),
            "set_aside": [", ".join(p.paths) for p in ledger.aside],
            "failing_first": len(ledger.origin_result.failures),
            "failing_best": len(ledger.best_result.failures),
            "total": ledger.origin_result.total,
            "green_sec": self.green_sec,
            "state_log": list(self.state_log),
            "reconnects": getattr(self.toolbox, "reconnects", 0),
            "reconnect_sec": round(getattr(self.toolbox, "reconnect_sec", 0.0), 1),
        }
