"""Loop control for one episode: the view of the history and the turn's plan.

`LoopController.prepare(messages)` is called by `ExtendedChatClient` before
every request. It returns what to send (`ContextView`, G2) and how to ask
(`ThinkingPolicy`, G1). The phase is read from the full history, never from
the view, so eliding old results cannot change how a turn is asked. Every
decision is logged per turn for the trajectory (`leaf_extension.loop_control`).

With `loop:` absent or off there is no controller, and requests are exactly
those of P5.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from frognano.harness.leaf.ollama_client import LoopDetector, TurnPlan
from frognano.harness.leaf_unity.context_view import ContextView
from frognano.harness.leaf_unity.thinking_policy import ThinkingPolicy


@dataclass
class LoopController:
    policy: ThinkingPolicy | None = None
    view: ContextView | None = None
    log: list[dict[str, Any]] = field(default_factory=list)

    @classmethod
    def from_config(cls, loop: Any) -> "LoopController | None":
        """A controller for `EvalConfig.loop`, or None when loop control is off."""
        if loop is None:
            return None
        policy = None
        if loop.thinking_policy == "phase":
            policy = ThinkingPolicy(
                phase_budget_chars=dict(loop.phase_budget_chars),
                default_budget_chars=loop.default_budget_chars,
                commit_on_cut=loop.commit_on_cut,
                avoid_repeats=loop.commit_avoid_repeats,
                loop_detector=(
                    LoopDetector(**dict(loop.loop_detector))
                    if loop.detect_loops
                    else None
                ),
            )
        view = None
        if loop.context_view == "mask" or loop.past_reasoning != "as_served":
            view = ContextView(
                mask_observations=loop.context_view == "mask",
                obs_window=loop.obs_window,
                compact_every=loop.compact_every,
                mask_from_tokens=getattr(loop, "mask_from_tokens", 0),
                past_reasoning=loop.past_reasoning,
                keep_reasoning_turns=loop.keep_reasoning_turns,
            )
        if policy is None and view is None:
            return None
        return cls(policy=policy, view=view)

    def prepare(
        self, messages: list[dict[str, Any]]
    ) -> tuple[list[dict[str, Any]], TurnPlan | None]:
        entry: dict[str, Any] = {"turn": len(self.log) + 1}
        sent = messages
        if self.view is not None:
            sent, stats = self.view.build_with_stats(messages)
            entry.update(
                boundary=stats.boundary,
                elided=stats.elided,
                history_chars=stats.history_chars,
                sent_chars=stats.sent_chars,
            )
        plan = None
        if self.policy is not None:
            plan = self.policy.plan(messages)
            entry.update(
                phase=plan.phase, think=plan.think, budget_chars=plan.budget_chars
            )
        self.log.append(entry)
        return sent, plan
