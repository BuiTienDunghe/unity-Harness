"""Fixation note (harness v3, 2026-12-13).

Most asset episodes that ran out of turns in the loop pilot kept changing one
file while the tests kept failing (7 of 8; RedCharacter.cs took 16-22 of the
changes in each a3-max-override episode). The rule below was audited offline
on 2026-12-11 (phase0/runs/rescue-calibration-2026-12-11/fixation_audit.py):
it fired in 8/18 failed and 0/18 solved loop-pilot baseline episodes, and in
6/21 failed and 1/15 solved P5 Qwen episodes (data not used to design it).

Rule, kept as audited: the last K=3 test runs all failed (or did not compile),
and of the project changes made from the turn before the first of them on, at
least K-1 were made and at least 70% went to one target. The environment sees
calls, not turns; with one call per turn (the usual case) "the call before"
is "the turn before", as in the audit. The note is appended
to the third failing test result, once per target. It states what the model's
own tools showed, and a general Unity reminder; nothing here reads a task's
expected answer.
"""

from __future__ import annotations

import json
from collections import Counter
from typing import Any

from frognano.harness.leaf_unity.turn_state import (
    TEST_TOOL,
    ToolCall,
    changes_project,
    classify_test_output,
)

K = 3
SHARE = 0.7


def _target(name: str, arguments: dict[str, Any]) -> str:
    """The audit's target: the file a call changes, else the tool's name."""
    return str(
        arguments.get("file_path")
        or arguments.get("path")
        or arguments.get("prefab_path")
        or name
    )


def fixation_note(target: str, count: int, total: int) -> str:
    what = target if "/" in target or "." in target else f"calls to {target}"
    return (
        f"[harness] The last {K} test runs failed, and {count} of your {total} changes "
        f"since the first of them went to {what}. The failing value may not come "
        "from there: before changing it again, check where the values involved are "
        "set (the prefab or scene that holds the object, a scene override on a "
        "prefab instance, an asset) and what other code reads or computes them."
    )


class FixationWatch:
    """Tracks one episode's test results and changes, in call order."""

    def __init__(self) -> None:
        self.calls = 0
        self.tests: list[tuple[int, str]] = []
        self.changes: list[tuple[int, str]] = []
        self.fired_for: set[str] = set()
        self.fired = 0

    def record(self, name: str, arguments: Any, observation: str) -> str | None:
        """Record one executed call; the note to append to its result, or None."""
        self.calls += 1
        args = arguments if isinstance(arguments, dict) else {}
        if name == TEST_TOOL:
            status = classify_test_output(observation).status
            if status not in ("pass", "fail", "compile_error"):
                return None
            self.tests.append((self.calls, status))
            return self._check()
        call = ToolCall(
            call_id="",
            name=name,
            raw_arguments=json.dumps(args, ensure_ascii=False),
            arguments=args,
            observation=observation,
        )
        if changes_project(call):
            self.changes.append((self.calls, _target(name, args)))
        return None

    def _check(self) -> str | None:
        last = self.tests[-K:]
        if len(last) < K or any(status == "pass" for _, status in last):
            return None
        start = last[0][0] - 1
        targets = [target for index, target in self.changes if index >= start]
        if len(targets) < K - 1:
            return None
        target, count = Counter(targets).most_common(1)[0]
        if count < SHARE * len(targets) or target in self.fired_for:
            return None
        self.fired_for.add(target)
        self.fired += 1
        return fixation_note(target, count, len(targets))


# --- untested changes (v3, M3b, 2026-12-13) ------------------------------------------
#
# In the loop pilot baseline, the floor probe and the F4 dev run, 11 of 24 failed
# episodes made at least 3 project changes in a row without running the tests,
# against 5 of 30 solved ones; 6 failed episodes ended with changes never
# tested, against 1 solved. A reminder after the third untested change, once per
# streak, says only what the model's own calls show.

REMIND_AFTER = 3


def test_reminder_note(count: int) -> str:
    return (
        f"[harness] You have made {count} changes since the last test run. "
        "run_tests shows whether they fixed the failure, or broke something else."
    )


class UntestedChangeReminder:
    """Counts project changes since the last run_tests, in call order."""

    def __init__(self) -> None:
        self.since = 0
        self.reminded = 0

    def record(self, name: str, arguments: Any, observation: str) -> str | None:
        args = arguments if isinstance(arguments, dict) else {}
        if name == TEST_TOOL:
            self.since = 0
            return None
        call = ToolCall(
            call_id="",
            name=name,
            raw_arguments=json.dumps(args, ensure_ascii=False),
            arguments=args,
            observation=observation,
        )
        if not changes_project(call):
            return None
        self.since += 1
        if self.since == REMIND_AFTER:
            self.reminded += 1
            return test_reminder_note(self.since)
        return None
