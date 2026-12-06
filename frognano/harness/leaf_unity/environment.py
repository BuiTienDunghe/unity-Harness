"""Leaf environment and chat-client wrappers for Leaf-Unity.

`frognano.harness.leaf.agent` is used as it is. It asks the chat client for a
completion with its own five tools and hands every tool call to the
environment, so:

- `ExtendedChatClient` adds the Unity tool schemas to each request and counts
  the steps;
- `ExtendedLeafEnvironment` executes the Unity tool calls on the host Editor,
  passes the others to the container as before, and (optionally) appends the
  number of turns left to each observation.

Both additions therefore appear in the recorded messages exactly as the model
saw them.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, TypeVar

from frognano.harness.leaf.environment import _MUTATING_TOOLS, LeafEnvironment
from frognano.harness.leaf_unity.toolbox import UnityToolbox
from frognano.runtimes.kubernetes import KubernetesTaskRuntime

_Result = TypeVar("_Result")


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
    ) -> None:
        self.inner = inner
        self.extra_tools = list(extra_tools or [])
        self.budget = budget
        self.tools_seen: list[dict[str, Any]] | None = None

    @property
    def queue_wait_sec(self) -> float:
        return float(getattr(self.inner, "queue_wait_sec", 0.0) or 0.0)

    @property
    def llm_sec(self) -> float:
        return float(getattr(self.inner, "llm_sec", 0.0) or 0.0)

    def complete(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]],
    ) -> Any:
        if self.budget is not None:
            self.budget.used += 1
        self.tools_seen = [*tools, *self.extra_tools]
        return self.inner.complete(messages, tools=self.tools_seen)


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
        super().__init__(runtime)

    def instruction(self) -> str:
        text = self._instruction or super().instruction()
        if self.budget is not None:
            text = f"{text.rstrip()}\n\nYou have {self.budget.total} turns."
        return text

    def execute(self, name: str, arguments: dict[str, Any]) -> str:
        if self.toolbox is not None and name in self.toolbox.names:
            observation = self.toolbox.execute(name, arguments)
        else:
            observation = super().execute(name, arguments)
            if self.toolbox is not None and name in _MUTATING_TOOLS:
                self.toolbox.mark_dirty()
        if self.budget is not None:
            observation = f"{observation}\n[{self.budget.left} turns left]"
        return observation

    def _with_pod_recovery(self, operation: Callable[[], _Result]) -> _Result:
        if self.toolbox is None:
            return super()._with_pod_recovery(operation)
        # Upstream recovery recreates the container and replays the agent's
        # edits. With Assets/ bind-mounted from the host those edits are still
        # there, and the container's setup would reset files under them, so a
        # lost container fails the attempt and the runner starts a fresh one.
        return operation()
