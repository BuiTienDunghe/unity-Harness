"""Executes the Leaf-Unity tools against an MCP for Unity session.

Every tool returns an observation string and never raises: Leaf treats an
exception from a tool as a harness failure and the runner would retry the whole
episode. Only the names in `UNITY_TOOL_NAMES` are handled, each with a fixed
set of parameters, so a model cannot reach other server tools through here.
"""

from __future__ import annotations

import json
import logging
import math
import re
import time
from pathlib import Path
from typing import Any, Protocol

from frognano.harness.leaf_unity import (
    consistency,
    console_frames,
    edit_guidance,
    error_hints,
    locate,
)
from frognano.harness.leaf_unity.note_budget import NoteBudget
from frognano.harness.leaf_unity.code_asset_graph import CodeAssetGraph
from frognano.harness.leaf_unity.green_minimality import (
    GreenMinimality,
    Verdict,
    note_for,
    revert_note,
)
from frognano.harness.leaf_unity.feedback import (
    FEEDBACK_CONDITIONS,
    parse_counterexample,
    render_test_feedback,
)
from frognano.harness.leaf_unity.prefab_fields import (
    REPAIR_MARK,
    GuidIndex,
    describe_object,
    serialized_field_hint,
    similar_prefabs,
)
from frognano.harness.leaf_unity.harmful_edits import HarmfulEdits
from frognano.harness.leaf_unity.line_notes import LineNotes
from frognano.harness.leaf_unity.refuted_edits import RefutedEdits, green_again_note, signature
from frognano.harness.leaf_unity.tools import UNITY_TOOL_NAMES

logger = logging.getLogger(__name__)

_MAX_OBSERVATION = 4000
_F4_HEADER = "Likely locations across code and assets (most likely first):"
_F4_HEADER_AFTER_CHECKS = (
    "Likely locations across code and assets (ranked by word overlap with the failure; "
    "less certain than the checks above):"
)
_MAX_FAILURES = 8
# A failure message is cut to this length. A keypoint line (KEYPOINT_FAILED
# {json}) is kept whole up to the second limit: its actual value and the
# game state come last, and 400 characters cut them off (P2 check, 2026-12-05).
_MAX_MESSAGE = 400
_MAX_KEYPOINT_MESSAGE = 1500
_KEYPOINT_MARKER = "KEYPOINT_FAILED"
_MAX_OBJECTS = 5
_MAX_TEST_NAMES = 30
# read_console asks Unity for this many more messages than the agent wants:
# Unity counts the noise below against the limit before it is dropped here.
_CONSOLE_SLACK = 50
_FINISHED = frozenset({"succeeded", "failed", "cancelled"})
# The bridge drops for a moment on every domain reload. "Available: none" is
# the server's documented answer for a call that never reached Unity, so any
# call may be repeated after it. The other texts are a guess at the same
# situation and are only trusted for calls that change nothing.
_NOT_DELIVERED = ("available: none",)
_PROBABLY_NOT_DELIVERED = ("not connected", "no unity", "reloading")
_READ_ONLY = frozenset(
    {"read_console", "find_gameobjects", "unity_reflect", "validate_script"}
)
_READ_ONLY_ACTIONS = frozenset({"get_info", "get_hierarchy", "list_groups"})
# v5 (unity.new_failure_note): manage_* actions that change the project.
_MUTATING_ACTIONS = frozenset({"modify_contents", "add", "remove", "set_property"})
_COMPILE_ERROR = re.compile(r"error CS\d+")
# v61 (unity.green_minimality): retries of the probes' refresh and test start.
_RESYNC_TRIES = 4
_RESYNC_WAIT_SEC = 5.0
_RESYNC_RETRY = ("busy", "tests_running", "timed out", "timeout", "retry", "reloading")
_PROBE_START_TRIES = 5
_PROBE_BUSY_WAIT_SEC = 10.0
_PROBE_MIN_RUN_SEC = 20.0
_READY_WAIT_SEC = 120.0
_READY_POLL_SEC = 1.0
_READY_POLLS = 200
# Blocking reasons of mcpforunity://editor/state that mean busy ("stale_status" does not: the
# snapshot is not rebuilt while nothing changes).
_BUSY_REASONS = frozenset({"compiling", "domain_reload", "running_tests", "asset_refresh"})
# Console lines that say nothing about the project: every batchmode Editor
# started with -nographics logs the first; MCP for Unity prefixes all of its own
# messages with the second (one gives the host OS and the bridge port); the
# harness's Boot package logs the third.
_HARNESS_NOISE = ("GfxDevice renderer is null", "MCP-FOR-UNITY", "[LeafUnityBoot]")
# unity.console_frames: entries asked for (the oldest first, so those of start-up are among them).
_CONSOLE_FRAME_ENTRIES = 300


def _console_rows(result: dict[str, Any]) -> list[Any]:
    data = result.get("data")
    if isinstance(data, dict):
        data = data.get("items") or data.get("lines") or []
    return list(data or [])
_TRANSFORM_NOISE = frozenset(
    {"right", "up", "forward", "eulerAngles", "localEulerAngles", "instanceID"}
)


class UnitySessionLike(Protocol):
    workspace: Any
    repo_path: str

    def call(self, name: str, arguments: dict[str, Any], *, timeout: float) -> str: ...

    def read(self, uri: str, *, timeout: float) -> str: ...


class UnityToolbox:
    names = UNITY_TOOL_NAMES

    def __init__(
        self,
        session: UnitySessionLike,
        *,
        open_scene: str | None = None,
        tool_timeout_sec: int = 120,
        test_timeout_sec: int = 300,
        feedback: str | None = None,
        localize_top_k: int = 5,
        tool_repair: bool = False,
        error_hints: bool = False,
        consistency: bool = False,
        finding_fixes: bool = False,
        strict_checks: bool = False,
        new_failure_note: bool = False,
        pass_note: bool = False,
        localize_text_fixes: bool = False,
        anomaly_peer_filter: bool = False,
        green_minimality: bool = False,
        green_minimality_revert: bool = False,
        strip_unstable_fields: bool = False,
        locate_answers: bool = False,
        undo_refuted: bool = False,
    ) -> None:
        if feedback is not None and feedback.strip().upper() not in FEEDBACK_CONDITIONS:
            raise ValueError(
                f"feedback must be one of {FEEDBACK_CONDITIONS} or None, got {feedback!r}"
            )
        self.session = session
        self.open_scene = open_scene
        self.tool_timeout = tool_timeout_sec
        self.test_timeout = test_timeout_sec
        self.feedback = feedback.strip().upper() if feedback else None
        self.localize_top_k = max(int(localize_top_k), 1)
        # v3 M2: repaired or annotated manage_prefabs calls, by kind.
        self.tool_repair = bool(tool_repair)
        self.repairs: dict[str, int] = {}
        # v4 P2: hints shown on failed manage_* calls, by kind (error_hints.py).
        self.error_hints = bool(error_hints)
        self.hints: dict[str, int] = {}
        self._objects: error_hints.ObjectIndex | None = None
        # unity.locate_answers (locate.py): where a thing is, when a tool finds nothing.
        self.locator = (
            locate.Locator(Path(str(self.session.workspace))) if locate_answers else None
        )
        if self.locator is not None:
            self._objects = self.locator.index  # hints name only files the game uses
        # v4 P1/P3/P4: checks of the project against itself under a failing test run
        # (consistency.py): findings shown, by kind, and the runs that showed any.
        self.consistency = bool(consistency)
        # unity.localize_text_fixes: F4's graph fixes its text processing (code_asset_graph.py).
        self.localize_text_fixes = bool(localize_text_fixes)
        self.anomaly_peer_filter = bool(anomaly_peer_filter)
        self.checks: dict[str, int] = {}
        self.check_runs = 0
        self._model: consistency.ProjectModel | None = None
        self._clip_extra = 0
        # v5 (edit_guidance.py): fixes in the checks' findings and the stricter checks
        # (both need consistency); the agent's changes between full test runs and the
        # failures that first appear after them; a note when every visible test passes.
        self.finding_fixes = bool(finding_fixes) and self.consistency
        self.strict_checks = bool(strict_checks) and self.consistency
        self.fixes_shown = 0
        self.changes = edit_guidance.ChangeLog() if new_failure_note else None
        self.pass_note = bool(pass_note)
        self.pass_notes = 0
        self._full_run = False
        # The agent's changes so far, and their number at the last full run that failed: the
        # pass note needs a change after a failing run (never the pretest, never a run the
        # agent's edits had nothing to do with).
        self._changes_total = 0
        self._changes_at_failure: int | None = None
        # v61 (unity.green_minimality): on a green full run after a failing one of the same
        # mode, with >= 2 changed files, extra runs with changed files put back to their original
        # text, cumulatively (green_minimality.py); with unity.green_minimality_revert the
        # unneeded files stay restored.
        self.minimality: GreenMinimality | None = None
        self.minimality_notes = 0
        # Modes with a failing full run so far (the pretest included).
        self._failed_modes: set[str] = set()
        # Set by the extension: the agent's turns after the current one (None: unknown).
        self.turns_left: Any = None
        # v61 (unity.strip_unstable_fields): runtime fields that return garbage memory.
        self.strip_unstable_fields = bool(strip_unstable_fields)
        if green_minimality:
            self.minimality = GreenMinimality(
                Path(str(self.session.workspace)),
                self._probe_green,
                self._resync_now,
                revert=bool(green_minimality_revert),
            )
        # unity.undo_refuted: edits that a failing run has refuted go back (refuted_edits.py).
        self.refuted = (
            RefutedEdits(
                Path(str(self.session.workspace)), self._probe_green, self._resync_now
            )
            if undo_refuted
            else None
        )
        # The task's bug report, set by the extension: it decides which code-peer
        # findings are relevant.
        self.context = ""
        # unity.console_frames (console_frames.py), set by the extension.
        self.console_frames = False
        self._run_console: list[Any] | None = None
        # Messages and stacks of the failing tests of the last whole-mode run; None before one
        # and after a passing one.
        self._failures_text: str | None = None
        self.console_frame_stats = {"runs": 0, "sections": 0, "shared": 0, "reads": 0}
        # unity.line_runs (line_notes.py), set by the extension: which lines ran in the failing
        # tests of the last whole-mode run, and the scripts in F4's order for them.
        self.line_notes: LineNotes | None = None
        # unity.undo_harmful (harmful_edits.py), set by the extension.
        self.harmful: HarmfulEdits | None = None
        # unity.clear_notes, set by the extension: what the harness did is not listed as a change of the agent's.
        self.clear_notes = False
        # vf-hehe flags, set by the extension (all off by default).
        self.peers_override_only = False
        self.real_editor_state = False
        self.note_budget: NoteBudget | None = None
        self.last_full: dict[str, dict[str, Any]] = {}
        self.end_compile_errors: list[str] = []  # of the project as an attempt left it (visible_failures)
        self._code_order: list[str] = []
        # The container may have written files Unity has not imported yet.
        self._dirty = True
        # Set when the Editor could not reload the scene; shown with the next
        # observation.
        self._sync_warning: str | None = None
        self.calls = 0
        self._guids: GuidIndex | None = None
        self._graph: CodeAssetGraph | None = None
        self.localized_runs: list[dict[str, Any]] = []

    @property
    def tracks_changes(self) -> bool:
        return self.changes is not None or self.pass_note

    def note_change(self, description: str, *, by_harness: bool = False) -> None:
        """v5: one change by the agent (Edit/Write from the environment, manage_* here)."""
        self._changes_total += 1
        if self.changes is not None and not (by_harness and self.clear_notes):
            self.changes.record(description)

    # --- lifecycle -------------------------------------------------------

    def prepare(self) -> None:
        """Enable the server's test and reflection tools; they are off by default."""
        for group in ("testing", "docs"):
            self._call("manage_tools", {"action": "activate", "group": group})
        self._sync()

    def mark_dirty(self) -> None:
        self._dirty = True
        self._invalidate_graph()

    def close(self) -> None:
        self._invalidate_graph()

    def _invalidate_graph(self) -> None:
        self._guids = None
        if self._graph is not None:
            try:
                self._graph.close()
            except Exception:  # noqa: BLE001
                pass
            self._graph = None

    def _get_graph(self) -> CodeAssetGraph | None:
        if self._graph is not None:
            return self._graph
        project = Path(str(self.session.workspace))
        if not (project / "Assets").is_dir():
            return None
        try:
            self._graph = CodeAssetGraph(
                project,
                open_scene=self.open_scene,
                shared_anomalies=self.consistency,
                text_fixes=self.localize_text_fixes,
                anomaly_peer_filter=self.anomaly_peer_filter,
            )
        except Exception:  # noqa: BLE001
            logger.warning("Could not build CodeAssetGraph", exc_info=True)
            self._graph = None
        return self._graph

    # --- dispatch --------------------------------------------------------

    def execute(self, name: str, arguments: dict[str, Any]) -> str:
        handler = {
            "run_tests": self._run_tests,
            "read_console": self._read_console,
            "find_gameobjects": self._find_gameobjects,
            "manage_prefabs": self._manage_prefabs,
            "manage_components": self._manage_components,
            "unity_reflect": self._unity_reflect,
            "validate_script": self._validate_script,
        }.get(name)
        if handler is None:
            return f"ERROR: unknown Unity tool {name!r}"
        self.calls += 1
        self._clip_extra = 0
        try:
            self._sync()
            observation = handler(arguments if isinstance(arguments, dict) else {})
            if self._sync_warning:
                observation = f"{self._sync_warning}\n{observation}"
                self._sync_warning = None
        except Exception as exc:  # noqa: BLE001 - see the module docstring
            logger.warning("Unity tool %s failed", name, exc_info=True)
            observation = f"ERROR: Unity tool failed: {type(exc).__name__}: {exc}"
        if (
            self.tracks_changes
            and name in ("manage_prefabs", "manage_components")
            and isinstance(arguments, dict)
            and str(arguments.get("action") or "") in _MUTATING_ACTIONS
            and not observation.lstrip().startswith("ERROR")
        ):
            self.note_change(edit_guidance.describe_tool_change(name, arguments))
        # The checks' section (unity.consistency) comes on top of the usual budget, so
        # that it never pushes the failures or F4's list out.
        return _clip(self._localize(observation), _MAX_OBSERVATION + self._clip_extra)

    def project_model(self) -> consistency.ProjectModel:
        """The project's prefabs, scenes, scripts and name tables (consistency.py), parsed
        per file and kept while the file is unchanged."""
        if self._model is None:
            self._model = consistency.ProjectModel(Path(str(self.session.workspace)))
        return self._model

    def _checks(self, failed_items: list[dict[str, Any]]) -> str:
        """v4: the checks' section for a failing run, or "" (unity.consistency)."""
        if not self.consistency or not failed_items:
            return ""
        try:
            failures = [
                consistency.Failure(
                    str(item.get("fullName") or item.get("name") or "?").rsplit(".", 1)[
                        -1
                    ],
                    str(item.get("message") or ""),
                    str(item.get("stackTrace") or ""),
                )
                for item in failed_items
            ]
            findings = consistency.check(
                self.project_model(),
                failures,
                self.context,
                fixes=self.finding_fixes,
                strict=self.strict_checks,
                peers_override_only=self.peers_override_only,
            )
            section = consistency.render(findings)
        except Exception:  # noqa: BLE001 - a hint must never break the episode
            logger.warning("consistency checks failed", exc_info=True)
            return ""
        if section:
            self.check_runs += 1
            shown = section.count("\n- ")
            for finding in findings[:shown]:
                self.checks[finding.kind] = self.checks.get(finding.kind, 0) + 1
            self.fixes_shown += section.count(" Fix (")
        return section

    # --- tools -----------------------------------------------------------

    def _run_tests(self, arguments: dict[str, Any]) -> str:
        mode = arguments.get("mode")
        if mode not in ("EditMode", "PlayMode"):
            mode = "EditMode"
        # Unity keeps running the last good assemblies while scripts fail to
        # compile, so a test run would report stale results.
        errors = self._compile_errors()
        if errors:
            return "Compile errors (tests not run):\n" + "\n".join(errors[:10])
        request: dict[str, Any] = {"mode": mode, "include_failed_tests": True}
        names = arguments.get("test_names")
        if isinstance(names, str):
            names = [names]
        # In F0 (PASS/FAIL only), test_names filtering is disabled so the agent
        # cannot probe individual test names to reconstruct which test failed.
        if self.feedback != "F0" and isinstance(names, list) and names:
            request["test_names"] = [str(item) for item in names]
        # v5 notes (new failures, all passing) look at runs of the whole mode only.
        self._full_run = "test_names" not in request
        if mode == "PlayMode":
            request["init_timeout"] = 120000
        if self.console_frames and self._full_run:
            # unity.console_frames: what the console holds after the run was logged during it.
            self._call("read_console", {"action": "clear"})
        started = self._call("run_tests", request)
        if not _ok(started) and "running" in _error(started).lower():
            self._call("run_tests", {"mode": mode, "clear_stuck": True})
            started = self._call("run_tests", request)
        job_id = (started.get("data") or {}).get("job_id")
        if not _ok(started) or not job_id:
            return f"ERROR: could not start tests: {_error(started)}"
        deadline = time.monotonic() + self.test_timeout
        while True:
            status = self._call(
                "get_test_job",
                {"job_id": job_id, "wait_timeout": 30, "include_failed_tests": True},
                timeout=90,
            )
            data = status.get("data") or {}
            if data.get("status") in _FINISHED or data.get("error"):
                if (
                    "test_names" in request
                    and not data.get("error")
                    and not _total(data)
                ):
                    return self._no_match(mode, request["test_names"])
                # unity.console_frames: taken now, before any probe run of the harness logs more.
                self._run_console = (
                    self._console_error_rows()
                    if self.console_frames and self._full_run and not data.get("error")
                    else None
                )
                self._take_lines()
                if self.feedback is not None:
                    return self._format_feedback_condition(mode, data)
                return _format_tests(mode, data)
            if not _ok(status):
                return f"ERROR: test run lost: {_error(status)}"
            if time.monotonic() >= deadline:
                return (
                    f"ERROR: {mode} tests did not finish within "
                    f"{self.test_timeout}s (status: {data.get('status')})."
                )

    def _format_feedback_condition(self, mode: str, data: dict[str, Any]) -> str:
        assert self.feedback is not None
        if data.get("error"):
            return f"ERROR: {mode} test run did not finish: {_compact(data['error'])}"
        result = data.get("result") or {}
        summary = result.get("summary") or {}
        progress = data.get("progress") or {}
        total = int(_total(data) or 0)
        failed_items = [
            item
            for item in result.get("results") or []
            if str(item.get("state", "")).startswith("Failed")
        ]
        if not failed_items:
            failed_items = [
                {"fullName": item.get("full_name"), "message": item.get("message")}
                for item in progress.get("failures_so_far") or []
            ]
        failed = int(summary.get("failed", len(failed_items)) or 0)
        passed = int(summary.get("passed", max(total - failed, 0)) or 0)

        counterexamples = []
        for item in failed_items:
            name = str(item.get("fullName") or item.get("name") or "?").rsplit(".", 1)[
                -1
            ]
            raw_msg = str(item.get("message") or "")
            raw_stack = self._localize(str(item.get("stackTrace") or ""))
            frame = self._localize(
                _first_project_frame(str(item.get("stackTrace") or ""))
            )
            if not frame and self.consistency:
                # Unity writes logged exceptions as "Class.Method () (at Assets/...:N)",
                # which _first_project_frame does not read (v4 P3).
                found = consistency.project_frame(str(item.get("stackTrace") or ""))
                if found:
                    frame = f"{found[0]} in {found[1]}:{found[2]}"
            counterexamples.append(
                parse_counterexample(
                    test_name=name,
                    message=raw_msg,
                    stack_trace=raw_stack,
                    project_frame=frame,
                )
            )

        console_entries: list[str] = []
        if self.feedback == "F1" and (failed > 0 or counterexamples):
            console_res = self._call(
                "read_console",
                {
                    "action": "get",
                    "types": ["error", "warning"],
                    "count": str(10 + _CONSOLE_SLACK),
                    "format": "plain",
                },
            )
            if _ok(console_res):
                console_entries = [
                    _slashes(str(entry).strip())
                    for entry in console_res.get("data") or []
                    if not any(noise in str(entry) for noise in _HARNESS_NOISE)
                ][:8]

        graph = (
            self._get_graph()
            if self.feedback in ("F3", "F4") and (failed > 0 or counterexamples)
            else None
        )
        self._order_scripts(graph, counterexamples)
        rendered, shown = render_test_feedback(
            condition=self.feedback,
            mode=mode,
            total=total,
            passed=passed,
            failed=failed,
            counterexamples=counterexamples,
            console_entries=console_entries,
            graph=graph,
            top_k=self.localize_top_k,
        )
        if self.feedback in ("F3", "F4") and (failed > 0 or counterexamples):
            self.localized_runs.append(
                {
                    "mode": mode,
                    "condition": self.feedback,
                    "failed": failed,
                    "locations": shown,
                }
            )
        section = self._checks(failed_items) if self.feedback in ("F3", "F4") else ""
        note = self._run_notes(failed_items, failed, total, mode)
        taken_back = self._green_again()
        if self.clear_notes and taken_back:
            head = rendered.split("\n", 1)[0]
            return f"{head}\n{green_again_note(taken_back)}"
        if note:
            # v5: right under the failures, above the checks and F4's list.
            section = f"{note}\n{section}" if section else note
        if section:
            # Above F4's ranked list: the checks are exact where they fire, and F4's list
            # is then labelled as the weaker evidence it is (it ranks by word overlap).
            marker = rendered.find("\nLikely locations")
            if marker < 0:
                rendered = f"{rendered.rstrip()}\n{section}"
            else:
                rest = rendered[marker:]
                if self.harmful is not None and self.harmful.result is not None and not self.harmful.result[0]:
                    rest = ""  # every visible test passes now: no place is likely any more
                if section != note or (self.line_notes is not None and self.line_notes.places):
                    rest = rest.replace(_F4_HEADER, _F4_HEADER_AFTER_CHECKS, 1)
                rendered = f"{rendered[:marker]}\n{section}{rest}"
            self._clip_extra = len(section) + 1
        return rendered

    def _run_notes(
        self,
        failed_items: list[dict[str, Any]],
        failed: int,
        total: int,
        mode: str = "EditMode",
    ) -> str:
        """v5: the new-failure note (unity.new_failure_note) and the all-pass note
        (unity.pass_note), for a run of the whole mode; "" otherwise."""
        if not self._full_run:
            return ""
        if total > 0:
            failing_names = sorted(
                str(item.get("fullName") or item.get("name") or "?") for item in failed_items
            )
            self.last_full[mode] = {"total": int(total), "failing": failing_names}
        tagged: list[tuple[str, str]] = []
        if self.changes is not None:
            try:
                note = self.changes.after_run(
                    [
                        (
                            str(item.get("fullName") or item.get("name") or "?").rsplit(
                                ".", 1
                            )[-1],
                            str(item.get("message") or ""),
                        )
                        for item in failed_items
                    ]
                )
            except Exception:  # noqa: BLE001 - a hint must never break the episode
                note = ""
            if note:
                tagged.append(("new_failure", note))
        passing = total > 0 and failed == 0 and not failed_items
        if self.refuted is not None and total > 0:
            note = self._undo_refuted(mode, failed_items)
            if note:
                tagged.append(("undo_refuted", note))
        if self.harmful is not None and total > 0:
            note = self._undo_harmful(mode, failed_items)
            if note:
                tagged.append(("undo_harmful", note))
        if not passing:
            self._changes_at_failure = self._changes_total
        if failed > 0 or failed_items:
            self._failed_modes.add(mode)
            if self.console_frames:
                # What the failing tests say, to tell their exceptions from the ones a game
                # logs on any start.
                self._failures_text = "\n".join(
                    f"{item.get('message') or ''}\n{item.get('stackTrace') or ''}"
                    for item in failed_items
                )
                note = self._game_exceptions(self._failures_text)
                if note:
                    tagged.append(("console_frames", note))
            restored = self.harmful is not None and self.harmful.result is not None
            note = "" if restored else self._lines_section()  # after a restore the record is of another state
            if note:
                tagged.append(("line_runs", note))
        elif total > 0:
            self._failures_text = None
        # v61: edits that the green run does not need (only after a failing run of this mode).
        verdict = (
            self._unneeded_changes(mode)
            if passing and mode in self._failed_modes
            else None
        )
        if verdict is not None:
            tagged.append(
                (
                    "green_minimality",
                    revert_note(verdict.files) if verdict.restored else note_for(verdict.files),
                )
            )
        if (
            passing
            and self.pass_note
            and self._changes_at_failure is not None
            and self._changes_total > self._changes_at_failure
        ):
            self.pass_notes += 1
            template = (
                edit_guidance.PASS_NOTE_UNDO
                if verdict is not None and not verdict.restored
                else edit_guidance.PASS_NOTE
            )
            tagged.append(("pass_note", template.format(total=total)))
        notes = (
            self.note_budget.select(tagged)
            if self.note_budget is not None
            else [txt for _, txt in tagged]
        )
        return "\n".join(notes)

    def _green_again(self) -> list[str]:
        """The files the harness took back after this run, when every visible test passes without them."""
        if not self._full_run:
            return []
        if self.refuted is not None and self.refuted.green_file:
            return [self.refuted.green_file]
        if self.harmful is not None and self.harmful.result is not None and not self.harmful.result[0]:
            return list(self.harmful.kept)
        return []

    def _undo_harmful(self, mode: str, failed_items: list[dict[str, Any]]) -> str:
        """unity.undo_harmful: without which of the agent's changes fewer tests fail. Never raises."""
        assert self.harmful is not None
        refuted = self.refuted
        self.harmful.result = None
        if refuted is not None and refuted.touched:
            return ""  # that rule has just changed files after this run
        warning = self._sync_warning
        note = ""
        try:
            note = self.harmful.after_run(
                mode,
                [(str(i.get("fullName") or i.get("name") or "?"), str(i.get("message") or "")) for i in failed_items],
                turns_left=self._turns_left(),
            )
            if self.harmful.result is not None and refuted is not None:
                failing, files = self.harmful.result
                refuted.last[mode] = (signature(failing), files)
        except Exception:  # noqa: BLE001 - a hint must never break the episode
            logger.warning("undo_harmful failed", exc_info=True)
        finally:
            self._sync_warning = warning
            if self.harmful.touched:
                self._invalidate_graph()
                self._dirty = True
        if note:
            self.note_change("harness put harmful edits back", by_harness=True)
        return note

    def _undo_refuted(self, mode: str, failed_items: list[dict[str, Any]]) -> str:
        """unity.undo_refuted: undo the edits this failing run refutes. Never raises."""
        assert self.refuted is not None
        warning = self._sync_warning
        note = ""
        try:
            note = self.refuted.after_run(
                mode,
                [
                    (
                        str(item.get("fullName") or item.get("name") or "?"),
                        str(item.get("message") or ""),
                    )
                    for item in failed_items
                ],
                turns_left=self._turns_left(),
            )
        except Exception:  # noqa: BLE001 - a hint must never break the episode
            logger.warning("undo_refuted failed", exc_info=True)
        finally:
            self._sync_warning = warning
            if self.refuted.touched:
                self._invalidate_graph()
                self._dirty = True
        if note:
            self.note_change("harness put refuted edits back", by_harness=True)
        return note

    def _take_lines(self) -> None:
        """unity.line_runs: the record of the whole-mode run that just ended, read before any probe
        run of the harness writes another. Never raises."""
        if self.line_notes is None or not self._full_run:
            return
        try:
            if not self.line_notes.record.exists():
                return  # no test ran (an empty test mode): what is known stays
            if not self.line_notes.take():
                self.line_notes.clear()
        except Exception:  # noqa: BLE001 - a hint must never break the episode
            logger.warning("line_runs: record not read", exc_info=True)
            self.line_notes.clear()

    def _order_scripts(self, graph: CodeAssetGraph | None, failures: list[Any]) -> None:
        self._code_order = []
        if self.line_notes is None or graph is None:
            return
        try:
            for place in graph.localize(failures, scope="code", k=400):
                if place.file not in self._code_order:
                    self._code_order.append(place.file)
        except Exception:  # noqa: BLE001 - a hint must never break the episode
            logger.warning("line_runs: scripts not ordered", exc_info=True)

    def _lines_section(self) -> str:
        if self.line_notes is None:
            return ""
        try:
            return self.line_notes.section(self._code_order)
        except Exception:  # noqa: BLE001 - a hint must never break the episode
            logger.warning("line_runs failed", exc_info=True)
            return ""

    def _console_error_rows(self) -> list[Any] | None:
        """unity.console_frames: the console's error entries with their stack traces, oldest
        first; None when they could not be read. Never raises."""
        try:
            result = self._call(
                "read_console",
                {
                    "action": "get",
                    "types": ["error"],
                    "count": str(_CONSOLE_FRAME_ENTRIES),
                    "format": "json",
                    "include_stacktrace": True,
                },
            )
            return _console_rows(result) if _ok(result) else None
        except Exception:  # noqa: BLE001 - a hint must never break the episode
            logger.warning("console_frames: console not read", exc_info=True)
            return None

    def _game_exceptions(self, failures: str = "") -> str:
        """unity.console_frames: the exceptions of the game that the failing tests of the run
        just finished report (the console was cleared before it and read right after it), and
        the static instances that cannot run. Never raises."""
        try:
            rows, self._run_console = self._run_console, None
            if rows is None:
                return ""
            section, record = console_frames.run_section(
                rows, Path(str(self.session.workspace)), _HARNESS_NOISE, failures
            )
            stats = self.console_frame_stats
            stats["runs"] += 1
            stats["sections"] += bool(section)
            stats["shared"] += bool(record.get("shared"))
            stats["facts"] = stats.get("facts", 0) + bool(record.get("facts"))
            stats["instances"] = stats.get("instances", 0) + bool(record.get("instances"))
            stats["unreported"] = stats.get("unreported", 0) + (
                int(record.get("sites") or 0) - int(record.get("reported") or 0)
            )
            return section
        except Exception:  # noqa: BLE001 - a hint must never break the episode
            logger.warning("console_frames failed", exc_info=True)
            return ""

    def _unneeded_changes(self, mode: str) -> Verdict | None:
        """v61 (unity.green_minimality): files whose changes the green run does not need, or
        None. Never raises. The Unity warnings of the probes are not shown to the agent, and
        the agent's next tool call makes the Editor import the files again."""
        if self.minimality is None:
            return None
        warning = self._sync_warning
        verdict = None
        try:
            verdict = self.minimality.check(mode, turns_left=self._turns_left())
        except Exception:  # noqa: BLE001 - a hint must never break the episode
            logger.warning("green_minimality failed", exc_info=True)
        finally:
            self._sync_warning = warning
            if self.minimality.touched:
                self._invalidate_graph()
                self._dirty = True
        if verdict is None or not verdict.files:
            return None
        self.minimality_notes += 1
        if verdict.restored:
            for rel in verdict.files:
                self.note_change(f"harness restored {rel}", by_harness=True)
        return verdict

    def _turns_left(self) -> int | None:
        if self.turns_left is None:
            return None
        try:
            value = self.turns_left()
        except Exception:  # noqa: BLE001
            return None
        return int(value) if isinstance(value, int) else None

    def _resync_now(
        self, stop_at: float | None = None, compiled_since_ms: int | None = None
    ) -> None:
        """v61: make the Editor import the files as they are now. Waits for an idle Editor
        before and after the refresh (it may still be leaving play mode, or compiling); with
        `compiled_since_ms` (a C# file changed) a script compile must have finished since then.
        Raises when any of it fails (the caller then gives no verdict); retries a refresh
        refused while the Editor is busy."""
        self._invalidate_graph()
        self._dirty = True
        request = {
            "mode": "if_dirty",
            "scope": "all",
            "compile": "request",
            "wait_for_ready": True,
        }
        self._wait_editor_ready(stop_at)
        for attempt in range(_RESYNC_TRIES):
            refreshed = self._call("refresh_unity", request)
            # A tool error comes back as plain text, which _loads reads as a success.
            if refreshed.get("success") is True and isinstance(refreshed.get("data"), dict):
                break
            error = _error(refreshed)
            last = attempt == _RESYNC_TRIES - 1 or (
                stop_at is not None and time.monotonic() + _RESYNC_WAIT_SEC > stop_at
            )
            if last or not any(marker in error.lower() for marker in _RESYNC_RETRY):
                raise RuntimeError(f"refresh_unity failed: {error}")
            time.sleep(_RESYNC_WAIT_SEC)
        state = self._wait_editor_ready(stop_at)
        if compiled_since_ms is not None:
            finished = (state.get("compilation") or {}).get("last_compile_finished_unix_ms")
            if not isinstance(finished, int) or finished < compiled_since_ms:
                raise RuntimeError(
                    f"no script compile after the change (last finished: {finished})"
                )
        if self.open_scene:
            loaded = self._call(
                "manage_scene", {"action": "load", "path": self.open_scene}
            )
            if not _ok(loaded):
                raise RuntimeError(
                    f"could not reload {self.open_scene}: {_error(loaded)}"
                )

    def _wait_editor_ready(self, stop_at: float | None) -> dict[str, Any]:
        """v61: the Editor's state once it is idle (not compiling, reloading, refreshing,
        running tests or in play mode) on two reads in a row; raises if it does not settle by
        `stop_at` (or within _READY_WAIT_SEC)."""
        until = time.monotonic() + _READY_WAIT_SEC
        if stop_at is not None:
            until = min(until, stop_at)
        streak = 0
        for _ in range(_READY_POLLS):
            state = self._editor_state()
            if state is not None and _editor_idle(state, strict=self.real_editor_state):
                streak += 1
                if streak >= 2:
                    return state
            else:
                streak = 0
            if time.monotonic() >= until:
                break
            time.sleep(_READY_POLL_SEC)
        raise RuntimeError("the Unity Editor did not become idle")

    def _editor_state(self) -> dict[str, Any] | None:
        try:
            text = self.session.read("mcpforunity://editor/state", timeout=self.tool_timeout)
        except Exception:  # noqa: BLE001 - not ready yet
            return None
        result = _loads(text)
        data = result.get("data")
        if result.get("success") is not True or not isinstance(data, dict):
            return None
        return data

    def _probe_failures(
        self,
        mode: str,
        stop_at: float | None = None,
        test_names: list[str] | None = None,
    ) -> list[tuple[str, str]] | None:
        """unity.undo_harmful: failing tests of a probe run; None when it could not run."""
        self._probe_failed: list[dict[str, Any]] | None = None
        if self._probe_green(mode, stop_at, test_names=test_names):
            return []
        if not self._probe_failed:
            return None
        return [
            (str(item.get("fullName") or item.get("name") or "?"), str(item.get("message") or ""))
            for item in self._probe_failed
        ]

    def _probe_green(
        self,
        mode: str,
        stop_at: float | None = None,
        test_names: list[str] | None = None,
    ) -> bool:
        """v61: one more run of the mode (or targeted test_names). True when it ran without
        compile errors and every tested item passed; False when red or could not start."""
        request: dict[str, Any] = {"mode": mode, "include_failed_tests": True}
        if test_names:
            request["test_names"] = list(test_names)
        if mode == "PlayMode":
            request["init_timeout"] = 120000
        job_id = None
        for _ in range(_PROBE_START_TRIES):
            # Unity keeps running the last good assemblies while scripts fail to compile.
            if self._compile_errors():
                return False
            started = self._call("run_tests", request)
            job_id = (started.get("data") or {}).get("job_id") if _ok(started) else None
            if job_id:
                break
            error = _error(started).lower()
            if "running" in error:
                self._call("run_tests", {"mode": mode, "clear_stuck": True})
                continue
            if "busy" in error and (
                stop_at is None
                or time.monotonic() + _PROBE_BUSY_WAIT_SEC + _PROBE_MIN_RUN_SEC < stop_at
            ):
                time.sleep(_PROBE_BUSY_WAIT_SEC)
                continue
            return False
        if not job_id:
            return False
        wait_until = time.monotonic() + self.test_timeout
        if stop_at is not None:
            wait_until = min(wait_until, stop_at)
        while True:
            left = wait_until - time.monotonic()
            status = self._call(
                "get_test_job",
                {
                    "job_id": job_id,
                    "wait_timeout": int(max(1, min(30, left))),
                    "include_failed_tests": True,
                },
                timeout=90,
            )
            data = status.get("data") or {}
            if data.get("status") in _FINISHED or data.get("error"):
                if data.get("error"):
                    return False
                result = data.get("result") or {}
                summary = result.get("summary") or {}
                failed_items = [
                    item
                    for item in result.get("results") or []
                    if str(item.get("state", "")).startswith("Failed")
                ]
                failed = int(summary.get("failed", len(failed_items)) or 0)
                if not (bool(_total(data)) and failed == 0 and not failed_items):
                    self._probe_failed = failed_items
                    return False
                # Compile errors that appeared meanwhile mean the run used stale assemblies.
                return not self._compile_errors()
            if not _ok(status):
                raise RuntimeError(f"test run lost: {_error(status)}")
            if time.monotonic() >= wait_until:
                raise TimeoutError(f"{mode} probe did not finish in time")

    def visible_failures(self, mode: str, stop_at: float | None = None) -> int | None:
        """unity.fresh_attempt: how many visible tests of the mode fail on the project as it is
        now, after the agent has stopped. 0: every test passed. None: not measured (the Editor
        did not settle, the run could not start, was lost, or ran nothing). Compile errors
        count as one failure. Writes no note and changes no file."""
        try:
            self._resync_now(stop_at)
            self.end_compile_errors = self._compile_errors()
            if self.end_compile_errors:
                return 1
            request: dict[str, Any] = {"mode": mode, "include_failed_tests": True}
            if mode == "PlayMode":
                request["init_timeout"] = 120000
            job_id = None
            for _ in range(_PROBE_START_TRIES):
                started = self._call("run_tests", request)
                job_id = (started.get("data") or {}).get("job_id") if _ok(started) else None
                if job_id:
                    break
                error = _error(started).lower()
                if "running" in error:
                    self._call("run_tests", {"mode": mode, "clear_stuck": True})
                elif "busy" in error:
                    time.sleep(_PROBE_BUSY_WAIT_SEC)
                else:
                    return None
                if stop_at is not None and time.monotonic() >= stop_at:
                    return None
            if not job_id:
                return None
            wait_until = time.monotonic() + self.test_timeout
            if stop_at is not None:
                wait_until = min(wait_until, stop_at)
            while True:
                left = wait_until - time.monotonic()
                status = self._call(
                    "get_test_job",
                    {
                        "job_id": job_id,
                        "wait_timeout": int(max(1, min(30, left))),
                        "include_failed_tests": True,
                    },
                    timeout=90,
                )
                data = status.get("data") or {}
                if data.get("status") in _FINISHED or data.get("error"):
                    if data.get("error") or not _total(data):
                        return None
                    result = data.get("result") or {}
                    summary = result.get("summary") or {}
                    failed_items = [
                        item
                        for item in result.get("results") or []
                        if str(item.get("state", "")).startswith("Failed")
                    ]
                    failed = max(
                        int(summary.get("failed", len(failed_items)) or 0),
                        len(failed_items),
                    )
                    if failed == 0 and self._compile_errors():
                        return 1
                    return failed
                if not _ok(status) or time.monotonic() >= wait_until:
                    return None
        except Exception:  # noqa: BLE001 - not measured
            logger.warning("visible_failures: no result", exc_info=True)
            return None

    def _no_match(self, mode: str, names: list[str]) -> str:
        """A test_names filter that selected nothing: say so, and how names look."""
        available, total = self._test_list(mode)
        if available == []:
            return (
                f"No {mode} test matched test_names: this project has no {mode} tests."
            )
        text = (
            f"No {mode} test matched test_names {_compact(names)}. Give full test "
            "names, Namespace.Class.Method"
        )
        if available is None:
            return (
                f"{text}, e.g. MyGame.Tests.PlayerTests.JumpWorks, or leave out "
                "test_names to run every test."
            )
        rows = [f"{text}. The {mode} tests in this project are:"]
        rows += [f"- {name}" for name in available[:_MAX_TEST_NAMES]]
        if total > _MAX_TEST_NAMES:
            rows.append(f"... {total - _MAX_TEST_NAMES} more")
        return "\n".join(rows)

    def _test_list(self, mode: str) -> tuple[list[str] | None, int]:
        """Full names of the project's tests in one mode, or None if unknown.

        MCP for Unity serves the first 50 as a resource; the list is only shown
        after a filter that matched nothing, so a failure here must not turn a
        useful answer into a tool error.
        """
        try:
            text = self.session.read(
                f"mcpforunity://tests/{mode}", timeout=self.tool_timeout
            )
        except Exception:  # noqa: BLE001 - see the docstring
            logger.warning("Could not list the %s tests", mode, exc_info=True)
            return None, 0
        result = _loads(text)
        data = result.get("data")
        items = data.get("items") if isinstance(data, dict) else None
        if not _ok(result) or not isinstance(items, list):
            return None, 0
        names = [
            str(item.get("full_name") or item.get("fullName"))
            for item in items
            if isinstance(item, dict)
            and (item.get("full_name") or item.get("fullName"))
        ]
        total = data.get("totalCount")
        return names, total if isinstance(total, int) else len(names)

    def _read_console(self, arguments: dict[str, Any]) -> str:
        types = arguments.get("types")
        if isinstance(types, str):
            types = [types]
        allowed = [t for t in types or () if t in ("error", "warning", "log")]
        wanted = _bounded(arguments.get("count"), default=10, top=50)
        request: dict[str, Any] = {
            "action": "get",
            "types": allowed or ["error", "warning"],
            "count": str(wanted + _CONSOLE_SLACK),
            "format": "plain",
        }
        if arguments.get("filter_text"):
            request["filter_text"] = str(arguments["filter_text"])
        if self.console_frames:
            # unity.console_frames: equal entries once, each with its place in the project's code.
            request.update(format="json", include_stacktrace=True, count=str(_CONSOLE_FRAME_ENTRIES))
            result = self._call("read_console", request)
            if not _ok(result):
                return f"ERROR: {_error(result)}"
            workspace = Path(str(self.session.workspace))
            rows = console_frames.sites(_console_rows(result), _HARNESS_NOISE)[:wanted]
            if not rows:
                return "No matching console messages."
            self.console_frame_stats["reads"] += 1
            note = console_frames.null_note(rows, workspace)
            failures = self._failures_text

            def shown(row: dict[str, Any]) -> str:
                text = _slashes(console_frames.render_entry(row, workspace))
                if failures is not None and row.get("path") and not console_frames.reported(row, failures):
                    text += f"  {console_frames.NOT_REPORTED}"
                return text

            listed = "\n".join("- " + shown(row) for row in rows)
            return f"{listed}\n{note}" if note else listed
        result = self._call("read_console", request)
        if not _ok(result):
            return f"ERROR: {_error(result)}"
        entries = [
            _slashes(str(entry).strip())
            for entry in result.get("data") or []
            if not any(noise in str(entry) for noise in _HARNESS_NOISE)
        ][:wanted]
        if not entries:
            return "No matching console messages."
        return "\n".join(f"- {entry}" for entry in entries)

    def _find_gameobjects(self, arguments: dict[str, Any]) -> str:
        term = str(arguments.get("search_term") or "").strip()
        if not term:
            return "ERROR: search_term is required"
        method = arguments.get("search_method")
        if method not in ("by_name", "by_component", "by_path", "by_tag"):
            method = "by_name"
        result = self._call(
            "find_gameobjects", {"search_term": term, "search_method": method}
        )
        if not _ok(result):
            return f"ERROR: {_error(result)}"
        data = result.get("data") or {}
        ids = list(data.get("instanceIDs") or [])
        if not ids:
            return (
                f"No GameObject found for {term!r} ({method}) in the open scene."
                + self._located(lambda: self.locator.where(term, method))
            )
        rows = [f"{data.get('totalCount', len(ids))} GameObject(s) found."]
        for instance in ids[:_MAX_OBJECTS]:
            rows.append(self._describe(instance))
        if len(ids) > _MAX_OBJECTS:
            rows.append(f"... {len(ids) - _MAX_OBJECTS} more not shown")
        return "\n".join(rows)

    def _describe(self, instance: Any) -> str:
        base = f"mcpforunity://scene/gameobject/{instance}"
        info = (_loads(self.session.read(base, timeout=self.tool_timeout))).get(
            "data"
        ) or {}
        components = (
            _loads(self.session.read(f"{base}/components", timeout=self.tool_timeout))
        ).get("data") or {}
        rows = [f"GameObject {info.get('path') or info.get('name') or instance}:"]
        for component in components.get("components") or []:
            name = str(component.get("typeName", "?"))
            fields = component.get("properties")
            if fields is None:
                fields = {
                    key: value
                    for key, value in component.items()
                    if key in ("localPosition", "localScale")
                }
            shown = _serialized_fields(fields)
            if self.strip_unstable_fields:
                shown = strip_unstable(shown, name)
            rows.append(f"  {name}: {_compact(shown)}")
        return "\n".join(rows)

    def _manage_prefabs(self, arguments: dict[str, Any]) -> str:
        arguments = self._asset_paths(arguments)
        action = arguments.get("action")
        if action not in ("get_info", "get_hierarchy", "modify_contents"):
            return "ERROR: action must be get_info, get_hierarchy or modify_contents"
        path = str(arguments.get("prefab_path") or "").strip()
        if not path:
            return "ERROR: prefab_path is required"
        target = str(arguments.get("target") or "").strip()
        if action == "get_info" and target:
            # Field values come from the prefab file, which the Editor has just
            # imported (_sync); see frognano/harness/leaf_unity/prefab_fields.py.
            project = Path(self.session.workspace)
            if self._guids is None:
                self._guids = GuidIndex(project)
            described = describe_object(
                project, path, target, self._guids, repair=self.tool_repair
            )
            if self.tool_repair and REPAIR_MARK in described:
                kind = (
                    "component_as_target"
                    if described.startswith(REPAIR_MARK)
                    else (
                        "missing_prefab"
                        if described.startswith("ERROR")
                        else "object_list"
                    )
                )
                self.repairs[kind] = self.repairs.get(kind, 0) + 1
            return described
        request: dict[str, Any] = {"action": action, "prefab_path": path}
        if action == "modify_contents":
            for key in (
                "target",
                "components_to_add",
                "components_to_remove",
                "component_properties",
            ):
                if arguments.get(key) not in (None, "", [], {}):
                    request[key] = arguments[key]
            if len(request) == 2:
                return (
                    "ERROR: modify_contents needs components_to_add, "
                    "components_to_remove or component_properties"
                )
            self._invalidate_graph()
        observation = self._observe(self._call("manage_prefabs", request))
        if self.locator is not None and action == "modify_contents":
            for _ in range(2):  # a value's form first, then a field's name
                again = self._repaired(request, observation)
                if again is None:
                    break
                request = again
                observation = self._observe(self._call("manage_prefabs", request))
            if observation.startswith("ERROR"):
                observation += self._located(
                    lambda: self.locator.children_with(path, observation)
                )
            else:
                observation += self._sent_as(arguments, request)
        if self.tool_repair and observation.startswith("ERROR"):
            observation += self._prefab_error_hint(path, arguments, observation)
        return observation + self._error_hint("manage_prefabs", arguments, observation)

    def _located(self, make: Any) -> str:
        """unity.locate_answers: a note, or "" (a hint must never replace the answer)."""
        if self.locator is None:
            return ""
        try:
            return make()
        except Exception:  # noqa: BLE001
            logger.warning("locate answer failed", exc_info=True)
            return ""

    def _repaired(self, request: dict[str, Any], observation: str) -> dict[str, Any] | None:
        if not observation.startswith("ERROR"):
            return None
        try:
            again = self.locator.repaired(request, observation)
        except Exception:  # noqa: BLE001
            return None
        if again is not None:
            self.locator.stats["repaired"] += 1
        return again

    def _sent_as(self, arguments: dict[str, Any], request: dict[str, Any]) -> str:
        """What a repaired call was sent as, and the colours it set, in words."""
        note = ""
        for key in ("component_properties", "properties", "property", "value"):
            if key in request and request.get(key) != arguments.get(key):
                shown = json.dumps(request[key], ensure_ascii=False)
                note += f"\n[harness] Sent with {key} = {shown}, the form the tool accepts."
        return note + self._located(lambda: locate.colours_set(request))

    def _error_hint(
        self, tool: str, arguments: dict[str, Any], observation: str
    ) -> str:
        """v4 P2: a hint for a failed manage_* call that tool_repair left without one."""
        missing = error_hints.NOT_IN_SCENE.search(observation)
        if self.locator is not None and missing and REPAIR_MARK not in observation:
            found = self._located(lambda: self.locator.where(missing.group(1), "by_name"))
            if found:
                return found
        if not self.error_hints or REPAIR_MARK in observation:
            return ""
        if not (
            observation.startswith("ERROR")
            or error_hints.VALIDATION.search(observation)
        ):
            return ""
        project = Path(self.session.workspace)
        if self._objects is None:
            self._objects = error_hints.ObjectIndex(project)
        if self._guids is None:
            self._guids = GuidIndex(project)
        try:
            kind, hint = error_hints.hint_for(
                tool,
                arguments,
                observation,
                project,
                self._objects,
                self._guids,
                self.open_scene,
            )
        except Exception:  # noqa: BLE001 - a hint must never replace the tool's answer
            return ""
        if hint:
            self.hints[kind] = self.hints.get(kind, 0) + 1
        return hint

    def _prefab_error_hint(
        self, path: str, arguments: dict[str, Any], observation: str
    ) -> str:
        """v3 M2: what to use instead, for a missing prefab or an unknown property."""
        project = Path(self.session.workspace)
        hint = ""
        if "No prefab asset found" in observation:
            hint = similar_prefabs(project, path)
            kind = "missing_prefab"
        else:
            match = re.search(
                r"(\w+)\.(\w+): SerializedProperty '(\w+)' not found on component '(\w+)'",
                observation,
            )
            if match:
                hint = serialized_field_hint(
                    project, path, match.group(4), match.group(3), self._guids
                )
            kind = "unknown_property"
        if hint:
            self.repairs[kind] = self.repairs.get(kind, 0) + 1
        return hint

    def _manage_components(self, arguments: dict[str, Any]) -> str:
        arguments = self._asset_paths(arguments)
        action = arguments.get("action")
        if action not in ("add", "remove", "set_property"):
            return "ERROR: action must be add, remove or set_property"
        target = str(arguments.get("target") or "").strip()
        component = str(arguments.get("component_type") or "").strip()
        if not target or not component:
            return "ERROR: target and component_type are required"
        request: dict[str, Any] = {
            "action": action,
            "target": target,
            "search_method": "by_path" if "/" in target else "by_name",
            "component_type": component,
        }
        if action == "set_property":
            if isinstance(arguments.get("properties"), dict):
                request["properties"] = arguments["properties"]
            elif arguments.get("property"):
                request["property"] = str(arguments["property"])
                request["value"] = arguments.get("value")
            else:
                return "ERROR: set_property needs property and value, or properties"
        result = self._call("manage_components", request)
        if self.locator is not None and action == "set_property":
            for _ in range(2):
                again = None if _ok(result) else self._repaired(request, self._observe(result))
                if again is None:
                    break
                request = again
                result = self._call("manage_components", request)
        if self.strip_unstable_fields:
            result = strip_unstable(result, component)
        self._invalidate_graph()
        observation = self._observe(result)
        if _ok(result):
            if self.locator is not None:
                observation += self._sent_as(arguments, request)
            saved = self._call("manage_scene", {"action": "save"})
            observation += (
                "\nScene saved."
                if _ok(saved)
                else f"\nWARNING: scene not saved: {_error(saved)}"
            )
        elif self._scene_has_unsaved_changes():
            # A call that fails can still leave the open scene modified in the
            # Editor (set_property marks it dirty before it reports an error).
            # The server then refuses to reload the scene, and saves it before
            # the next test run, over whatever the agent wrote to the file in
            # between (leaf-unity-128k run, Spark a2 seed 2). Saving now keeps
            # the Editor and the file in step; a failed property is unchanged.
            saved = self._call("manage_scene", {"action": "save"})
            if not _ok(saved):
                observation += f"\nWARNING: scene not saved: {_error(saved)}"
        return observation + self._error_hint(
            "manage_components", arguments, observation
        )

    def _scene_has_unsaved_changes(self) -> bool:
        active = self._call("manage_scene", {"action": "get_active"})
        if not _ok(active):
            return True  # unknown: saving is the safe side
        return bool((active.get("data") or {}).get("isDirty"))

    def _unity_reflect(self, arguments: dict[str, Any]) -> str:
        action = arguments.get("action")
        if action not in ("get_type", "get_member", "search"):
            return "ERROR: action must be get_type, get_member or search"
        request: dict[str, Any] = {"action": action}
        for key in ("class_name", "member_name", "query"):
            if arguments.get(key):
                request[key] = str(arguments[key])
        if action == "search":
            request["scope"] = "all"
        return self._observe(self._call("unity_reflect", request))

    def _validate_script(self, arguments: dict[str, Any]) -> str:
        path = str(arguments.get("path") or arguments.get("uri") or "").strip()
        if not path:
            return "ERROR: path is required"
        path = path.replace("\\", "/")
        marker = path.find("Assets/")
        if marker < 0:
            return "ERROR: path must be under Assets/"
        path = path[marker:]
        # The server's own check is syntactic; the compiler output is the
        # authority, so report what Unity's compile says about this file too.
        wanted = path.lower()
        errors = [
            line for line in self._compile_errors() if line.lower().startswith(wanted)
        ]
        if errors:
            return "Compile errors:\n" + "\n".join(errors[:10])
        result = self._call(
            "validate_script",
            {"uri": path, "level": "standard", "include_diagnostics": True},
        )
        if not _ok(result):
            return f"ERROR: {_error(result)}"
        diagnostics = (result.get("data") or {}).get("diagnostics") or []
        if not diagnostics:
            return f"{path}: no errors."
        return f"{path}:\n" + "\n".join(f"- {_compact(item)}" for item in diagnostics)

    # --- helpers ---------------------------------------------------------

    def _sync(self) -> None:
        """Make Unity import what the container changed since the last call."""
        if not self._dirty:
            return
        self._call(
            "refresh_unity",
            {
                "mode": "if_dirty",
                "scope": "all",
                "compile": "request",
                "wait_for_ready": True,
            },
        )
        self._dirty = False
        if self.open_scene:
            # Reload from disk: the scene file may have been edited as text,
            # and saving a stale in-memory copy would overwrite that edit.
            loaded = self._call(
                "manage_scene", {"action": "load", "path": self.open_scene}
            )
            if not _ok(loaded):
                # Unsaved changes in the Editor, or a scene file Unity cannot
                # read. Unity keeps its old copy, so say so instead of letting
                # the tools answer from it silently, and try again next time.
                self._dirty = True
                self._sync_warning = (
                    f"WARNING: Unity could not reload {self.open_scene} from disk "
                    f"({_error(loaded)}). The Unity tools still see the scene as "
                    "it was before, and Unity may write that copy back to the file."
                )
                logger.warning("%s", self._sync_warning)

    def _compile_errors(self) -> list[str]:
        result = self._call(
            "read_console",
            {"action": "get", "types": ["error"], "count": "50", "format": "plain"},
        )
        seen: list[str] = []
        for entry in result.get("data") or []:
            line = _slashes(str(entry).strip())
            if _COMPILE_ERROR.search(line) and line not in seen:
                seen.append(line)
        return seen

    def _call(
        self,
        name: str,
        arguments: dict[str, Any],
        *,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for attempt in range(4):
            text = self.session.call(
                name, arguments, timeout=timeout or self.tool_timeout
            )
            result = _loads(text)
            failure = "" if _ok(result) else _error(result).lower()
            markers = _NOT_DELIVERED
            if name in _READ_ONLY or arguments.get("action") in _READ_ONLY_ACTIONS:
                markers += _PROBABLY_NOT_DELIVERED
            if not any(marker in failure for marker in markers):
                break
            time.sleep(1.5 * (attempt + 1))
        return result

    def _observe(self, result: dict[str, Any]) -> str:
        if not _ok(result):
            # manage_components set_property reports only "Some properties
            # failed to set" in its message and the reason for each property
            # in data.errors.
            data = result.get("data")
            errors = data.get("errors") if isinstance(data, dict) else None
            rows = [f"ERROR: {_error(result)}"]
            if isinstance(errors, list):
                rows += [f"- {error}" for error in errors if error]
            return "\n".join(rows)
        text = str(result.get("message") or "OK")
        data = result.get("data")
        if data not in (None, {}, []):
            text += "\n" + _compact(data)
        return text

    def _localize(self, text: str) -> str:
        """Show container paths, not the host folder the Editor works in.

        Besides this session's folder, any sibling session folder is mapped
        too: an Editor started from a saved Library seed reuses assemblies
        compiled in the session that saved the seed, and their debug symbols
        name that session's folder (p4-e2e check, 2026-12-04).
        """
        host = str(self.session.workspace)
        for variant in (host, host.replace("\\", "/"), host.replace("\\", "\\\\")):
            text = text.replace(variant, self.session.repo_path)
        root = host.replace("\\", "/").rstrip("/").rsplit("/", 1)[0]
        if root:
            spellings = {root, root.replace("/", "\\"), root.replace("/", "\\\\")}
            pattern = "|".join(re.escape(s) for s in sorted(spellings, key=len)[::-1])
            text = re.sub(
                rf"(?:{pattern})(?:\\\\|\\|/)+[^\\/\s:\"']+",
                lambda _match: self.session.repo_path,
                text,
                flags=re.IGNORECASE,
            )
        return text

    def _asset_paths(self, value: Any) -> Any:
        """Turn container paths under Assets/ into the asset paths Unity takes.

        The inverse of `_localize`, for the arguments of the tools that edit
        assets. The agent sees the project at /app, but Unity resolves an asset
        reference only as Assets/..., and reads /app/Assets/X.prefab as a path
        relative to Assets/ (leaf-unity-128k run, Spark a2 seed 2).
        """
        if isinstance(value, str):
            root = f"{self.session.repo_path}/Assets"
            if value == root or value.startswith(f"{root}/"):
                return "Assets" + value[len(root) :]
            return value
        if isinstance(value, dict):
            return {key: self._asset_paths(item) for key, item in value.items()}
        if isinstance(value, list):
            return [self._asset_paths(item) for item in value]
        return value


def _total(data: dict[str, Any]) -> Any:
    summary = (data.get("result") or {}).get("summary") or {}
    return summary.get("total", (data.get("progress") or {}).get("total", 0))


def _format_tests(mode: str, data: dict[str, Any]) -> str:
    if data.get("error"):
        return f"ERROR: {mode} test run did not finish: {_compact(data['error'])}"
    result = data.get("result") or {}
    summary = result.get("summary") or {}
    progress = data.get("progress") or {}
    total = _total(data)
    failed_items = [
        item
        for item in result.get("results") or []
        if str(item.get("state", "")).startswith("Failed")
    ]
    if not failed_items:
        failed_items = [
            {"fullName": item.get("full_name"), "message": item.get("message")}
            for item in progress.get("failures_so_far") or []
        ]
    failed = summary.get("failed", len(failed_items))
    passed = summary.get("passed", max(int(total or 0) - int(failed or 0), 0))
    if not total:
        if mode == "PlayMode":
            # The task workspaces have none (hidden ones are added for grading),
            # and 15 episodes of the leaf-unity-128k run spent a turn on it.
            return "This project has no PlayMode tests."
        return f"No {mode} tests were found."
    rows = [f"{mode} tests: {passed}/{total} passed, {failed} failed."]
    # Tests that fail the same way are listed together: one broken asset often
    # fails every test with an identical message.
    groups: dict[tuple[str, str], list[str]] = {}
    for item in failed_items:
        name = str(item.get("fullName") or item.get("name") or "?").rsplit(".", 1)[-1]
        message = _failure_message(item.get("message"))
        frame = _first_project_frame(str(item.get("stackTrace") or ""))
        groups.setdefault((message, frame), []).append(name)
    for (message, frame), names in list(groups.items())[:_MAX_FAILURES]:
        rows.append(f"- {', '.join(names)}: {message}")
        if frame:
            rows.append(f"  at {frame}")
    if len(groups) > _MAX_FAILURES:
        rows.append(f"... {len(groups) - _MAX_FAILURES} more kinds of failure")
    return "\n".join(rows)


def _failure_message(value: Any) -> str:
    message = " ".join(str(value or "").split())
    limit = _MAX_KEYPOINT_MESSAGE if _KEYPOINT_MARKER in message else _MAX_MESSAGE
    return message[:limit]


def _first_project_frame(stack: str) -> str:
    """The innermost stack frame that is in the project's non-test code."""
    for line in stack.splitlines():
        match = re.search(r"at (.+?) \[0x[0-9a-f]+\] in (.+?):(\d+)", line.strip())
        if not match:
            continue
        path = match.group(2).replace("\\", "/")
        if "/Assets/" in path and "/Assets/Tests/" not in path:
            method = match.group(1).split(" (")[0]
            return f"{method} in {path}:{match.group(3)}"
    return ""


def _serialized_fields(fields: Any) -> Any:
    """Drop transform noise and the C# property twins of serialized fields."""
    if not isinstance(fields, dict):
        return fields
    lowered = {key[:1].lower() + key[1:] for key in fields if key[:1].islower()}
    return {
        key: value
        for key, value in fields.items()
        if key not in _TRANSFORM_NOISE
        and not (key[:1].isupper() and key[:1].lower() + key[1:] in lowered)
    }


# v61 (unity.strip_unstable_fields): runtime-state keys of an Animator; their values are
# uninitialised memory when the Animator has not run (UnityEngine.Animator.bodyRotation).
_ANIMATOR_RUNTIME = frozenset(
    {
        "bodyRotation",
        "bodyPosition",
        "deltaPosition",
        "deltaRotation",
        "velocity",
        "angularVelocity",
    }
)
_GARBAGE_ABOVE = 1e30


def _garbage_number(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return not math.isfinite(value) or abs(value) > _GARBAGE_ABOVE


def _numeric(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _garbage_value(value: Any) -> bool:
    """A number, or a vector / quaternion of numbers (dict or list), with a garbage entry."""
    if _numeric(value):
        return _garbage_number(value)
    if isinstance(value, dict) and value and all(_numeric(v) for v in value.values()):
        return any(_garbage_number(v) for v in value.values())
    if isinstance(value, list) and value and all(_numeric(v) for v in value):
        return any(_garbage_number(v) for v in value)
    return False


def strip_unstable(value: Any, component: str = "") -> Any:
    """`value` without, for an Animator, the runtime state keys and garbage numbers and vectors;
    a copy, nested dicts and lists included. `component` is the component's type name; a dict
    whose typeName is an Animator counts as one too. Other components are kept as they are
    (they can hold real sentinels such as float.MaxValue)."""
    if isinstance(value, dict):
        animator = _is_animator(component) or _is_animator(str(value.get("typeName", "")))
        out: dict[Any, Any] = {}
        for key, item in value.items():
            if animator and (key in _ANIMATOR_RUNTIME or _garbage_value(item)):
                continue
            out[key] = strip_unstable(item, "Animator" if animator else "")
        return out
    if isinstance(value, list):
        return [strip_unstable(item, component) for item in value]
    return value


def _is_animator(name: str) -> bool:
    return name.strip().rsplit(".", 1)[-1] == "Animator"


def _editor_idle(state: dict[str, Any], *, strict: bool = False) -> bool:
    """v61: an mcpforunity://editor/state snapshot of an Editor that can take a refresh or a
    test run now. With `strict` (unity.real_editor_state), an empty or disconnected snapshot
    without real editor/compilation metadata is not accepted as idle."""
    advice = state.get("advice")
    if not isinstance(advice, dict):
        return False
    if advice.get("ready_for_tools") is not True:
        # Only a stale snapshot is tolerated; the fields below are checked anyway.
        blocking = set(advice.get("blocking_reasons") or ())
        if not blocking or blocking & _BUSY_REASONS:
            return False
    editor = state.get("editor")
    if strict and not isinstance(editor, dict):
        return False
    play = editor.get("play_mode") if isinstance(editor, dict) else None
    if isinstance(play, dict) and (play.get("is_playing") or play.get("is_changing")):
        return False
    compilation = state.get("compilation")
    if strict and not isinstance(compilation, dict):
        return False
    if isinstance(compilation, dict) and (
        compilation.get("is_compiling") or compilation.get("is_domain_reload_pending")
    ):
        return False
    tests = state.get("tests")
    return not (isinstance(tests, dict) and tests.get("is_running"))


def _slashes(line: str) -> str:
    """Unity on Windows prints paths with backslashes; the agent works in Linux."""
    match = re.match(r"(Assets\\[^(:]+)", line)
    if not match:
        return line
    return line.replace(match.group(1), match.group(1).replace("\\", "/"), 1)


def _loads(text: str) -> dict[str, Any]:
    try:
        value = json.loads(text)
    except (TypeError, ValueError):
        return {"success": True, "message": str(text)}
    return value if isinstance(value, dict) else {"success": True, "data": value}


def _ok(result: dict[str, Any]) -> bool:
    return bool(result.get("success", True))


def _error(result: dict[str, Any]) -> str:
    return str(
        result.get("error")
        or result.get("message")
        or result.get("code")
        or "unknown error"
    )


def _compact(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)


def _bounded(value: Any, *, default: int, top: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return min(max(number, 1), top)


def _clip(text: str, limit: int = _MAX_OBSERVATION) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n... ({len(text) - limit} more characters)"
