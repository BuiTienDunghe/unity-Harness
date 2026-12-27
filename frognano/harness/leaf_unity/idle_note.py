"""unity.idle_note (v7): a word after many calls that change nothing and test nothing.

On the past Unity episodes of the 4B models 205 of 270 failed attempts had a stretch of 16 or more turns without a change
or a test run, against 130 of 472 clean ones; the longest were spent paging through a scene of 60,000 lines. By then the
first prompt, with what the harness found, is far back in the context.

After EVERY calls in a row without a change or a test run (at most MAX_NOTES times per attempt) one line is added to the
result: the place where the failing tests stopped, when the recording of the lines (line_notes.py) names a condition the
agent has not changed; otherwise only that a wrong edit costs one test run, because the harness puts it back
(refuted_edits.py). Nothing here knows a game or a reference fix.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from frognano.harness.leaf_unity.turn_state import TEST_TOOL, ToolCall, changes_project, classify_test_output

EVERY = 10
MAX_NOTES = 3


class IdleWatch:
    def __init__(self, open_place: Callable[[], str | None], *, calm: bool = False) -> None:
        # The named condition not changed yet, as "`text` (Method, file:line)"; None without one.
        self.open_place = open_place
        self.calm = bool(calm)
        # unity.idle_by_turns, set by the environment: the number of the running turn. A model that makes three calls a turn
        # had all its notes within its first eleven turns (Nanbeige, 7 attempts), before it had found anything.
        self.turn: Callable[[], int] | None = None
        self._counted: int | None = None
        self.idle = 0
        self.green = False  # the last run passed and nothing has changed since
        self.stats = {"notes": 0, "with_place": 0, "longest": 0}

    def record(self, name: str, arguments: Any, observation: str) -> str | None:
        """Record one executed call; the note to append to its result, or None."""
        args = arguments if isinstance(arguments, dict) else {}
        call = ToolCall(
            call_id="",
            name=name,
            raw_arguments=json.dumps(args, ensure_ascii=False, default=str),
            arguments=args,
            observation=observation,
        )
        if name == TEST_TOOL:
            self.idle, self.green = 0, classify_test_output(observation).status == "pass"
            return None
        if changes_project(call):
            self.idle, self.green = 0, False
            return None
        if self.turn is not None:
            turn = self.turn()
            if turn == self._counted:
                return None
            self._counted = turn
        self.idle += 1
        self.stats["longest"] = max(self.stats["longest"], self.idle)
        if self.idle % EVERY or self.green or self.stats["notes"] >= MAX_NOTES:
            return None
        self.stats["notes"] += 1
        head = f"[harness] {self.idle} {'calls' if self.turn is None else 'turns'} in a row without a change or a test run."
        place = self.open_place()
        if place:
            self.stats["with_place"] += 1
            return (
                f"{head} The failing tests stopped at {place}, and that line has not been changed yet. Decide about it now: "
                "correct it and run the tests, or say in one sentence why it is right."
            )
        if self.calm:
            return (
                f"{head} State your root-cause hypothesis in one sentence, make the minimal targeted "
                "fix for that cause (avoid workarounds), and run the tests."
            )
        return (
            f"{head} Make the most likely correction now, in one place, and run the tests: "
            "an edit that changes no test result is put back by the harness, so a wrong guess costs one run."
        )
