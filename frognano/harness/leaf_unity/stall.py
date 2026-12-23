"""unity.repeat_cut: an attempt ends when one call keeps giving one result.

A small model that is stuck sends the same tool call again and again and gets the same
answer each time (seen on unseen faults: the same failing Edit 17 times in a row, until
the step limit). Those steps cannot change anything. With `unity.repeat_cut: N`, the
attempt ends as soon as the same call (name and arguments) has given the same result N
times in a row; its exit reason is "stalled". With unity.fresh_attempt on, the time that
is left goes to the next attempt.

Two calls that take turns are the same standstill (seen on a development fault: an Edit and the
Edit that takes it back, seven times over): the attempt also ends when a pair of different
calls, with the same two results, has come N times in a row.

Only exact repeats count, so a test run after an edit, or a second Read of a file that
has changed, never ends an attempt. On the 34 unseen RedRunner faults no clean attempt
of v6.1/v6.2 had three in a row; 3 of the 11 failed ones did.
"""

from __future__ import annotations

import json
from collections import deque
from typing import Any

# The start of the result is compared: notes added at its end (turns left) may differ.
RESULT_HEAD = 400


class RepeatWatch:
    def __init__(self, limit: int) -> None:
        self.limit = int(limit)
        self._last: tuple[str, str, str] | None = None
        self.run = 0
        self.longest = 0
        self.cut_at_call = 0
        self.calls = 0
        self._recent: deque[tuple[str, str, str]] = deque(maxlen=max(2 * self.limit, 2))

    def saw(self, name: str, arguments: Any, observation: str) -> bool:
        """Record one finished call; True when the attempt must end now."""
        self.calls += 1
        try:
            sent = json.dumps(arguments, sort_keys=True, default=str)
        except (TypeError, ValueError):
            sent = repr(arguments)
        key = (str(name), sent, str(observation)[:RESULT_HEAD])
        self.run = self.run + 1 if key == self._last else 1
        self._last = key
        self.longest = max(self.longest, self.run)
        self._recent.append(key)
        seen = list(self._recent)
        in_turns = len(seen) == 2 * self.limit and seen[0] != seen[1] and seen[2:] == seen[:-2]
        if self.limit >= 2 and (self.run >= self.limit or in_turns) and not self.cut_at_call:
            self.cut_at_call = self.calls
            return True
        return False

    @property
    def stats(self) -> dict[str, int]:
        return {"limit": self.limit, "longest_run": self.longest, "cut_at_call": self.cut_at_call}
