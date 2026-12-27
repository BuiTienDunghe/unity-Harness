"""Wires Leaf-Unity into one evaluation job.

The runner asks for an extension per job. With `unity.enabled` and `turns_left`
both off there is none, and the job runs exactly as upstream Leaf does.
"""

from __future__ import annotations

import logging
import shlex
import time
from pathlib import Path
from typing import Any

from frognano.config import EvalConfig
from frognano.harness.leaf_unity.environment import (
    ExtendedChatClient,
    ExtendedLeafEnvironment,
    StepBudget,
    tests_digest,
)
from frognano.harness.leaf_unity import attempt_notes, game_profile, peer_flags
from frognano.harness.leaf_unity.audit_cards import with_audit_cards
from frognano.harness.leaf_unity.harmful_edits import HarmfulEdits
from frognano.harness.leaf_unity.line_notes import LineNotes
from frognano.harness.leaf_unity.loop_control import LoopController
from frognano.harness.leaf_unity.note_budget import NoteBudget
from frognano.harness.leaf_unity.toolbox import UnityToolbox
from frognano.harness.leaf_unity.tools import UNITY_TOOLS
from frognano.harness.leaf_unity.v8 import rounds as v8_rounds
from frognano.harness.leaf_unity.v8.engine import Engine
from frognano.harness.leaf_unity.v8.environment import V8ChatClient, V8Environment
from frognano.harness.leaf_unity.v8.toolbox import V8Toolbox
from frognano.harness.leaf_unity.warm_reset import AssetsSnapshot
from frognano.runtimes.kubernetes import KubernetesTaskRuntime
from frognano.unity import line_runs

logger = logging.getLogger(__name__)

UNITY_INSTRUCTION_FILE = "instruction-unity.md"
_FALLBACK_NOTE = (
    "A Unity Editor has this project open. The Unity tools (run_tests, "
    "read_console, find_gameobjects, manage_prefabs, manage_components, "
    "unity_reflect, validate_script) talk to it."
)


class LeafExtension:
    def __init__(self, config: EvalConfig, task: dict[str, Any], run_id: str) -> None:
        self.config = config
        self.task = task
        self.budget = StepBudget(config.max_steps) if config.turns_left else None
        self.session: Any | None = None
        self.toolbox: UnityToolbox | None = None
        self.client: ExtendedChatClient | None = None
        self.env: ExtendedLeafEnvironment | None = None
        self._tests_before: str | None = None
        self.engine: Engine | None = None  # unity.v8
        # The run_tests call made before the first turn (unity.pretest).
        self.pretest: dict[str, Any] | None = None
        # v8-clean (unity.fresh_attempt_warm_reset): initial Assets/ snapshot + cached base instruction.
        self._warm_snapshot: AssetsSnapshot | None = None
        self._base_instruction: str | None = None
        self.warm_reset_stats: list[dict[str, Any]] = []
        if config.unity.enabled:
            from frognano.unity.session import UnitySession

            self.session = UnitySession(task, config.unity, run_id)

    @classmethod
    def open(
        cls, config: EvalConfig, task: dict[str, Any], run_id: str
    ) -> "LeafExtension | None":
        if not (config.unity.enabled or config.turns_left):
            return None
        return cls(config, task, run_id)

    def task_overrides(self) -> dict[str, Any]:
        if self.session is None:
            return {}
        overrides: dict[str, Any] = {"docker_volumes": self.session.docker_volumes()}
        copies = self.task.get("copy_in")
        if copies:
            # A large workspace is copied in by the runtime, a folder at a time
            # (frognano/datasets/local_harbor.py). Assets/ is there already: it
            # is the session's copy of the same workspace, bind-mounted, and
            # copying it in would write every file a second time through the mount.
            overrides["copy_in"] = [
                item for item in copies if item.get("workspace_path") != "Assets"
            ]
        remove = self.config.unity.container_remove
        if remove:
            # Last, so it also removes what an earlier setup command unpacked.
            # A new list: the task dict is shared by every seed and attempt.
            overrides["setup_commands"] = [
                *(self.task.get("setup_commands") or ()),
                "rm -rf -- " + " ".join(shlex.quote(path) for path in remove),
            ]
        return overrides

    def environment(self, runtime: KubernetesTaskRuntime) -> ExtendedLeafEnvironment:
        instruction = None
        if self.session is not None:
            # After the container exists: its setup writes the project files,
            # and the Editor should import them once, not while they change.
            self.session.start()
            unity = self.config.unity
            game_profile.configure(unity)
            peer_flags.configure(unity)  # v61-peer flags, read deep in the toolbox
            v8 = bool(getattr(unity, "v8", False))
            self.toolbox = (V8Toolbox if v8 else UnityToolbox)(
                self.session,
                open_scene=unity.open_scene,
                tool_timeout_sec=unity.tool_timeout_sec,
                test_timeout_sec=unity.test_timeout_sec,
                feedback=unity.feedback,
                localize_top_k=unity.localize_top_k,
                tool_repair=getattr(unity, "tool_repair", False),
                error_hints=getattr(unity, "error_hints", False),
                consistency=getattr(unity, "consistency", False),
                finding_fixes=getattr(unity, "finding_fixes", False),
                strict_checks=getattr(unity, "strict_checks", False),
                new_failure_note=getattr(unity, "new_failure_note", False),
                pass_note=getattr(unity, "pass_note", False),
                localize_text_fixes=getattr(unity, "localize_text_fixes", False),
                anomaly_peer_filter=getattr(unity, "anomaly_peer_filter", False),
                green_minimality=getattr(unity, "green_minimality", False),
                green_minimality_revert=getattr(unity, "green_minimality_revert", False),
                strip_unstable_fields=getattr(unity, "strip_unstable_fields", False),
                locate_answers=getattr(unity, "locate_answers", False),
                undo_refuted=getattr(unity, "undo_refuted", False) and not v8,
            )
            self.toolbox.console_frames = bool(getattr(unity, "console_frames", False))
            if getattr(unity, "line_runs", False):
                project = Path(str(self.session.workspace))
                self.toolbox.line_notes = LineNotes(project, project / line_runs.RECORD)
                self.toolbox.line_notes.earlier = attempt_notes.changed_lines(getattr(self, "attempt_records", None))
            self.toolbox.clear_notes = bool(getattr(unity, "clear_notes", False))
            if getattr(unity, "undo_harmful", False) and not v8:
                self.toolbox.harmful = HarmfulEdits(
                    Path(str(self.session.workspace)),
                    self.toolbox._probe_failures,
                    self.toolbox._resync_now,
                    targeted=bool(getattr(unity, "targeted_probes", False)),
                )
            if self.toolbox.refuted is not None and getattr(unity, "multi_file_safe", False):
                self.toolbox.refuted.multi_file_safe = True
            budget_n = int(getattr(unity, "note_budget", 0) or 0)
            if budget_n > 0:
                self.toolbox.note_budget = NoteBudget(max_notes=budget_n)
            self.toolbox.semantic_diff_gate = bool(getattr(unity, "semantic_diff_gate", False))
            self.toolbox.prepare()
            instruction = unity_instruction(runtime.task)
            # The bug report only (its first paragraph): the rest of the instruction is the
            # same boilerplate for every task.
            self.toolbox.context = instruction.strip().split("\n\n", 1)[0]
            self._tests_before = tests_digest(self.session.workspace)
            if v8:
                return self._v8_start(runtime)
            if unity.pretest:
                instruction, self.pretest = with_pretest(
                    instruction,
                    self.toolbox,
                    retry_busy=getattr(unity, "pretest_retry", False),
                )
            if self.toolbox.minimality is not None:
                # v61: the originals are taken after the pretest, so a file Unity rewrites during
                # the first PlayMode run is not counted as a change of the agent's.
                self.toolbox.minimality.snapshot()
            if getattr(unity, "fresh_attempt_warm_reset", False):
                snap = AssetsSnapshot(Path(str(self.session.workspace)))
                if snap.capture():
                    self._warm_snapshot = snap
            if getattr(unity, "audit_cards", False):
                # v6: static-audit cards under the first prompt (audit_cards.py).
                rank = getattr(unity, "audit_rank", False)
                instruction, self.audit_record = with_audit_cards(
                    instruction,
                    Path(str(self.session.workspace)),
                    context=rank_context(self.toolbox.context, instruction) if rank else "",
                    rank=rank,
                )
            self._base_instruction = instruction
            records = getattr(self, "attempt_records", None)
            if records:
                note = attempt_notes.render(records)
                if note:
                    instruction = f"{instruction.rstrip()}\n\n{note}\n"
                    self.attempt_note_chars = len(note)
        self.env = ExtendedLeafEnvironment(
            runtime,
            toolbox=self.toolbox,
            budget=self.budget,
            instruction=instruction,
            edit_feedback=self.config.unity.edit_feedback,
            edit_reindent=self.config.unity.edit_reindent,
            value_notes=getattr(self.config.unity, "value_notes", False),
            fixation_note=getattr(self.config.unity, "fixation_note", False),
            read_outline=getattr(self.config.unity, "read_outline", False),
            test_reminder=getattr(self.config.unity, "test_reminder", False),
            idle_note=getattr(self.config.unity, "idle_note", False),
            semantic_diff_gate=getattr(self.config.unity, "semantic_diff_gate", False),
            read_annotations=getattr(self.config.unity, "read_annotations", False),
            yaml_edit_guard=getattr(self.config.unity, "yaml_edit_guard", False),
            track_shell_changes=getattr(self.config.unity, "track_shell_changes", False),
            no_effect_note=getattr(self.config.unity, "no_effect_note", False),
            repeat_cut=int(getattr(self.config.unity, "repeat_cut", 0) or 0),
            special_values=bool(getattr(self.config.unity, "special_values", False)),
        )
        return self.env

    def can_warm_reset(self) -> bool:
        """True when this extension holds a valid Assets/ snapshot and an open Unity session."""
        return (
            self.session is not None
            and self.toolbox is not None
            and self._warm_snapshot is not None
            and self._warm_snapshot.captured
        )

    def warm_reset(
        self, runtime: KubernetesTaskRuntime, attempt_records: list[dict[str, Any]]
    ) -> ExtendedLeafEnvironment:
        """v8-clean: restore Assets/ in place, resync the open Unity Editor, and build a fresh
        environment with attempt_notes — avoiding the ~150s cold restart."""
        assert self.session is not None and self.toolbox is not None and self._warm_snapshot is not None
        self.attempt_records = list(attempt_records)
        stats = self._warm_snapshot.restore()
        self.warm_reset_stats.append(stats)
        if not stats.get("ok"):
            raise RuntimeError(f"warm_reset restore failed: {stats}")
        if stats.get("restored") or stats.get("recreated") or stats.get("removed"):
            since = int(time.time() * 1000) - 50 if stats.get("cs_changed") else None
            self.toolbox._resync_now(compiled_since_ms=since)
        # Re-initialize per-attempt toolbox wrappers while reusing the same live Unity session.
        unity = self.config.unity
        self.toolbox = UnityToolbox(
            self.session,
            open_scene=unity.open_scene,
            tool_timeout_sec=unity.tool_timeout_sec,
            test_timeout_sec=unity.test_timeout_sec,
            feedback=unity.feedback,
            localize_top_k=unity.localize_top_k,
            tool_repair=getattr(unity, "tool_repair", False),
            error_hints=getattr(unity, "error_hints", False),
            consistency=getattr(unity, "consistency", False),
            finding_fixes=getattr(unity, "finding_fixes", False),
            strict_checks=getattr(unity, "strict_checks", False),
            new_failure_note=getattr(unity, "new_failure_note", False),
            pass_note=getattr(unity, "pass_note", False),
            localize_text_fixes=getattr(unity, "localize_text_fixes", False),
            anomaly_peer_filter=getattr(unity, "anomaly_peer_filter", False),
            green_minimality=getattr(unity, "green_minimality", False),
            green_minimality_revert=getattr(unity, "green_minimality_revert", False),
            strip_unstable_fields=getattr(unity, "strip_unstable_fields", False),
            locate_answers=getattr(unity, "locate_answers", False),
            undo_refuted=getattr(unity, "undo_refuted", False),
        )
        self.toolbox.console_frames = bool(getattr(unity, "console_frames", False))
        if getattr(unity, "line_runs", False):
            project = Path(str(self.session.workspace))
            self.toolbox.line_notes = LineNotes(project, project / line_runs.RECORD)
            self.toolbox.line_notes.earlier = attempt_notes.changed_lines(self.attempt_records)
        self.toolbox.clear_notes = bool(getattr(unity, "clear_notes", False))
        if getattr(unity, "undo_harmful", False):
            self.toolbox.harmful = HarmfulEdits(
                Path(str(self.session.workspace)),
                self.toolbox._probe_failures,
                self.toolbox._resync_now,
                targeted=bool(getattr(unity, "targeted_probes", False)),
            )
        if self.toolbox.refuted is not None and getattr(unity, "multi_file_safe", False):
            self.toolbox.refuted.multi_file_safe = True
        budget_n = int(getattr(unity, "note_budget", 0) or 0)
        if budget_n > 0:
            self.toolbox.note_budget = NoteBudget(max_notes=budget_n)
        self.toolbox.semantic_diff_gate = bool(getattr(unity, "semantic_diff_gate", False))
        if self.toolbox.minimality is not None:
            self.toolbox.minimality.snapshot()
        instruction = self._base_instruction or unity_instruction(runtime.task)
        self.toolbox.context = instruction.strip().split("\n\n", 1)[0]
        if self.attempt_records:
            note = attempt_notes.render(self.attempt_records)
            if note:
                instruction = f"{instruction.rstrip()}\n\n{note}\n"
                self.attempt_note_chars = len(note)
        self.env = ExtendedLeafEnvironment(
            runtime,
            toolbox=self.toolbox,
            budget=self.budget,
            instruction=instruction,
            edit_feedback=self.config.unity.edit_feedback,
            edit_reindent=self.config.unity.edit_reindent,
            value_notes=getattr(self.config.unity, "value_notes", False),
            fixation_note=getattr(self.config.unity, "fixation_note", False),
            read_outline=getattr(self.config.unity, "read_outline", False),
            test_reminder=getattr(self.config.unity, "test_reminder", False),
            idle_note=getattr(self.config.unity, "idle_note", False),
            semantic_diff_gate=getattr(self.config.unity, "semantic_diff_gate", False),
            read_annotations=getattr(self.config.unity, "read_annotations", False),
            yaml_edit_guard=getattr(self.config.unity, "yaml_edit_guard", False),
            track_shell_changes=getattr(self.config.unity, "track_shell_changes", False),
            no_effect_note=getattr(self.config.unity, "no_effect_note", False),
            repeat_cut=int(getattr(self.config.unity, "repeat_cut", 0) or 0),
            special_values=bool(getattr(self.config.unity, "special_values", False)),
        )
        return self.env

    # --- unity.v8 --------------------------------------------------------------------------

    def _v8_start(self, runtime: KubernetesTaskRuntime) -> V8Environment:
        off = frozenset(self.config.unity.v8_off)
        self.toolbox.console_frames = False  # the failing tests carry the exceptions they report
        self.engine = Engine(
            self.toolbox,
            aside="aside" not in off,
            revert="revert" not in off,
            background="background" not in off,
            compile_check="compile" not in off,
            green_stop="green_stop" not in off,
            drop_files="drop_files" not in off,
            notebook="notebook" not in off,
            system_prompt="system_prompt" not in off,
            full_report="full_report" not in off,
            state_block="state_block" not in off,
            short_refusals="short_refusals" not in off,
            saved_values="saved_values" not in off,
            best="best" not in off,
        )
        started = time.monotonic()
        found = self.engine.begin()
        self.pretest = {"mode": self.engine.mode, "sec": round(time.monotonic() - started, 1), "shown": found is not None}
        if self.toolbox.minimality is not None:
            self.toolbox.minimality.snapshot()
        return self._v8_environment(runtime, None)

    def _v8_environment(self, runtime: KubernetesTaskRuntime, instruction: str | None) -> V8Environment:
        unity = self.config.unity
        self.env = V8Environment(
            runtime,
            engine=self.engine,
            budget=self.budget,
            instruction=instruction,
            edit_feedback=unity.edit_feedback,
            edit_reindent=unity.edit_reindent,
            value_notes=unity.value_notes,
            read_outline=unity.read_outline,
            read_annotations=unity.read_annotations,
            yaml_edit_guard=unity.yaml_edit_guard,
            repeat_cut=unity.repeat_cut,
            special_values=unity.special_values,
        )
        return self.env

    def run_rounds(self, runtime: KubernetesTaskRuntime, make_agent: Any, *, limit: int, folder: Path, **run: Any) -> dict[str, Any]:
        """unity.v8: every round of the task. `make_agent(seconds, seed shift)` gives an agent
        that is already attached; `run`: the other arguments of LeafAgent.run."""
        unity = self.config.unity

        def one(instruction: str, seconds: int, shift: int) -> tuple[dict[str, Any], float]:
            self._v8_environment(runtime, instruction)
            agent = make_agent(seconds, shift)
            trajectory = agent.run(self.env, **run)
            self.annotate(trajectory)
            waited = self.client.queue_wait_sec + self.client.thermal_wait_sec
            return trajectory, waited

        trajectory = v8_rounds.run_rounds(
            self.engine,
            one,
            lambda: v8_rounds.instruction(self.engine, self.toolbox.context, self.session.repo_path),
            limit=limit,
            most=1 if "rounds" in unity.v8_off else unity.v8_rounds,
            folder=folder,
            seed=int(run.get("seed") or 0),
        )
        trajectory["leaf_extension"]["v8"] = self.engine.record()
        return trajectory

    def _v8_attach(self, agent: Any) -> None:
        loop = LoopController.from_config(self.config.loop)
        self.client = V8ChatClient(agent.client, environment=self.env, budget=self.budget, loop=loop)
        limit = self.config.unity.v8_think_sec
        # A turn that is cut has to be asked again (commit_on_cut), or it would end the round.
        if limit and hasattr(agent.client, "think_sec") and loop is not None and loop.policy is not None and loop.policy.commit_on_cut:
            agent.client.think_sec = float(limit)
        agent.client = self.client

    def attach(self, agent: Any) -> None:
        if getattr(self, "engine", None) is not None:
            self._v8_attach(agent)
            return
        self.client = ExtendedChatClient(
            agent.client,
            extra_tools=UNITY_TOOLS if self.toolbox is not None else [],
            budget=self.budget,
            loop=LoopController.from_config(self.config.loop),
        )
        agent.client = self.client
        minimality = getattr(self.toolbox, "minimality", None) if self.toolbox else None
        refuted = getattr(self.toolbox, "refuted", None) if self.toolbox else None
        harmful = getattr(self.toolbox, "harmful", None) if self.toolbox else None
        if minimality is not None or refuted is not None or harmful is not None:
            # v61: the probing must leave the episode time to finish, and turns to act on it.
            # The agent's own clock starts later and leaves out queue waits, so this is early.
            limit = getattr(agent.config, "max_total_time_sec", None) or self.task.get(
                "agent_timeout_sec"
            )
            if limit:
                for probing in (minimality, refuted, harmful):
                    if probing is not None:
                        probing.deadline = time.monotonic() + float(limit)
            max_steps = getattr(agent.config, "max_steps", None)
            client = self.client
            if isinstance(max_steps, int) and max_steps > 0:
                self.toolbox.turns_left = lambda: max(max_steps - client.turns, 0)

    def annotate(self, trajectory: dict[str, Any]) -> None:
        """Record what the model was given; Leaf logs only its own five tools."""
        if self.client is not None and self.client.tools_seen is not None:
            trajectory["tools"] = self.client.tools_seen
        trajectory["leaf_extension"] = {
            "unity_tools": self.toolbox is not None,
            "unity_tool_calls": self.toolbox.calls if self.toolbox else 0,
            "turns_left": self.budget is not None,
            # Turns asked again with thinking off (model.retry_thinking_cutoff);
            # the cut answers are not in the messages.
            "thinking_cutoffs": self.client.thinking_cutoffs if self.client else [],
            # Every model request: turn, seconds at the server, tokens
            # (OllamaChatClient.requests; empty for other clients).
            "model_requests": self.client.model_requests if self.client else [],
        }
        understood = getattr(self.env, "understood", None)
        if understood is not None:
            # unity.v8: calls by another name that were carried out.
            trajectory["leaf_extension"]["understood"] = dict(understood)
        if self.client is not None and self.client.loop is not None:
            # What loop control decided per turn, and the turns it stopped and
            # asked again to act (frognano/harness/leaf_unity/loop_control.py).
            trajectory["leaf_extension"]["loop_control"] = {
                "turns": list(self.client.loop.log),
                "commits": self.client.commits,
            }
        if self.toolbox is not None and self.toolbox.feedback is not None:
            trajectory["leaf_extension"]["feedback"] = self.toolbox.feedback
            trajectory["leaf_extension"]["localized_runs"] = list(
                self.toolbox.localized_runs
            )
        if self.env is not None and self.env.edit_feedback:
            # Edits that showed their lines, and failed edits that showed where
            # the file is closest (frognano/harness/leaf_unity/edit_feedback.py).
            trajectory["leaf_extension"]["edit_feedback"] = dict(self.env.edit_notes)
        if self.env is not None and getattr(self.env, "edit_reindent", False):
            # Edits applied after shifting the indentation (edit_reindent.py).
            trajectory["leaf_extension"]["edit_reindent"] = self.env.reindented_edits
        if self.env is not None and getattr(self.env, "value_notes", None) is not None:
            # Serialized-value notes shown (value_notes.py).
            trajectory["leaf_extension"]["value_notes"] = dict(
                self.env.value_notes.counts
            )
        if self.env is not None and getattr(self.env, "read_outline", False):
            # Whole-file Reads of large Unity YAML answered with an outline (read_outline.py).
            trajectory["leaf_extension"]["read_outlines"] = self.env.read_outlines
        if (
            self.env is not None
            and getattr(self.env, "test_reminder", None) is not None
        ):
            # Reminders after three untested changes (fixation.py, UntestedChangeReminder).
            trajectory["leaf_extension"][
                "test_reminders"
            ] = self.env.test_reminder.reminded
        if self.toolbox is not None and getattr(self.toolbox, "tool_repair", False):
            # manage_prefabs calls repaired or annotated, by kind (prefab_fields.py).
            trajectory["leaf_extension"]["tool_repairs"] = dict(self.toolbox.repairs)
        if self.toolbox is not None and getattr(self.toolbox, "error_hints", False):
            # Failed manage_* calls that got a v4 hint, by kind (error_hints.py).
            trajectory["leaf_extension"]["error_hints"] = dict(self.toolbox.hints)
        if self.toolbox is not None and getattr(self.toolbox, "consistency", False):
            # Test runs that showed the v4 checks, and the findings shown by kind
            # (consistency.py).
            trajectory["leaf_extension"]["consistency"] = {
                "runs": self.toolbox.check_runs,
                "findings": dict(self.toolbox.checks),
                "edit_ref_notes": (
                    getattr(self.env, "ref_checks", 0) if self.env is not None else 0
                ),
            }
        if self.env is not None and getattr(self.env, "read_annotations", False):
            # Read observations annotated, and lines annotated (consistency.annotate_read).
            trajectory["leaf_extension"]["read_annotations"] = dict(self.env.read_notes)
        if self.env is not None and getattr(self.env, "yaml_guard", None) is not None:
            # v5: Edits of prefabs and scenes answered by the guard (edit_guidance.py).
            trajectory["leaf_extension"]["yaml_edit_guard"] = dict(
                self.env.yaml_guard.stats
            )
        if self.toolbox is not None and getattr(self.toolbox, "finding_fixes", False):
            # v5: ready Edits shown in the checks' findings.
            trajectory["leaf_extension"]["finding_fixes"] = self.toolbox.fixes_shown
        if (
            self.toolbox is not None
            and getattr(self.toolbox, "changes", None) is not None
        ):
            # v5: test runs that noted a failure first seen after the agent's changes.
            trajectory["leaf_extension"][
                "new_failure_notes"
            ] = self.toolbox.changes.notes
        if self.toolbox is not None and getattr(self.toolbox, "pass_note", False):
            # v5: test runs with every visible test passing that asked to finish.
            trajectory["leaf_extension"]["pass_notes"] = self.toolbox.pass_notes
        if self.env is not None and getattr(self.env, "fixation", None) is not None:
            # Fixation notes shown and their targets (fixation.py).
            trajectory["leaf_extension"]["fixation_notes"] = sorted(
                self.env.fixation.fired_for
            )
        audit_record = getattr(self, "audit_record", None)
        if audit_record is not None:
            trajectory["leaf_extension"]["audit_cards"] = dict(audit_record)
        shell = getattr(self.env, "shell_changes", None) if self.env else None
        if shell is not None:
            trajectory["leaf_extension"]["shell_changes"] = dict(shell.stats)
        locator = getattr(self.toolbox, "locator", None) if self.toolbox else None
        if locator is not None:
            trajectory["leaf_extension"]["locate_answers"] = dict(locator.stats)
        refuted = getattr(self.toolbox, "refuted", None) if self.toolbox else None
        if refuted is not None:
            trajectory["leaf_extension"]["undo_refuted"] = dict(refuted.stats)
        harmful = getattr(self.toolbox, "harmful", None) if self.toolbox else None
        if harmful is not None:
            trajectory["leaf_extension"]["undo_harmful"] = dict(harmful.stats)
        if self.env is not None and getattr(self.env, "idle", None) is not None:
            trajectory["leaf_extension"]["idle_note"] = dict(self.env.idle.stats)
        if self.env is not None and getattr(self.env, "special_values_on", False):
            special = self.env.special
            trajectory["leaf_extension"]["special_values"] = special.stats if special else {"lines": 0, "edits": 0}
        watch = getattr(self.env, "repeat_watch", None) if self.env else None
        if watch is not None:
            trajectory["leaf_extension"]["repeat_cut"] = dict(watch.stats)
        if self.toolbox is not None and getattr(self.toolbox, "line_notes", None) is not None:
            trajectory["leaf_extension"]["line_runs"] = dict(self.toolbox.line_notes.stats)
        if self.toolbox is not None and getattr(self.toolbox, "console_frames", False):
            trajectory["leaf_extension"]["console_frames"] = dict(self.toolbox.console_frame_stats)
        if getattr(self, "attempt_records", None):
            trajectory["leaf_extension"]["attempt_notes"] = {
                "earlier_attempts": len(self.attempt_records),
                "chars": int(getattr(self, "attempt_note_chars", 0)),
            }
        no_effect = getattr(self.env, "no_effect", None) if self.env else None
        if no_effect is not None:
            trajectory["leaf_extension"]["no_effect_notes"] = dict(no_effect.stats)
        minimality = getattr(self.toolbox, "minimality", None) if self.toolbox else None
        if minimality is not None:
            # v61: the green-minimality check (green_minimality.py).
            trajectory["leaf_extension"]["green_minimality"] = {
                **minimality.stats,
                "notes": self.toolbox.minimality_notes,
            }
        if self.toolbox is not None and getattr(self.toolbox, "note_budget", None) is not None:
            trajectory["leaf_extension"]["note_budget"] = dict(self.toolbox.note_budget.stats)
        if self.warm_reset_stats:
            trajectory["leaf_extension"]["warm_resets"] = list(self.warm_reset_stats)
        pretest = getattr(self, "pretest", None)
        if pretest is not None:
            # The run_tests call before the first turn; it is also counted in
            # unity_tool_calls, so subtract it there for the agent's own calls.
            trajectory["leaf_extension"]["pretest"] = dict(pretest)
        if self.session is not None:
            # Attempts to change the tests: Write/Edit calls refused, and
            # whether the folder differs at the end (a change made via Bash).
            trajectory["leaf_extension"]["tests_write_blocked"] = (
                self.env.tests_write_blocked if self.env else 0
            )
            trajectory["leaf_extension"]["tests_changed"] = (
                self._tests_before is not None
                and tests_digest(self.session.workspace) != self._tests_before
            )
        keep = (
            self.config.unity.keep_assets or self.task.get("verifier_kind") == "unity"
        )
        if self.session is not None and keep:
            # Where the runner writes this trajectory. The copy itself is made
            # when the session closes, after the Editor has stopped (a task
            # whose verifier is Unity is graded from it, so it is always kept).
            # An attempt the runner retries is overwritten by the next.
            name = f"assets_seed-{trajectory['seed']}"
            self.session.assets_snapshot = (
                self.config.output_dir.expanduser()
                / "trajectories"
                / str(trajectory["instance_id"])
                / name
            )
            trajectory["leaf_extension"]["final_assets"] = name

    def visible_failures(self, stop_at: float | None = None) -> int | None:
        """unity.fresh_attempt: failing visible tests on the project as the agent left it (the
        mode of the run before the first turn); None when there is no Unity toolbox or the
        tests could not be run."""
        if self.toolbox is None:
            return None
        mode = str((self.pretest or {}).get("mode") or "PlayMode")
        return self.toolbox.visible_failures(mode, stop_at)

    def close(self) -> None:
        if self.toolbox is not None:
            try:
                self.toolbox.close()
            except Exception:  # noqa: BLE001
                logger.exception("Unity toolbox did not close cleanly")
        if self.session is None:
            return
        try:
            self.session.close()
        except Exception:  # noqa: BLE001 - see below
            # The runner calls this in a `finally` block, before it closes the
            # container. An exception here would replace the result of an
            # episode that has already been graded and leave the container
            # running, so a failed clean-up is logged and nothing more.
            logger.exception("Unity session did not close cleanly")


PRETEST_HEADER = (
    "Before your first turn, run_tests was called once on the project as given "
    "(mode PlayMode). Its result:"
)


_BUSY = "could not start tests: busy"


def with_pretest(
    instruction: str, toolbox: Any, retry_busy: bool = False, wait_sec: float = 20.0
) -> tuple[str, dict[str, Any]]:
    """The instruction with one run_tests result under it (unity.pretest, R1).

    The result is exactly what the agent's own run_tests call would return at
    this point, rendered by the toolbox in the episode's feedback condition (F0
    shows only PASS or FAIL), so every condition gets one run of its own kind.
    Projects without PlayMode tests run EditMode instead. A failed call leaves
    the instruction as it was."""
    started = time.monotonic()
    mode = "PlayMode"
    try:
        result = toolbox.execute("run_tests", {"mode": mode})
        if result.strip() == "This project has no PlayMode tests.":
            mode = "EditMode"
            result = toolbox.execute("run_tests", {"mode": mode})
        # v6 (unity.pretest_retry): an Editor still busy (e.g. leaving play mode on a loaded
        # machine) answers "busy"; wait and ask again, at most 3 more times.
        tries = 0
        while retry_busy and _BUSY in result and tries < 3:
            tries += 1
            time.sleep(wait_sec)
            result = toolbox.execute("run_tests", {"mode": mode})
    except Exception:  # noqa: BLE001 - the episode must still start
        logger.exception("run_tests before the first turn failed")
        result = ""
    record = {
        "mode": mode,
        "sec": round(time.monotonic() - started, 1),
        "chars": len(result),
        "shown": bool(result.strip())
        and not result.startswith("ERROR")
        and not (retry_busy and _BUSY in result),
    }
    if not record["shown"]:
        return instruction, record
    header = PRETEST_HEADER.replace("PlayMode", mode)
    return f"{instruction.rstrip()}\n\n{header}\n{result.rstrip()}\n", record


def rank_context(bug_report: str, instruction: str) -> str:
    """v61 (unity.audit_rank): the bug report and the pretest result under the instruction
    (from PRETEST_HEADER on); the bug report alone when there is no pretest result."""
    start = instruction.find(PRETEST_HEADER[: PRETEST_HEADER.index(" on the project")])
    pretest = instruction[start:] if start >= 0 else ""
    return f"{bug_report}\n{pretest}".strip()


def unity_instruction(task: dict[str, Any]) -> str:
    path = Path(str(task.get("tests_dir") or "")).parent / UNITY_INSTRUCTION_FILE
    if path.is_file():
        return path.read_text(encoding="utf-8")
    return f"{str(task['instruction']).rstrip()}\n\n{_FALLBACK_NOTE}"
