"""unity.act_gate_tokens (vf-hehe): an attempt that fills the context and has changed nothing has to act.

Seen on Nanbeige 4.3 3B with v7 (2026-12-27): five of seven failed attempts read until the context or the time was used up
and never made one edit. A note that asks for an edit is rarely followed (all models: an edit within three turns after 60 of
317 notes, against 104 of 678 without one at a similar point). So this is not a note: from the first turn whose prompt has at
least `tokens` tokens while nothing has been changed, a call runs only when it can change the project or runs the tests.

The first form (two turns, "Not run", with the number of turns left) was followed in 0 of 4 attempts: the thinking took it for a
broken tool or waited. Now the text says that it is the harness and no error, names what may be used, and does not say when
reading opens. It opens when a file of the game has really changed (a script written to /tmp does not count, and its output is
held back), or after MAX_TURNS turns, so that a model without any idea is not locked in.

With 50,000 tokens the point is reached by 0 of the attempts of Qwen3.5-4B that passed in the stored runs of v7, v7.1, vf8 and
vf9 (9 of all 239). The number was picked on stored runs. No model or game is named to the agent.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from frognano.harness.leaf_unity.turn_state import TEST_TOOL, ToolCall, changes_project

MAX_TURNS = 6
PAUSED = (
    "[harness] Reading and searching are paused by the harness. This is not a tool error. Correct the line or value you think is "
    "wrong now: Edit, Write, manage_prefabs modify_contents, manage_components, or Bash that writes the file. Then call run_tests."
)
NO_CHANGE = "[harness] The command ran, but no file of the game has changed, so its output is not shown.\n"


def _call(name: str, arguments: Any, observation: str) -> ToolCall:
    args = arguments if isinstance(arguments, dict) else {}
    return ToolCall("", name, json.dumps(args, ensure_ascii=False, default=str), args, observation)


def made_change(name: str, arguments: Any, observation: str) -> bool:
    """Whether the call really changed the project. `changes_project` takes only a result that starts with ERROR for a failure;
    most refused Edits start with ValueError (17 of 23 in the stored runs of v7), and those must not open the gate."""
    if name in ("Edit", "Write"):
        return observation.lstrip().startswith(("Edited ", "Wrote "))
    return changes_project(_call(name, arguments, observation))


class ActGate:
    def __init__(
        self,
        tokens: int,
        *,
        prompt_tokens: Callable[[], int],
        turn: Callable[[], int],
        differs: Callable[[], bool] = lambda: True,
    ) -> None:
        self.tokens = int(tokens)
        self.prompt_tokens = prompt_tokens  # of the request that made the coming calls
        self.turn = turn
        self.differs = differs  # whether a file of the game is not as it was at the start of the attempt
        self.changed = False
        self.turns: list[int] = []  # the turns in which reading was paused
        self.stats: dict[str, Any] = {"turns": [], "refused": 0, "withheld": 0, "changed_after": None}

    def _paused(self) -> bool:
        if self.changed:
            return False
        turn = self.turn()
        if turn not in self.turns:
            if len(self.turns) >= MAX_TURNS or (not self.turns and self.prompt_tokens() < self.tokens):
                return False
            self.turns.append(turn)
            self.stats["turns"] = list(self.turns)
        return True

    def refuse(self, name: str, arguments: Any) -> str | None:
        """What a call gets instead of being run, or None when it may run."""
        if not self._paused() or name == TEST_TOOL or changes_project(_call(name, arguments, "")):
            return None
        self.stats["refused"] += 1
        return PAUSED

    def after(self, name: str, arguments: Any, observation: str) -> str:
        """The result of a call that ran, as the agent gets it."""
        if self.changed or not made_change(name, arguments, observation):
            return observation
        if name == "Bash" and not self.differs():
            if not self._paused():
                return observation
            self.stats["withheld"] += 1
            return NO_CHANGE + PAUSED
        self.changed = True
        if self.turns:
            self.stats["changed_after"] = self.turn() - self.turns[0]
        return observation
