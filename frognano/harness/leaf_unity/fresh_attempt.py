"""unity.fresh_attempt: a second attempt when the first one ends with failing tests.

A small model that has gone wrong keeps its wrong reading of the bug in the chat and
follows it for the rest of its steps. When an attempt has stopped (the model said it was
done, or its steps ran out), the harness runs the visible tests once more on the project
as it is. Every test passing: the attempt is kept. Tests still failing, and enough of the
time limit left: the attempt is given up, and one more starts from the task's original
project, with an empty chat and another sampling seed, on what is left of the same time
limit. Nothing is carried from the first attempt into the second: a list of "what did
not work" would also steer the model away from the right file when the first attempt
edited that file wrongly.

Only the visible tests decide. What the model says about its own fix, and the hidden
tests, play no part. When the tests cannot be run, the attempt is kept (the behaviour
without the flag). The first attempt is still graded, for the record only, after the
decision has been made: its grade says what one attempt alone would have scored.

Limits: at most one second attempt per task; each attempt has the config's own step
limit, so a task can use up to twice the steps; the time limit is shared.

v7 (`unity.fresh_attempt_max: N`): up to N more attempts instead of one, each judged the
same way, as long as the time limit lasts. On unseen faults every failed attempt ended at
the step limit with 4 to 16 of the 30 minutes used, so the time for more attempts is
there. `unity.fresh_attempt_restart_sec` is charged to the time limit for each of them
(the Editor has to start again), so more attempts never mean more time than one attempt
may use.
"""

from __future__ import annotations

import logging
import time
from typing import Any, Callable

logger = logging.getLogger(__name__)

MAX_EXTRA = 1
# A second attempt with less agent time than this left is not started.
MIN_LEFT_SEC = 300
# The longest the check of the first attempt may take.
CHECK_MAX_SEC = 300
# Added to the sampling seed of the second attempt (same seed + same prompt replays).
SEED_STEP = 7919

SECOND = "second attempt: visible tests still fail"
KEPT_GREEN = "kept: every visible test passes"
KEPT_UNKNOWN = "kept: the visible tests could not be run"
KEPT_NO_TIME = "kept: not enough of the time limit left"


class Rounds:
    """The attempts of one task. With the flag off every method leaves the run as it was."""

    def __init__(
        self, enabled: bool, max_extra: int = MAX_EXTRA, restart_sec: float = 0.0, exclude_waits: bool = False
    ) -> None:
        self.enabled = enabled
        # unity.fresh_attempt_exclude_waits: waits for the model server are not charged (see wants_another).
        self.exclude_waits = bool(exclude_waits)
        # unity.attempt_notes: one record per given-up attempt (attempt_notes.describe), for the next one.
        self.carry = False
        self.notes: list[dict[str, Any]] = []
        self.untested = False  # unity.untested_notes
        self.max_extra = max(1, int(max_extra))
        self.restart_sec = max(0.0, float(restart_sec))
        # vf-hehe (unity.fresh_attempt_warm): seconds expected for warm start; None = cold Editor.
        self.warm_sec: float | None = None
        self.warm_starts: list[dict[str, Any]] = []
        # One record per attempt that was judged, in order.
        self.records: list[dict[str, Any]] = []
        self.started = 0  # second attempts started
        self.spent_sec = 0.0

    @classmethod
    def for_config(cls, config: Any) -> "Rounds":
        unity = getattr(config, "unity", None)
        rounds = cls(
            bool(getattr(unity, "enabled", False))
            and bool(getattr(unity, "fresh_attempt", False)),
            max_extra=int(getattr(unity, "fresh_attempt_max", MAX_EXTRA) or MAX_EXTRA),
            restart_sec=float(getattr(unity, "fresh_attempt_restart_sec", 0) or 0),
            exclude_waits=bool(getattr(unity, "fresh_attempt_exclude_waits", False)),
        )
        rounds.carry = bool(getattr(unity, "attempt_notes", False))
        rounds.untested = bool(getattr(unity, "untested_notes", False))
        if getattr(unity, "fresh_attempt_warm", False):
            rounds.warm_sec = float(getattr(unity, "fresh_attempt_warm_sec", 45.0))
        return rounds

    def seed_shift(self) -> int:
        return SEED_STEP * self.started

    @property
    def start_sec(self) -> float:
        return self.restart_sec if self.warm_sec is None else min(self.warm_sec, self.restart_sec or self.warm_sec)

    def started_in(self, sec: float, warm: bool, why: str = "") -> None:
        self.spent_sec += sec - self.start_sec + (0.0 if warm else self.restart_sec)
        self.warm_starts.append({"warm": warm, "sec": round(sec, 1), **({"why": why} if why else {})})

    def time_left(self, limit: int) -> int:
        """The agent time of the attempt about to start."""
        if not self.started:
            return limit
        return max(1, int(limit - self.spent_sec))

    def wants_another(
        self,
        extension: Any,
        trajectory: dict[str, Any],
        limit: int,
        clock: Callable[[], float] = time.monotonic,
        waited_sec: float = 0.0,
    ) -> bool:
        """Judge the attempt that just ended; True when a second one must start.

        `waited_sec`: how long the attempt's model requests waited for their turn or for the GPU to
        cool down. With `exclude_waits` that time is not charged to the budget.
        """
        if not self.enabled or extension is None or self.started >= self.max_extra:
            return False
        elapsed = float(trajectory.get("elapsed_sec") or 0.0)
        waited = max(0.0, min(elapsed, float(waited_sec or 0.0))) if self.exclude_waits else 0.0
        charged = elapsed - waited
        record: dict[str, Any] = {
            "attempt": self.started + 1,
            "exit_reason": trajectory.get("exit_reason"),
            "n_steps": trajectory.get("n_steps"),
            "elapsed_sec": round(elapsed, 1),
            "waited_sec_not_charged": round(waited, 1),
            "failing": None,
            "check_sec": 0.0,
        }
        self.records.append(record)
        left = limit - self.spent_sec - charged
        if left < MIN_LEFT_SEC:
            record["decision"] = KEPT_NO_TIME
            return False
        began = clock()
        try:
            failing = extension.visible_failures(stop_at=began + CHECK_MAX_SEC)
        except Exception:  # noqa: BLE001 - the attempt is then kept, as without the flag
            logger.exception("fresh_attempt: the check of the first attempt failed")
            failing = None
        check = clock() - began
        record["failing"] = failing
        record["check_sec"] = round(check, 1)
        left -= check
        if failing is None:
            record["decision"] = KEPT_UNKNOWN
        elif failing == 0:
            record["decision"] = KEPT_GREEN
        elif left - self.start_sec < MIN_LEFT_SEC:
            record["decision"] = KEPT_NO_TIME
        else:
            record["decision"] = SECOND
            self.spent_sec += charged + check + self.start_sec
            self.started += 1
            if self.carry:
                from frognano.harness.leaf_unity import attempt_notes

                errors = extension.end_compile_errors() if self.untested else []
                if errors:
                    record["compile_errors"] = errors[:3]
                self.notes.append(attempt_notes.describe(trajectory, failing, self.started, compile_errors=errors))
            return True
        return False

    def annotate(self, trajectory: dict[str, Any]) -> None:
        """What was decided, on the trajectory that is kept."""
        if not self.enabled:
            return
        trajectory["fresh_attempt"] = {
            "second_attempts": self.started,
            **({"warm_starts": [dict(row) for row in self.warm_starts]} if self.warm_sec is not None else {}),
            "records": [dict(record) for record in self.records],
            "steps_all_attempts": sum(
                int(record.get("n_steps") or 0)
                for record in self.records
                if record.get("decision") == SECOND
            )
            + int(trajectory.get("n_steps") or 0),
        }
