"""Leaf environment and chat-client wrappers for Leaf-Unity.

`frognano.harness.leaf.agent` is used as it is. It asks the chat client for a
completion with its own five tools and hands every tool call to the
environment, so:

- `ExtendedChatClient` adds the Unity tool schemas to each request and counts
  the steps; with loop control on it sends `LoopController`'s view of the
  history and the turn's plan (the recorded messages stay the full history);
- `ExtendedLeafEnvironment` executes the Unity tool calls on the host Editor,
  passes the others to the container as before, and (optionally) appends the
  number of turns left to each observation.

Both additions therefore appear in the recorded messages exactly as the model
saw them.
"""

from __future__ import annotations

import hashlib
import inspect
import posixpath
from collections.abc import Callable
from pathlib import Path
from typing import Any, TypeVar

from frognano.harness.leaf.environment import _MUTATING_TOOLS, LeafEnvironment
from frognano.harness.leaf.ollama_client import ensure_usage
from frognano.harness.leaf_unity.loop_control import LoopController
from frognano.harness.leaf_unity.toolbox import UnityToolbox
from frognano.runtimes.kubernetes import KubernetesTaskRuntime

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
    ) -> None:
        self.toolbox = toolbox
        self.budget = budget
        self._instruction = instruction
        self.tests_write_blocked = 0
        super().__init__(runtime)

    def instruction(self) -> str:
        text = self._instruction or super().instruction()
        if self.budget is not None:
            text = f"{text.rstrip()}\n\nYou have {self.budget.total} turns."
        return text

    def execute(self, name: str, arguments: dict[str, Any]) -> str:
        if (
            self.toolbox is not None
            and name in ("Write", "Edit")
            and isinstance(arguments, dict)
            and under_tests(arguments.get("file_path"), self._repo_path())
        ):
            self.tests_write_blocked += 1
            observation = TESTS_READ_ONLY
        elif self.toolbox is not None and name in self.toolbox.names:
            observation = self.toolbox.execute(name, arguments)
        else:
            observation = super().execute(name, arguments)
            if self.toolbox is not None and name in _MUTATING_TOOLS:
                self.toolbox.mark_dirty()
        if self.budget is not None:
            observation = f"{observation}\n[{self.budget.left} turns left]"
        return observation

    def _repo_path(self) -> str:
        return str(self.runtime.task.get("repo_path") or "/app")

    def _with_pod_recovery(self, operation: Callable[[], _Result]) -> _Result:
        if self.toolbox is None:
            return super()._with_pod_recovery(operation)
        # Upstream recovery recreates the container and replays the agent's
        # edits. With Assets/ bind-mounted from the host those edits are still
        # there, and the container's setup would reset files under them, so a
        # lost container fails the attempt and the runner starts a fresh one.
        return operation()
