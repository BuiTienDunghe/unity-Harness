"""Leaf environment and chat-client wrappers for Leaf-Unity.

`frognano.harness.leaf.agent` is used as it is. It asks the chat client for a
completion with its own five tools and hands every tool call to the
environment, so:

- `ExtendedChatClient` adds the Unity tool schemas to each request and counts
  the steps; with loop control on it sends `LoopController`'s view of the
  history and the turn's plan (the recorded messages stay the full history);
- `ExtendedLeafEnvironment` executes the Unity tool calls on the host Editor,
  passes the others to the container as before, and (optionally) appends the
  number of turns left to each observation and, after an Edit of a file under
  Assets/, the edited lines or where the file is closest to old_string
  (`unity.edit_feedback`, frognano/harness/leaf_unity/edit_feedback.py);
  with `unity.edit_reindent` it applies an Edit that differs from the file
  only in indentation and says so (frognano/harness/leaf_unity/edit_reindent.py).

These additions therefore appear in the recorded messages exactly as the model
saw them. A re-indented Edit is recorded with the agent's own arguments; the
observation says where it was applied.
"""

from __future__ import annotations

import re
import hashlib
import inspect
import logging
import posixpath
from collections.abc import Callable
from pathlib import Path
from typing import Any, TypeVar

from frognano.harness.leaf.environment import _MUTATING_TOOLS, LeafEnvironment
from frognano.harness.leaf.ollama_client import ensure_usage
from frognano.harness.leaf.tool_runner import _truthy
from frognano.harness.leaf_unity import peer_flags, special_values
from frognano.harness.leaf_unity.compensation import CompensationNote

_PASS_FINISH = re.compile(
    r"\[harness\] All (\d+) visible tests pass\. If the bug report's symptoms are fixed, finish now: "
    r"reply with a short summary of the fix, without a tool call\. More test runs or edits are not needed\."
)
_PASS_NOT_YET = (
    r"[harness] All \1 visible tests pass, but do not finish yet: read the [harness] note below first. "
    r"The tests may pass for the wrong reason."
)
from frognano.harness.leaf_unity.consistency import (
    annotate_read,
    edit_check,
    strip_annotations,
)
from frognano.harness.leaf_unity.edit_feedback import edit_note
from frognano.harness.leaf_unity.edit_guidance import YamlEditGuard, describe_edit
from frognano.harness.leaf_unity.edit_reindent import reindent_note, reindented
from frognano.harness.leaf_unity.fixation import FixationWatch, UntestedChangeReminder
from frognano.harness.leaf_unity.loop_control import LoopController
from frognano.harness.leaf_unity.stall import RepeatWatch
from frognano.harness.leaf_unity.no_effect import NoEffectNote
from frognano.harness.leaf_unity.shell_changes import ShellChangeTracker
from frognano.harness.leaf_unity.act_gate import ActGate
from frognano.harness.leaf_unity.idle_note import IdleWatch
from frognano.harness.leaf_unity.spacing import respace_note, respaced
from frognano.harness.leaf_unity.special_values import SpecialValues
from frognano.harness.leaf_unity.state_block import StateTracker, status_now
from frognano.harness.leaf_unity.read_outline import should_outline, yaml_outline
from frognano.harness.leaf_unity.toolbox import UnityToolbox
from frognano.harness.leaf_unity.value_notes import (
    ValueNotes,
    note_for_code_change,
    note_for_prefab,
)
from frognano.runtimes.kubernetes import KubernetesTaskRuntime

logger = logging.getLogger(__name__)

_Result = TypeVar("_Result")

# The task forbids changing the tests (instruction-unity.md). Write and Edit on
# a file under it are refused; a change made another way (Bash) is found by
# comparing the folder before and after the episode (tests_digest). The
# evaluator restores the folder before grading either way.
TESTS_FOLDER = "Assets/Tests"
TESTS_READ_ONLY = (
    f"ERROR: {TESTS_FOLDER} is read-only in this task: the tests must not be "
    "modified. Change the game instead."
)


# Edit and Write arguments that may hold text copied from a Read (unity.read_annotations).
_COPIED_KEYS = ("old_string", "new_string", "content")


def under_tests(path: Any, repo_path: str) -> bool:
    """Whether a path the agent gave (absolute, or relative to the repo) is in
    Assets/Tests. Case is ignored: the folder is bind-mounted from Windows."""
    text = str(path or "").strip().replace("\\", "/")
    if not text:
        return False
    if not text.startswith("/"):
        text = f"{repo_path.rstrip('/')}/{text}"
    text = posixpath.normpath(text).lower()
    folder = f"{repo_path.rstrip('/')}/{TESTS_FOLDER}".lower()
    return text == folder or text.startswith(folder + "/")


def host_asset_path(path: Any, repo_path: str, workspace: Path) -> Path | None:
    """The host file behind a container path under Assets/, or None.

    Only Assets/ is bind-mounted (UnitySession.docker_volumes); a path that
    leaves it, or a file that does not exist, gives None."""
    text = str(path or "").strip().replace("\\", "/")
    if not text:
        return None
    if not text.startswith("/"):
        text = f"{repo_path.rstrip('/')}/{text}"
    text = posixpath.normpath(text)
    prefix = f"{repo_path.rstrip('/')}/Assets/"
    if not text.startswith(prefix):
        return None
    root = (workspace / "Assets").resolve()
    host = (root / text[len(prefix) :]).resolve()
    if root not in host.parents or not host.is_file():
        return None
    return host


def _read_text(path: Path | None) -> str | None:
    """A file as Leaf's runner reads it (UTF-8, newlines folded), or None."""
    if path is None:
        return None
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def tests_digest(project: Path) -> str | None:
    """sha256 of the paths and bytes under a host project's Assets/Tests."""
    root = Path(project) / TESTS_FOLDER
    if not root.is_dir():
        return None
    digest = hashlib.sha256()
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        digest.update(path.relative_to(root).as_posix().encode("utf-8") + b"\0")
        digest.update(path.read_bytes())
    return digest.hexdigest()


class StepBudget:
    """Steps the model has used, shared by the client and the environment."""

    def __init__(self, total: int) -> None:
        self.total = total
        self.used = 0

    @property
    def left(self) -> int:
        return max(self.total - self.used, 0)


class ExtendedChatClient:
    def __init__(
        self,
        inner: Any,
        *,
        extra_tools: list[dict[str, Any]] | None = None,
        budget: StepBudget | None = None,
        loop: LoopController | None = None,
    ) -> None:
        self.inner = inner
        self.extra_tools = list(extra_tools or [])
        self.budget = budget
        self.tools_seen: list[dict[str, Any]] | None = None
        self.loop = loop
        # Model turns so far (one per complete() call); v61 green_minimality reads it.
        self.turns = 0
        if (
            loop is not None
            and loop.policy is not None
            and "plan" not in inspect.signature(inner.complete).parameters
        ):
            raise ValueError(
                "loop.thinking_policy needs a client that takes turn plans "
                "(model.client: ollama)"
            )

    @property
    def queue_wait_sec(self) -> float:
        return float(getattr(self.inner, "queue_wait_sec", 0.0) or 0.0)

    @property
    def llm_sec(self) -> float:
        return float(getattr(self.inner, "llm_sec", 0.0) or 0.0)

    @property
    def thermal_wait_sec(self) -> float:
        return float(getattr(self.inner, "thermal_wait_sec", 0.0) or 0.0)

    @property
    def thinking_cutoffs(self) -> list[dict[str, Any]]:
        return list(getattr(self.inner, "thinking_cutoffs", None) or [])

    @property
    def model_requests(self) -> list[dict[str, Any]]:
        return list(getattr(self.inner, "requests", None) or [])

    @property
    def commits(self) -> list[dict[str, Any]]:
        return list(getattr(self.inner, "commits", None) or [])

    def complete(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]],
    ) -> Any:
        self.turns += 1
        if self.budget is not None:
            self.budget.used += 1
        self.tools_seen = [*tools, *self.extra_tools]
        if self.loop is None:
            return self.inner.complete(messages, tools=self.tools_seen)
        sent, plan = self.loop.prepare(messages)
        if plan is None:
            response = self.inner.complete(sent, tools=self.tools_seen)
        else:
            response = self.inner.complete(sent, tools=self.tools_seen, plan=plan)
        # What was sent may be shorter than Leaf's history: keep usage on the
        # response so Leaf's context count follows what was sent.
        return ensure_usage(response, sent)


class ExtendedLeafEnvironment(LeafEnvironment):
    def __init__(
        self,
        runtime: KubernetesTaskRuntime,
        *,
        toolbox: UnityToolbox | None = None,
        budget: StepBudget | None = None,
        instruction: str | None = None,
        edit_feedback: bool = False,
        edit_reindent: bool = False,
        value_notes: bool = False,
        fixation_note: bool = False,
        read_outline: bool = False,
        test_reminder: bool = False,
        idle_note: bool = False,
        read_annotations: bool = False,
        yaml_edit_guard: bool = False,
        track_shell_changes: bool = False,
        no_effect_note: bool = False,
        repeat_cut: int = 0,
        special_values: bool = False,
        edit_respace: bool = False,
        no_op_edit_guard: bool = False,
        state_block: bool = False,
        calm_idle_note: bool = False,
        idle_by_turns: bool = False,
        act_gate_tokens: int = 0,
    ) -> None:
        self.toolbox = toolbox
        # v7 (unity.repeat_cut): stall.py. The agent loop reads attempt_over after each step.
        self.repeat_watch = RepeatWatch(repeat_cut) if repeat_cut >= 2 else None
        # v7 (unity.special_values): special_values.py; made at the first use, when the project is there.
        self.special_values_on = bool(special_values) and toolbox is not None
        self.special: SpecialValues | None = None
        self.attempt_over: str | None = None
        self.budget = budget
        self._instruction = instruction
        self.tests_write_blocked = 0
        # Need the host project (the toolbox's session): Assets/ is the same
        # folder on both sides of the bind mount.
        self.edit_feedback = bool(edit_feedback) and toolbox is not None
        self.edit_reindent = bool(edit_reindent) and toolbox is not None
        self.edit_respace = bool(edit_respace) and toolbox is not None
        self.no_op_edit_guard = bool(no_op_edit_guard)
        self.edit_notes = {"edited_lines": 0, "closest_text": 0}
        self.reindented_edits = 0
        self.respaced_edits = 0
        self.noop_edits_refused = 0
        # v3 notes; None when off. Value notes need the host project's graph.
        self.value_notes = ValueNotes() if value_notes and toolbox is not None else None
        self.fixation = FixationWatch() if fixation_note else None
        # v3 M4: whole-file Reads of large Unity YAML answered with an outline.
        self.read_outline = bool(read_outline) and toolbox is not None
        self.read_outlines = 0
        # v3 M3b: a reminder after three changes in a row without a test run.
        self.test_reminder = UntestedChangeReminder() if test_reminder else None
        # v7 (unity.idle_note): idle_note.py.
        self.idle = IdleWatch(self._open_place, calm=calm_idle_note) if idle_note else None
        # vf-hehe: the running turn and the size of its prompt, set by the extension when the client exists.
        self.turn_of: Callable[[], int] = lambda: 0
        self.prompt_tokens: Callable[[], int] = lambda: 0
        if self.idle is not None and idle_by_turns:
            self.idle.turn = lambda: self.turn_of()
        # unity.act_gate_tokens (act_gate.py)
        self.act_gate: ActGate | None = None
        if act_gate_tokens > 0:
            self.act_gate = ActGate(
                act_gate_tokens,
                prompt_tokens=lambda: self.prompt_tokens(),
                turn=lambda: self.turn_of(),
                differs=lambda: self.state_tracker is None or self.state_tracker.differs(),
            )
        # vf-hehe (unity.state_block): live [state] diff + stale-read tracker.
        self.state_tracker: StateTracker | None = None
        if state_block and toolbox is not None:
            workspace = getattr(getattr(toolbox, "session", None), "workspace", None)
            if workspace is not None:
                self.state_tracker = StateTracker(Path(str(workspace)))
        # v4 P4: Reads annotated with asset paths, layer names, undefined names.
        self.read_annotations = bool(read_annotations) and toolbox is not None
        self.read_notes = {"reads": 0, "lines": 0}
        # v4: Edits of prefabs, scenes and assets that left a dangling reference.
        self.ref_checks = 0
        # v5: Edits of prefabs and scenes whose old_string occurs in several places
        # (edit_guidance.YamlEditGuard); needs the host project.
        self.yaml_guard = (
            YamlEditGuard() if yaml_edit_guard and toolbox is not None else None
        )
        # v6 (unity.track_shell_changes): files a Bash call changed (shell_changes.py).
        self.shell_changes = None
        if track_shell_changes and toolbox is not None:
            workspace = getattr(getattr(toolbox, "session", None), "workspace", None)
            if workspace is not None:
                self.shell_changes = ShellChangeTracker(Path(str(workspace)))
        # v61-peer (unity.compensation_note, set in peer_flags.py): compensation.py.
        self.compensation = None
        if peer_flags.enabled("compensation_note") and toolbox is not None:
            workspace = getattr(getattr(toolbox, "session", None), "workspace", None)
            if workspace is not None:
                self.compensation = CompensationNote(Path(str(workspace)))
        # unity.no_effect_note: no_effect.py.
        self.no_effect = None
        if no_effect_note and toolbox is not None and self._project() is not None:
            self.no_effect = NoEffectNote(self._project())
        self._bash_files = (
            ShellChangeTracker(self._project()) if self.no_effect is not None else None
        )
        super().__init__(runtime)

    def instruction(self) -> str:
        text = self._instruction or super().instruction()
        if self.budget is not None:
            text = f"{text.rstrip()}\n\nYou have {self.budget.total} turns."
        return text

    def execute(self, name: str, arguments: dict[str, Any]) -> str:
        if getattr(self, "act_gate", None) is None:
            return self._run_call(name, arguments)
        refused = self.act_gate.refuse(name, arguments)
        if refused is not None:
            return refused
        return self.act_gate.after(name, arguments, self._run_call(name, arguments))

    def _run_call(self, name: str, arguments: dict[str, Any]) -> str:
        if name == "run_tests" and getattr(self, "state_tracker", None) is not None:
            try:
                self.state_tracker.own_changes()
            except Exception:  # a hint must never break the episode
                logger.warning("state block: files not read", exc_info=True)
        compensation = self.compensation
        if compensation is not None:
            try:
                compensation.snapshot()  # once, before the agent's first tool call
            except Exception:  # a hint must never break the episode
                logger.warning("compensation snapshot failed", exc_info=True)
                compensation = self.compensation = None
        shell = self.shell_changes
        if shell is not None:
            try:
                shell.baseline()
            except Exception:  # a hint must never break the episode
                logger.warning("shell change baseline failed", exc_info=True)
                shell = self.shell_changes = None
        code_before = self._no_effect_code(name, arguments)
        yaml_before = self._yaml_before(name, arguments)
        bash_before = self._bash_before(name)
        observation = self._execute_unity(name, arguments)
        note = self._locate_note(name, arguments, observation, yaml_before)
        if note:
            observation = self._with_shell_warning(observation, note)
        if self.no_effect is not None:
            try:
                note = self._no_effect_note(name, arguments, observation, code_before)
                if name == "Bash":
                    note = self._bash_note(bash_before)
                elif yaml_before is not None:
                    drawn = self.no_effect.camera_note(
                        yaml_before[1], _read_text(yaml_before[0]) or ""
                    )
                    note = "\n".join(filter(None, (note, drawn)))
            except Exception:  # a hint must never break the episode
                logger.warning("no-effect note failed", exc_info=True)
                note = ""
            if note:
                observation = self._with_shell_warning(observation, note)
        if shell is not None:
            try:
                if name == "Bash":
                    descriptions, warning = shell.after_bash()
                    for description in descriptions:
                        self.toolbox.note_change(description)
                    if warning:
                        observation = self._with_shell_warning(observation, warning)
                else:
                    shell.refresh()
            except Exception:  # a hint must never break the episode
                logger.warning("shell change tracking failed", exc_info=True)
        if compensation is not None and name == "run_tests":
            try:
                note = compensation.after_run(arguments, observation)
            except Exception:  # a hint must never break the episode
                logger.warning("compensation note failed", exc_info=True)
                note = ""
            if note:
                # The pass note must not say "finish now" next to a note that asks for a fix
                # (seen live: FrogNano gravity-pfb finished on the pass note and ignored this one).
                observation = _PASS_FINISH.sub(_PASS_NOT_YET, observation)
                observation = self._with_shell_warning(observation, note)
        if self.repeat_watch is not None and self.repeat_watch.saw(name, arguments, observation):
            self.attempt_over = "repeated_call"
        return observation

    def _yaml_before(self, name: str, arguments: Any) -> tuple[Path, str] | None:
        """The prefab or scene a call may change, and its text before the call
        (unity.locate_answers, unity.no_effect_note)."""
        if self.no_effect is None and getattr(self.toolbox, "locator", None) is None:
            return None
        if not isinstance(arguments, dict):
            return None
        if name == "Edit":
            host = self._host_file(arguments)
        elif name == "manage_components":
            scene = getattr(self.toolbox, "open_scene", None)
            host = self._host_file({"file_path": scene}) if scene else None
        elif name == "manage_prefabs" and arguments.get("action") == "modify_contents":
            host = self._host_file({"file_path": arguments.get("prefab_path")})
        else:
            return None
        if host is None or host.suffix not in (".prefab", ".unity"):
            return None
        text = _read_text(host)
        return (host, text) if text is not None else None

    def _bash_before(self, name: str) -> dict[str, str]:
        """The texts before a Bash call, so that the files it changes can be told."""
        if self._bash_files is None:
            return {}
        try:
            self._bash_files.refresh()
            return dict(self._bash_files._text) if name == "Bash" else {}
        except Exception:  # a hint must never break the episode
            return {}

    def _bash_note(self, before: dict[str, str]) -> str:
        """unity.no_effect_note for the files a Bash command changed."""
        notes = []
        for rel, _, _ in self._bash_files.collect()[:20]:
            file = self._project() / "Assets" / rel
            if not file.is_file():
                continue
            if file.suffix == ".cs":
                note = self.no_effect.input_note(before.get(rel, ""), _read_text(file) or "")
            else:
                note = self.no_effect.asset_note(file, edited=True)
                if not note and file.suffix in (".prefab", ".unity") and rel in before:
                    note = self.no_effect.camera_note(before[rel], _read_text(file) or "")
            if note:
                notes.append(note)
        return "\n".join(notes[:3])

    def _locate_note(
        self,
        name: str,
        arguments: Any,
        observation: str,
        before: tuple[Path, str] | None,
    ) -> str:
        """unity.locate_answers for the container's tools (Read, Glob, Edit)."""
        locator = getattr(self.toolbox, "locator", None)
        if locator is None or not isinstance(arguments, dict):
            return ""
        text = observation.lstrip()
        try:
            if name in ("Read", "Edit") and text.startswith("FileNotFoundError"):
                path = str(arguments.get("file_path") or arguments.get("path") or "")
                return locator.missing_path(path).strip()
            if name == "Glob" and text.startswith("No files matched"):
                return locator.missing_glob(str(arguments.get("pattern") or "")).strip()
            if name == "Edit" and before is not None:
                host, old = before
                if text.startswith("Edited "):
                    return locator.edited(old, _read_text(host) or "").strip()
                if "old_string" in text[:80]:
                    rel = host.relative_to(self._project().resolve()).as_posix()
                    return locator.ambiguous(
                        rel, old, str(arguments.get("old_string") or "")
                    ).strip()
        except Exception:  # a hint must never break the episode
            logger.warning("locate answer failed", exc_info=True)
        return ""

    def _no_effect_code(self, name: str, arguments: Any) -> str:
        """The C# file's text before an Edit or Write, for unity.no_effect_note."""
        if self.no_effect is None or name not in ("Edit", "Write"):
            return ""
        if not isinstance(arguments, dict):
            return ""
        return _read_text(self._host_file(arguments)) or ""

    def _no_effect_note(
        self, name: str, arguments: Any, observation: str, code_before: str
    ) -> str:
        if not isinstance(arguments, dict):
            return ""
        if name in ("Edit", "Write"):
            if not observation.lstrip().startswith(("Edited ", "Wrote ")):
                return ""
            host = self._host_file(arguments)
            if host is None:
                return ""
            if host.suffix.lower() == ".cs":
                return self.no_effect.input_note(code_before, _read_text(host) or "")
            return self.no_effect.asset_note(host, edited=True)
        if name == "Read":
            host = self._host_file(arguments)
            return self.no_effect.asset_note(host, edited=False) if host else ""
        if name == "manage_prefabs" and not observation.lstrip().startswith("ERROR"):
            host = self._host_file({"file_path": arguments.get("prefab_path")})
            looked = str(arguments.get("action") or "").startswith("get_")
            return self.no_effect.asset_note(host, edited=not looked) if host else ""
        return ""

    @staticmethod
    def _with_shell_warning(observation: str, warning: str) -> str:
        # Before the "[N turns left]" line the budget appends, so it stays last.
        head, sep, tail = observation.rpartition("\n[")
        if sep and tail.endswith(" turns left]"):
            return f"{head}\n{warning}\n[{tail}"
        return f"{observation.rstrip()}\n{warning}"

    def _execute_unity(self, name: str, arguments: dict[str, Any]) -> str:
        if (
            self.toolbox is not None
            and name in ("Write", "Edit")
            and isinstance(arguments, dict)
            and under_tests(arguments.get("file_path"), self._repo_path())
        ):
            self.tests_write_blocked += 1
            observation = TESTS_READ_ONLY
        elif (
            self.no_op_edit_guard
            and name == "Edit"
            and isinstance(arguments, dict)
            and isinstance(arguments.get("old_string"), str)
            and isinstance(arguments.get("new_string"), str)
            and arguments["old_string"] == arguments["new_string"]
        ):
            self.noop_edits_refused += 1
            observation = (
                "Error: no-op Edit refused because old_string and new_string are identical. "
                "Provide a real change or read the file again."
            )
        elif self.toolbox is not None and name in self.toolbox.names:
            observation = self.toolbox.execute(name, arguments)
            if name == "manage_prefabs":
                observation = self._with_note(
                    observation, "prefab", lambda: self._prefab_note(arguments)
                )
        elif (guarded := self._guard_answer(name, arguments)) is not None:
            # v5 (unity.yaml_edit_guard): not run; what each matching place is instead.
            observation = guarded
        else:
            if (
                self.read_annotations
                and name in ("Edit", "Write")
                and isinstance(arguments, dict)
            ):
                # Text copied from an annotated Read: the notes are not in the file.
                cleaned = {
                    key: (
                        strip_annotations(value)
                        if key in _COPIED_KEYS and isinstance(value, str)
                        else value
                    )
                    for key, value in arguments.items()
                }
                if cleaned != arguments:
                    self.read_notes["stripped"] = self.read_notes.get("stripped", 0) + 1
                    arguments = cleaned
            target = self._edit_target(name, arguments)
            before = _read_text(target)
            ref_target = self._ref_check_target(name, arguments)
            ref_before = _read_text(ref_target)
            code_file = self._code_file(name, arguments)
            code_before = _read_text(code_file)
            reindent = self._reindent(name, arguments)
            respace = None if reindent is not None else self._respace(name, arguments)
            if reindent is not None:
                arguments = {
                    **arguments,
                    "old_string": reindent[0],
                    "new_string": reindent[1],
                }
            elif respace is not None:
                arguments = {
                    **arguments,
                    "old_string": respace[0],
                    "new_string": respace[1],
                }
            guard_note = self._guard_note(name, arguments)
            change_before = self._change_before(name, arguments)
            special_before = self._special_text(arguments) if self.special_values_on else None
            observation = super().execute(name, arguments)
            if guard_note and observation.lstrip().startswith("Edited "):
                observation = f"{observation.rstrip()}\n{guard_note}"
            if change_before is not None and observation.lstrip().startswith(
                ("Edited ", "Wrote ")
            ):
                self._record_change(name, arguments, change_before)
            lines = getattr(self.toolbox, "line_notes", None) if self.toolbox is not None else None
            if lines is not None and code_file is not None and observation.lstrip().startswith(("Edited ", "Wrote ")):
                lines.saw_edit(code_before or "", _read_text(code_file) or "")
            if self.toolbox is not None and name in _MUTATING_TOOLS:
                self.toolbox.mark_dirty()
            if reindent is not None and observation.lstrip().startswith("Edited "):
                self.reindented_edits += 1
                head, _, rest = observation.lstrip().partition("\n")
                observation = f"{head}\n{reindent_note(*reindent[2])}\n{rest}"
            elif respace is not None and observation.lstrip().startswith("Edited "):
                self.respaced_edits += 1
                head, _, rest = observation.lstrip().partition("\n")
                observation = f"{head}\n{respace_note(*respace[2])}\n{rest}"
            if before is not None:
                observation = self._with_edit_note(
                    observation, before, _read_text(target), arguments
                )
            outlined = False
            if name == "Read" and self.read_outline:
                shown = observation
                observation = self._outlined(arguments, observation)
                outlined = observation is not shown
            if name == "Read" and self.read_annotations and not outlined:
                observation = self._annotated(observation)
            if name == "Read" and not outlined:
                observation = self._with_line_runs(arguments, observation)
            if self.special_values_on and not outlined:
                observation = self._with_special_values(name, arguments, observation, special_before)
            if ref_target is not None and observation.lstrip().startswith(
                ("Edited ", "Wrote ")
            ):
                observation = self._with_ref_check(
                    observation, ref_target, ref_before or ""
                )
            if code_file is not None and observation.lstrip().startswith(
                ("Edited ", "Wrote ")
            ):
                observation = self._with_note(
                    observation,
                    "code",
                    lambda: self._code_note(
                        code_file, code_before or "", _read_text(code_file) or ""
                    ),
                )
        if self.fixation is not None:
            try:
                note = self.fixation.record(name, arguments, observation)
            except Exception:  # a hint must never break the episode
                note = None
            if note:
                observation = f"{observation.rstrip()}\n{note}"
        if self.test_reminder is not None:
            try:
                reminder = self.test_reminder.record(name, arguments, observation)
            except Exception:  # a hint must never break the episode
                reminder = None
            if reminder:
                observation = f"{observation.rstrip()}\n{reminder}"
        if getattr(self, "idle", None) is not None:
            try:
                word = self.idle.record(name, arguments, observation)
            except Exception:  # a hint must never break the episode
                word = None
            if word:
                observation = f"{observation.rstrip()}\n{word}"
        if getattr(self, "state_tracker", None) is not None:
            try:
                state_note = self._update_state_tracker(name, arguments, observation)
            except Exception:  # a hint must never break the episode
                state_note = ""
            if state_note:
                observation = f"{observation.rstrip()}\n{state_note}"
        if self.budget is not None:
            observation = f"{observation}\n[{self.budget.left} turns left]"
        return observation

    def _respace(
        self, name: str, arguments: Any
    ) -> tuple[str, str, tuple[int, int]] | None:
        """vf-hehe (unity.edit_respace): whitespace-tolerant Edit for C# scripts only."""
        if not self.edit_respace or name != "Edit" or not isinstance(arguments, dict):
            return None
        if _truthy(arguments.get("replace_all")):
            return None
        host = self._host_file(arguments)
        if host is None or host.suffix.lower() != ".cs":
            return None
        text = _read_text(host)
        if text is None:
            return None
        try:
            return respaced(
                text,
                str(arguments.get("old_string") or ""),
                str(arguments.get("new_string") or ""),
            )
        except Exception:
            return None

    def _update_state_tracker(
        self, name: str, arguments: Any, observation: str
    ) -> str:
        tracker = self.state_tracker
        if tracker is None:
            return ""
        tracker.snapshot()
        args = arguments if isinstance(arguments, dict) else {}
        if name == "Read" and not observation.lstrip().startswith(("FileNotFoundError", "Error")):
            tracker.mark_read(args.get("file_path") or args.get("path"))
            return ""
        mutated = False
        if name in ("Edit", "Write") and observation.lstrip().startswith(("Edited ", "Wrote ")):
            tracker.mark_edited(args.get("file_path") or args.get("path"))
            mutated = True
        elif name == "manage_prefabs" and args.get("action") == "modify_contents" and not observation.lstrip().startswith("ERROR"):
            tracker.mark_edited(args.get("prefab_path"))
            mutated = True
        elif name == "manage_components" and not observation.lstrip().startswith("ERROR"):
            scene = getattr(self.toolbox, "open_scene", None)
            if scene:
                tracker.mark_edited(scene)
            mutated = True
        elif name == "run_tests":
            first_line = observation.strip().splitlines()[0] if observation.strip() else ""
            return tracker.render(test_status=status_now(first_line[:120], observation))
        if mutated:
            tracker.own_changes()
            return tracker.render(test_status="not run on these files yet")
        return ""

    def _repo_path(self) -> str:
        return str(self.runtime.task.get("repo_path") or "/app")

    def _reindent(
        self, name: str, arguments: Any
    ) -> tuple[str, str, tuple[int, int]] | None:
        """old_string and new_string to use instead of the agent's, when R5 is on
        and the Edit would fail only on the indentation (edit_reindent.py)."""
        if not self.edit_reindent or name != "Edit" or not isinstance(arguments, dict):
            return None
        if _truthy(arguments.get("replace_all")):
            return None
        text = _read_text(self._host_file(arguments))
        if text is None:
            return None
        try:
            return reindented(
                text,
                str(arguments.get("old_string") or ""),
                str(arguments.get("new_string") or ""),
            )
        except Exception:  # an adjustment must never break the episode
            return None

    def _outlined(self, arguments: Any, observation: str) -> str:
        """The outline instead of a truncated whole-file Read of Unity YAML."""
        try:
            if not should_outline(arguments, observation):
                return observation
            host, project = self._host_file(arguments), self._project()
            if host is None or project is None:
                return observation
            rel = host.resolve().relative_to(project.resolve()).as_posix()
            outline = yaml_outline(project, rel, getattr(self.toolbox, "_guids", None))
        except Exception:  # an adjustment must never break the episode
            return observation
        if not outline:
            return observation
        self.read_outlines += 1
        return outline

    def _annotated(self, observation: str) -> str:
        """v4 P4: a Read with GUIDs, layers and undefined layer/tag names explained."""
        if self.toolbox is None or not hasattr(self.toolbox, "project_model"):
            return observation
        try:
            annotated, lines = annotate_read(self.toolbox.project_model(), observation)
        except Exception:  # an adjustment must never break the episode
            return observation
        if lines:
            self.read_notes["reads"] += 1
            self.read_notes["lines"] += lines
        return annotated

    def _open_place(self) -> str | None:
        """v7 (unity.idle_note): the condition named by the line record that was not changed yet."""
        notes = getattr(self.toolbox, "line_notes", None) if self.toolbox is not None else None
        return notes.open_place() if notes is not None else None

    def _with_line_runs(self, arguments: Any, observation: str) -> str:
        """v7 (unity.line_runs): what ran in the failing tests, on the lines of a script."""
        notes = getattr(self.toolbox, "line_notes", None) if self.toolbox is not None else None
        if notes is None or not isinstance(arguments, dict):
            return observation
        try:
            host, project = self._host_file(arguments), self._project()
            if host is None or project is None or host.suffix.lower() != ".cs":
                return observation
            return notes.annotate(host.resolve().relative_to(project.resolve()).as_posix(), observation)
        except Exception:  # a hint must never break the episode
            logger.debug("line_runs failed", exc_info=True)
            return observation

    def _special_text(self, arguments: Any) -> str | None:
        """The text of the asset file a call names (v7, unity.special_values), or None."""
        if not isinstance(arguments, dict):
            return None
        host = self._host_file(arguments)
        if host is None or host.suffix.lower() not in special_values.ASSETS:
            return None
        return _read_text(host)

    def _with_special_values(
        self, name: str, arguments: Any, observation: str, before: str | None
    ) -> str:
        """v7 (unity.special_values): where the code has a case of its own for a value shown by a
        Read, or replaced by an Edit or Write."""
        try:
            project = self._project()
            if before is None or project is None:
                return observation
            if self.special is None:
                self.special = SpecialValues(project)
            if name == "Read":
                return self.special.annotate(observation, before)
            if observation.lstrip().startswith(("Edited ", "Wrote ")):
                note = self.special.after_edit(before, self._special_text(arguments) or "")
                if note:
                    return f"{observation.rstrip()}\n{note}"
        except Exception:  # a hint must never break the episode
            logger.debug("special_values failed", exc_info=True)
        return observation

    def _guard_target(self, name: str, arguments: Any) -> tuple[str, str] | None:
        """(project-relative path, text) of the prefab or scene an Edit changes, when the
        guard is on; None otherwise."""
        if self.yaml_guard is None or name != "Edit" or not isinstance(arguments, dict):
            return None
        host, project = self._host_file(arguments), self._project()
        if host is None or project is None or host.suffix not in (".prefab", ".unity"):
            return None
        text = _read_text(host)
        if text is None:
            return None
        rel = host.resolve().relative_to(project.resolve()).as_posix()
        return rel, text.replace("\r\n", "\n")

    def _guard_arguments(self, arguments: dict[str, Any]) -> dict[str, Any]:
        if not self.read_annotations:
            return arguments
        return {
            key: (
                strip_annotations(value)
                if key in _COPIED_KEYS and isinstance(value, str)
                else value
            )
            for key, value in arguments.items()
        }

    def _guard_answer(self, name: str, arguments: Any) -> str | None:
        """v5: the guard's answer instead of running an Edit of a prefab or scene, or None."""
        try:
            target = self._guard_target(name, arguments)
            if target is None:
                return None
            return self.yaml_guard.check(
                self.toolbox.project_model(),
                target[0],
                target[1],
                self._guard_arguments(arguments),
            )
        except Exception:  # an adjustment must never break the episode
            return None

    def _guard_note(self, name: str, arguments: Any) -> str:
        """v5: for a replace_all the guard let through, the places it changes that agreed
        with their peers (worked out before the edit)."""
        try:
            target = self._guard_target(name, arguments)
            if target is None:
                return ""
            return self.yaml_guard.before_allowed(
                self.toolbox.project_model(), target[0], target[1], arguments
            )
        except Exception:  # a hint must never break the episode
            return ""

    def _change_before(self, name: str, arguments: Any) -> str | None:
        """v5 (unity.new_failure_note, unity.pass_note): the file's text before an Edit or
        Write, to describe the change; None when changes are not recorded."""
        if not getattr(self.toolbox, "tracks_changes", False) or name not in (
            "Edit",
            "Write",
        ):
            return None
        if not isinstance(arguments, dict):
            return None
        return _read_text(self._host_file(arguments)) or ""

    def _record_change(self, name: str, arguments: dict[str, Any], before: str) -> None:
        try:
            path = str(arguments.get("file_path") or arguments.get("path") or "")
            if name == "Write":
                description = f"{Path(path).name}: whole file written"
            else:
                description = describe_edit(
                    path,
                    before,
                    str(arguments.get("old_string") or ""),
                    str(arguments.get("new_string") or ""),
                )
                if _truthy(arguments.get("replace_all")):
                    places = (
                        before.count(str(arguments.get("old_string") or ""))
                        if arguments.get("old_string")
                        else 0
                    )
                    description += f" (replace_all, {places} places)"
            self.toolbox.note_change(description)
        except Exception:  # a hint must never break the episode
            return

    def _ref_check_target(self, name: str, arguments: Any) -> Path | None:
        """v4 (unity.consistency): the prefab, scene or asset an Edit or Write changes."""
        if name not in ("Edit", "Write") or not isinstance(arguments, dict):
            return None
        if not getattr(self.toolbox, "consistency", False):
            return None
        host = self._host_file(arguments)
        if host is None or host.suffix not in (".prefab", ".unity", ".asset"):
            return None
        return host

    def _with_ref_check(self, observation: str, host: Path, before: str) -> str:
        """A note when the edit left a reference pointing at nothing (consistency.edit_check)."""
        try:
            project = self._project()
            rel = host.resolve().relative_to(project.resolve()).as_posix()
            note = edit_check(
                self.toolbox.project_model(),
                rel,
                before,
                _read_text(host) or "",
                fixes=getattr(self.toolbox, "finding_fixes", False),
            )
        except Exception:  # a hint must never break the episode
            return observation
        if not note:
            return observation
        self.ref_checks += 1
        return f"{observation.rstrip()}\n{note}"

    def _code_file(self, name: str, arguments: Any) -> Path | None:
        """The host C# file an Edit or Write changes, when value notes are on."""
        if self.value_notes is None or name not in ("Edit", "Write"):
            return None
        if not isinstance(arguments, dict):
            return None
        host = self._host_file(arguments)
        if host is None and name == "Write":
            # A new file: no initializers to compare, no note.
            return None
        return host if host is not None and host.suffix.lower() == ".cs" else None

    def _project(self) -> Path | None:
        workspace = getattr(getattr(self.toolbox, "session", None), "workspace", None)
        return Path(str(workspace)) if workspace is not None else None

    def _graph(self) -> Any:
        getter = getattr(self.toolbox, "_get_graph", None)
        return getter() if callable(getter) else None

    def _code_note(self, host: Path, before: str, after: str) -> str | None:
        project, graph = self._project(), self._graph()
        if project is None or graph is None:
            return None
        rel = host.resolve().relative_to(project.resolve()).as_posix()
        return note_for_code_change(
            graph, rel, before, after, skip_references=bool(getattr(self.toolbox, "clear_notes", False))
        )

    def _prefab_note(self, arguments: Any) -> str | None:
        if not isinstance(arguments, dict):
            return None
        path = str(arguments.get("prefab_path") or "").replace("\\", "/").strip()
        index = path.find("Assets/")
        graph = self._graph()
        if index < 0 or graph is None:
            return None
        return note_for_prefab(graph, path[index:])

    def _with_note(
        self, observation: str, kind: str, make: Callable[[], str | None]
    ) -> str:
        """`observation` with a value note (once per distinct note)."""
        if self.value_notes is None:
            return observation
        try:
            note = self.value_notes.once(kind, make())
        except Exception:  # a hint must never break the episode
            note = None
        return f"{observation.rstrip()}\n{note}" if note else observation

    def _edit_target(self, name: str, arguments: Any) -> Path | None:
        """The host file an Edit call changes, when edit feedback is on and the
        file is under Assets/ (the bind-mounted folder); else None."""
        if not self.edit_feedback or name != "Edit" or not isinstance(arguments, dict):
            return None
        return self._host_file(arguments)

    def _host_file(self, arguments: dict[str, Any]) -> Path | None:
        workspace = getattr(getattr(self.toolbox, "session", None), "workspace", None)
        if workspace is None:
            return None
        return host_asset_path(
            arguments.get("file_path") or arguments.get("path"),
            self._repo_path(),
            Path(str(workspace)),
        )

    def _with_edit_note(
        self,
        observation: str,
        before: str,
        after: str | None,
        arguments: dict[str, Any],
    ) -> str:
        try:
            note = edit_note(before, after, arguments, observation)
        except Exception:  # a hint must never break the episode
            note = None
        if not note:
            return observation
        edited = observation.lstrip().startswith("Edited ")
        key = "edited_lines" if edited else "closest_text"
        self.edit_notes[key] += 1
        return f"{observation.rstrip()}\n{note}"

    def _with_pod_recovery(self, operation: Callable[[], _Result]) -> _Result:
        if self.toolbox is None:
            return super()._with_pod_recovery(operation)
        # Upstream recovery recreates the container and replays the agent's
        # edits. With Assets/ bind-mounted from the host those edits are still
        # there, and the container's setup would reset files under them, so a
        # lost container fails the attempt and the runner starts a fresh one.
        return operation()
