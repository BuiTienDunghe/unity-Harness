"""How much each turn may think, from what the model has just been shown (G1).

Before every request the policy reads the history Leaf passes to its client,
finds the phase of the coming turn (`turn_state.phase_after`: start, after
navigation, after an edit, after tests passed, failed or did not compile) and
returns a `TurnPlan`:

- a budget of 0 for the phase asks the turn with thinking off;
- a positive budget streams the thinking and stops it at that many characters;
- no budget leaves only max_tokens_per_turn.

A turn whose thinking is stopped (budget, loop detector) or cut is asked again
with thinking off and with its own notes (`commit_on_cut`), so it still ends in
an action; a budget without that would end the episode, so it is refused.
With `avoid_repeats`, the plan also carries the calls made since the project
last changed, and a commit that repeats one is asked again (ollama_client).
A policy with no budget, no detector and only `commit_on_cut` changes nothing
until a turn is really cut at max_tokens_per_turn (the rescue-only arms).

The phase depends only on test statuses that every feedback condition reports
(pass, fail, compile error), never on F3/F4 localisation, so the same policy
runs in F0..F4. Budgets are per model: one rule (a quantile of the model's own
reasoning on the dev tasks, scripts/loop_baseline.py) gives each its values.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from frognano.harness.leaf.ollama_client import LoopDetector, TurnPlan
from frognano.harness.leaf_unity.turn_state import (
    PHASES,
    calls_since_last_change,
    parse_history,
    phase_after,
)


@dataclass(frozen=True)
class ThinkingPolicy:
    phase_budget_chars: dict[str, int | None] = field(default_factory=dict)
    default_budget_chars: int | None = None
    commit_on_cut: bool = False
    loop_detector: LoopDetector | None = None
    avoid_repeats: bool = False

    def __post_init__(self) -> None:
        unknown = sorted(set(self.phase_budget_chars) - set(PHASES))
        if unknown:
            raise ValueError(f"unknown phases {unknown}; known: {list(PHASES)}")
        budgets = [*self.phase_budget_chars.values(), self.default_budget_chars]
        if any(value is not None and value < 0 for value in budgets):
            raise ValueError("thinking budgets cannot be negative")
        stops = any(value for value in budgets) or self.loop_detector is not None
        if stops and not self.commit_on_cut:
            raise ValueError(
                "a thinking budget or loop detector needs commit_on_cut: a turn "
                "stopped without it would end the episode"
            )
        if self.avoid_repeats and not self.commit_on_cut:
            raise ValueError("avoid_repeats checks commits: it needs commit_on_cut")

    def budget_for(self, phase: str) -> int | None:
        if phase in self.phase_budget_chars:
            return self.phase_budget_chars[phase]
        return self.default_budget_chars

    def plan(self, messages: list[dict[str, Any]]) -> TurnPlan:
        turns = parse_history(messages)
        phase = phase_after(turns[-1] if turns else None)
        budget = self.budget_for(phase)
        think = budget is None or budget > 0
        return TurnPlan(
            phase=phase,
            think=think,
            budget_chars=budget if think else None,
            loop_detector=self.loop_detector if think else None,
            commit_on_cut=self.commit_on_cut,
            avoid_calls=(
                calls_since_last_change(turns)
                if self.avoid_repeats and think
                else None
            ),
        )
