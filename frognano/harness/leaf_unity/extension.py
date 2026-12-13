"""Wires Leaf-Unity into one evaluation job.

The runner asks for an extension per job. With `unity.enabled` and `turns_left`
both off there is none, and the job runs exactly as upstream Leaf does.
"""

from __future__ import annotations

import logging
import shlex
from pathlib import Path
from typing import Any

from frognano.config import EvalConfig
from frognano.harness.leaf_unity.context_manager import (
    ContextManager,
    ContextManagerConfig,
)
from frognano.harness.leaf_unity.environment import (
    ExtendedChatClient,
    ExtendedLeafEnvironment,
    StepBudget,
    tests_digest,
)
from frognano.harness.leaf_unity.loop_guard import (
    LoopGuardConfig as RuntimeLoopGuardConfig,
    ToolLoopGuard,
)
from frognano.harness.leaf_unity.toolbox import UnityToolbox
from frognano.harness.leaf_unity.tools import UNITY_TOOLS
from frognano.runtimes.kubernetes import KubernetesTaskRuntime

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
        self.context_manager: ContextManager | None = (
            ContextManager(
                ContextManagerConfig(
                    enabled=config.context_management.enabled,
                    mask_window_turns=config.context_management.mask_window_turns,
                    min_mask_chars=config.context_management.min_mask_chars,
                    prune_old_reasoning=config.context_management.prune_old_reasoning,
                    pin_latest_test=config.context_management.pin_latest_test,
                    inject_working_memory=config.context_management.inject_working_memory,
                )
            )
            if config.context_management.enabled
            else None
        )
        self.loop_guard: ToolLoopGuard | None = (
            ToolLoopGuard(
                RuntimeLoopGuardConfig(
                    enabled=config.loop_guard.enabled,
                    repeat_threshold=config.loop_guard.repeat_threshold,
                    stuck_test_threshold=config.loop_guard.stuck_test_threshold,
                )
            )
            if config.loop_guard.enabled
            else None
        )
        self._tests_before: str | None = None
        if config.unity.enabled:
            from frognano.unity.session import UnitySession

            self.session = UnitySession(task, config.unity, run_id)

    @classmethod
    def open(
        cls, config: EvalConfig, task: dict[str, Any], run_id: str
    ) -> "LeafExtension | None":
        if not (
            config.unity.enabled
            or config.turns_left
            or config.context_management.enabled
            or config.loop_guard.enabled
        ):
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
            self.toolbox = UnityToolbox(
                self.session,
                open_scene=unity.open_scene,
                tool_timeout_sec=unity.tool_timeout_sec,
                test_timeout_sec=unity.test_timeout_sec,
                feedback=unity.feedback,
                localize_top_k=unity.localize_top_k,
            )
            self.toolbox.prepare()
            instruction = unity_instruction(runtime.task)
            self._tests_before = tests_digest(self.session.workspace)
        self.env = ExtendedLeafEnvironment(
            runtime,
            toolbox=self.toolbox,
            budget=self.budget,
            instruction=instruction,
            loop_guard=self.loop_guard,
        )
        return self.env

    def attach(self, agent: Any) -> None:
        self.client = ExtendedChatClient(
            agent.client,
            extra_tools=UNITY_TOOLS if self.toolbox is not None else [],
            budget=self.budget,
            context_manager=self.context_manager,
        )
        agent.client = self.client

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
        }
        if self.toolbox is not None and self.toolbox.feedback is not None:
            trajectory["leaf_extension"]["feedback"] = self.toolbox.feedback
            trajectory["leaf_extension"]["localized_runs"] = list(
                self.toolbox.localized_runs
            )
        if self.context_manager is not None:
            trajectory["leaf_extension"]["context_management"] = (
                self.context_manager.summary()
            )
        if self.loop_guard is not None:
            trajectory["leaf_extension"]["loop_guard"] = self.loop_guard.summary()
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


def unity_instruction(task: dict[str, Any]) -> str:
    path = Path(str(task.get("tests_dir") or "")).parent / UNITY_INSTRUCTION_FILE
    if path.is_file():
        return path.read_text(encoding="utf-8")
    return f"{str(task['instruction']).rstrip()}\n\n{_FALLBACK_NOTE}"
