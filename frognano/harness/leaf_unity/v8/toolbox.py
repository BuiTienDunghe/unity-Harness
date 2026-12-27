"""The Unity side of v8: one measured run of the visible tests, and facts about a failure."""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from frognano.harness.leaf_unity import consistency
from frognano.harness.leaf_unity import toolbox as tb
from frognano.harness.leaf_unity.feedback import parse_counterexample, render_test_feedback
from frognano.harness.leaf_unity.toolbox import UnityToolbox
from frognano.harness.leaf_unity.v8.ledger import Result, logged
from frognano.unity import yaml_edits as ye

logger = logging.getLogger(__name__)

MAX_FACTS = 3
MAX_LOGS = 3  # failing tests whose log is shown
MAX_LOGGED = 12  # values per test
MAX_OUTPUT = 40  # last lines a test printed; what is left out is said
# Findings that compare code with other code: 0 of 9 were right on the v7 exam logs.
_GUESSES = frozenset({"code_peers"})
_EMPTY = re.compile(r"(\w+) is \{fileID: 0\} \(empty\) on (\w+) of '[^']*' in (\S+?):(\d+)")


@dataclass(frozen=True)
class Measured:
    result: Result
    mode: str
    items: tuple[dict[str, Any], ...] = field(default=(), compare=False)
    seconds: float = 0.0
    # How often each line of the scripts ran in the failing tests of this run (line_notes.Method).
    methods: tuple[Any, ...] = field(default=(), compare=False)


RECONNECT_SEC = 120.0  # the Editor drops its connection while it loads changed scripts
RECONNECT_AGAIN_SEC = 10.0  # once it has stayed away that long
_RECONNECT_POLL_SEC = 2.0


def _gone(answer: dict[str, Any]) -> bool:
    """The call reached no Editor, so it did nothing and can be sent again."""
    text = str(answer)
    return len(text) < 1000 and "no unity editor instances found" in text.lower()


class V8Toolbox(UnityToolbox):
    reconnects, reconnect_sec, _away = 0, 0.0, False

    def _call(self, name: str, arguments: dict[str, Any], *, timeout: float | None = None) -> dict[str, Any]:
        """v8-tech, mp-dev-04: four test runs were lost in the seconds the Editor was away."""
        answer = super()._call(name, arguments, timeout=timeout)
        if not _gone(answer):
            self._away = False
            return answer
        began = time.monotonic()
        limit = RECONNECT_AGAIN_SEC if self._away else RECONNECT_SEC
        while _gone(answer) and time.monotonic() - began < limit:
            time.sleep(_RECONNECT_POLL_SEC)
            answer = super()._call(name, arguments, timeout=timeout)
        self._away = _gone(answer)
        self.reconnects += 1
        self.reconnect_sec += time.monotonic() - began
        logger.warning("v8: no Editor for %.0f s (%s)%s", time.monotonic() - began, name, ", still none" if self._away else "")
        return answer

    # Set when the last import of changed scripts was seen to compile them.
    checked_compile = True

    def compile_errors_now(self) -> list[str]:
        """Import the files as they are and give the compile errors."""
        self._import(scripts_changed=True)
        return [self._localize(line) for line in self._compile_errors()]

    def _import(self, *, scripts_changed: bool) -> None:
        since = int(time.time() * 1000) - 50
        self._dirty = True
        self._sync_warning = None
        self._sync()
        if self._sync_warning:
            self._sync_warning = None
            self._resync_now(time.monotonic() + tb._READY_WAIT_SEC)
        elif scripts_changed and not self._compiled_since(since):
            # The refresh came back before the scripts were compiled (or nothing had to be).
            self._resync_now(time.monotonic() + tb._READY_WAIT_SEC)

    def _compiled_since(self, since: int) -> bool:
        state = self._editor_state() or {}
        done = (state.get("compilation") or {}).get("last_compile_finished_unix_ms")
        return isinstance(done, int) and done >= since

    def measure(
        self,
        mode: str,
        names: list[str] | None = None,
        *,
        scripts_changed: bool = True,
        started: Callable[[], None] | None = None,
        record: bool = True,
    ) -> Measured | None:
        """One run of the visible tests (or of `names`) on the files as they are; None when it
        could not be measured. `started` is called once the files are read and the tests run.
        `record`: keep what ran and what the console said (the agent's own state, whole run)."""
        begun = time.monotonic()
        self._import(scripts_changed=scripts_changed)
        errors = [self._localize(line) for line in self._compile_errors()]
        if errors:
            return Measured(Result(errors=tuple(errors)), mode, seconds=time.monotonic() - begun)
        request: dict[str, Any] = {"mode": mode, "include_failed_tests": True}
        if names:
            request["test_names"] = list(names)
        if mode == "PlayMode":
            request["init_timeout"] = 120000
        self._full_run = record and not names
        if self.console_frames and self._full_run:
            self._call("read_console", {"action": "clear"})
        job = self._start(mode, request)
        if started is not None:
            started()
        data = self._finish(job) if job else None
        if data is None:
            return None
        if self._full_run:
            self._run_console = self._console_error_rows() if self.console_frames else None
            self._take_lines()
        summary = (data.get("result") or {}).get("summary") or {}
        items = [
            item
            for item in (data.get("result") or {}).get("results") or []
            if str(item.get("state", "")).startswith("Failed")
        ]
        failed = max(int(summary.get("failed", len(items)) or 0), len(items))
        if failed > len(items):
            return None  # failures without their names: nothing to compare
        result = Result(
            failures=tuple(
                sorted((str(i.get("fullName") or i.get("name") or "?"), str(i.get("message") or "")) for i in items)
            ),
            total=int(tb._total(data) or 0),
        )
        if not result.failures and self._compile_errors():
            return None  # errors that came during the run: it used old assemblies
        ran: tuple[Any, ...] = ()
        if self._full_run and self.line_notes is not None and result.failures:
            ran = tuple(method for methods in self.line_notes.by_file.values() for method in methods)
        return Measured(result, mode, tuple(items), time.monotonic() - begun, ran)

    def _start(self, mode: str, request: dict[str, Any]) -> str | None:
        for _ in range(tb._PROBE_START_TRIES):
            answer = self._call("run_tests", request)
            job = (answer.get("data") or {}).get("job_id") if tb._ok(answer) else None
            if job:
                return str(job)
            error = tb._error(answer).lower()
            if "running" in error:
                self._call("run_tests", {"mode": mode, "clear_stuck": True})
            elif "busy" in error:
                time.sleep(3.0)
            else:
                logger.warning("v8: tests not started: %s", error)
                return None
        return None

    def _finish(self, job: str) -> dict[str, Any] | None:
        until = time.monotonic() + self.test_timeout
        while True:
            answer = self._call(
                "get_test_job",
                {"job_id": job, "wait_timeout": 30, "include_failed_tests": True},
                timeout=90,
            )
            data = answer.get("data") or {}
            if data.get("error") or not tb._ok(answer):
                logger.warning("v8: test run lost: %s", data.get("error") or tb._error(answer))
                return None
            if data.get("status") in tb._FINISHED:
                return data
            if time.monotonic() >= until:
                return None

    # --- what a failing run says -------------------------------------------------------

    full_report = True  # everything the tests give; False: at most MAX_LOGS logs, no output, no functions

    def failing(self, measured: Measured, first: str | None = None) -> str:
        """The failing tests: what each expects and what happened; `first` on top."""
        examples = []
        ordered = sorted(measured.items, key=lambda i: str(i.get("fullName") or i.get("name")) != first)
        for item in ordered:
            stack = str(item.get("stackTrace") or "")
            frame = self._localize(tb._first_project_frame(stack))
            found = None if frame else consistency.project_frame(stack)
            if found:
                frame = f"{found[0]} in {found[1]}:{found[2]}"
            examples.append(
                parse_counterexample(
                    test_name=short(str(item.get("fullName") or item.get("name") or "?")),
                    message=str(item.get("message") or ""),
                    stack_trace="",
                    project_frame=frame,
                )
            )
        total, failed = measured.result.total, len(measured.result.failures)
        text, _ = render_test_feedback(
            condition="F2", mode=measured.mode, total=total, passed=total - failed, failed=failed, counterexamples=examples
        )
        if getattr(self, "full_report", True):
            return self._localize("\n".join([text, *test_details(ordered, measured.methods)]))
        # What the tests themselves logged about the game when they failed.
        seen = set()
        for item in ordered:
            state = logged(str(item.get("message") or ""))
            if state and state not in seen and len(seen) < MAX_LOGS:
                seen.add(state)
                name = short(str(item.get("fullName") or item.get("name") or "?"))
                text += f"\nLogged when {name} failed: " + ", ".join(f"{k} = {v}" for k, v in state[:MAX_LOGGED])
        return self._localize(text)

    def mark_lines(self, measured: Measured) -> None:
        """unity.line_runs: choose the lines a later Read will mark; nothing is said about them here."""
        if self.line_notes is None:
            return
        try:
            graph = self._get_graph()
            examples = [
                parse_counterexample(
                    test_name=short(str(i.get("fullName") or i.get("name") or "?")),
                    message=str(i.get("message") or ""),
                    stack_trace=str(i.get("stackTrace") or ""),
                    project_frame=self._localize(tb._first_project_frame(str(i.get("stackTrace") or ""))),
                )
                for i in measured.items
            ]
            self._order_scripts(graph, examples)
            self.line_notes.section(self._code_order)
        except Exception:  # noqa: BLE001 - a hint must never break the episode
            logger.warning("v8: lines not marked", exc_info=True)

    def facts(self, measured: Measured) -> list[str]:
        """At most three things measured in the project that bear on these failures."""
        failures = [
            consistency.Failure(
                short(str(i.get("fullName") or i.get("name") or "?")),
                str(i.get("message") or ""),
                str(i.get("stackTrace") or ""),
            )
            for i in measured.items
        ]
        try:
            model = self.project_model()
            found = consistency.check(model, failures, self.context, fixes=self.finding_fixes, strict=self.strict_checks)
        except Exception:  # noqa: BLE001 - a hint must never break the episode
            logger.warning("v8: checks failed", exc_info=True)
            return []
        out = []
        for finding in [f for f in found if f.kind not in _GUESSES][:MAX_FACTS]:
            text = finding.text
            for name, cls, rel, _line in _EMPTY.findall(text)[:2]:
                offer = reference_candidates(model, cls, name, rel)
                if offer:
                    text += f" {offer}"
            if finding.template:
                text += f"\n{finding.template}"
            out.append(self._localize(text))
            self.checks[finding.kind] = self.checks.get(finding.kind, 0) + 1
        return out


def test_details(items: list[dict[str, Any]], methods: tuple[Any, ...]) -> list[str]:
    """What else the failing tests gave: the values they logged, the functions they name and how often
    those ran, the whole message and stack of an exception, and what was printed."""
    logs: dict[tuple[tuple[str, str], ...], list[str]] = {}
    named: dict[tuple[str, ...], list[str]] = {}
    rest: list[str] = []
    for item in items:
        name = short(str(item.get("fullName") or item.get("name") or "?"))
        message, stack = str(item.get("message") or ""), str(item.get("stackTrace") or "")
        found = parse_counterexample(test_name=name, message=message, stack_trace=stack, project_frame="")
        state = logged(message)
        if state:
            logs.setdefault(state, []).append(name)
        if found.rules:
            named.setdefault(found.rules, []).append(name)
        if found.is_exception:
            whole = " ".join(message.split())
            if len(whole) > len(found.raw_message):
                rest.append(f"Whole message of {name}: {whole}")
            frames = [" ".join(line.split()) for line in stack.splitlines() if "Assets/" in line.replace("\\", "/")]
            if len(frames) > 1:
                rest += [f"Stack of {name}, project code:", *(f"  {frame}" for frame in frames)]
        printed = [line for line in str(item.get("output") or "").splitlines() if line.strip()]
        if printed:
            left = len(printed) - MAX_OUTPUT
            rest.append(f"Printed during {name}{f' (last {MAX_OUTPUT} lines, {left} before them)' if left > 0 else ''}:")
            rest += [f"  {line}" for line in printed[-MAX_OUTPUT:]]
    out = [f"Logged when {', '.join(names)} failed: " + ", ".join(f"{k} = {v}" for k, v in state) for state, names in logs.items()]
    by_name = {method.name: method for method in methods}
    for rules, names in named.items():
        out.append(f"Functions named by {', '.join(names)}: " + "; ".join(function_runs(rule, by_name.get(rule)) for rule in rules) + ".")
    return out + rest


def times(count: int) -> str:
    return f"{count} time{'' if count == 1 else 's'}"


def function_runs(name: str, method: Any | None) -> str:
    """"HealthModel.TakeDamage (Assets/Scripts/Core/HealthModel.cs:23) ran 0 times in the failing tests"."""
    if method is None:
        return name
    return f"{name} ({method.file}:{method.first}) ran {times(method.calls)} in the failing tests"


def short(name: str) -> str:
    return name.rsplit(".", 1)[-1]


def reference_candidates(model: consistency.ProjectModel, cls: str, field_name: str, rel: str) -> str:
    """The objects in `rel` that an empty reference field can hold, by the field's C# type."""
    scripts = {Path(path).stem: text for path, text in model.scripts().items()}
    declared = re.search(rf"\b([A-Z]\w*)\s+{re.escape(field_name)}\s*(?:=[^;]*)?;", scripts.get(cls, ""))
    if not declared:
        return ""
    wanted = declared.group(1)
    kinds = {wanted}
    for _ in range(4):  # classes that derive from it
        kinds |= {
            name
            for name, text in scripts.items()
            if (m := re.search(rf"\bclass\s+{re.escape(name)}\s*:\s*([\w.]+)", text)) and m.group(1).split(".")[-1] in kinds
        }
    offers = []
    for doc in ye.documents(model.text(rel) or ""):
        kind = doc.type
        if kind == "MonoBehaviour":
            script = consistency._SCRIPT.search(doc.text)
            path = model.guids.path(script.group(1)) if script else None
            kind = Path(path).stem if path else ""
        if kind in kinds:
            offers.append(f"{{fileID: {doc.file_id}}} ({kind})")
    if not offers or len(offers) > 4:
        return ""
    return f"{field_name} is of type {wanted}; in {rel} the objects of that type are: {', '.join(offers)}."
