"""What of the history is sent to the model (G2): old tool results elided in
blocks, and a fixed policy for earlier reasoning.

`ContextView.build(messages)` is a pure function of the history Leaf keeps:
the agent's messages are never changed (they are what the trajectory saves),
and the same call serves live episodes and the offline replay.

Old tool results. The results of turns before a boundary are replaced by a
one-line stub that names the tool and says how to get the output again; the
calls themselves (tool name and arguments) stay. The boundary is
`floor(n / K) * K - W` for n finished turns: the last W turns are never touched,
and the boundary moves only once every K turns. Between two moves the view is
the previous view plus the new messages, so the server's prompt cache (which
can only reuse an unchanged prefix) is kept; eliding at every turn would make
the server re-read most of the prompt each time (simulated on P5: about 6
times the prompt work of sending the whole history).

Kept in full: results of calls that changed the project (short, and the agent
should see that its edits went in), and the latest `run_tests` result before
the boundary (the latest of all is after it anyway). Older `run_tests` results
become a stub carrying only the status every condition reports (pass, fail,
compile error), so eliding is the same in F0..F4.

Earlier reasoning (`past_reasoning`): `as_served` sends it as Leaf has it, and
each model's template then shows it or not (P5: Qwen3.5 was shown it, Spark
was not); `strip` sends none, for every model; `keep_last` keeps it on the last
`keep_reasoning_turns` assistant messages only. `keep_last` changes the end of
the prompt at every turn, so it costs some prompt cache; the others do not.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from frognano.harness.leaf_unity.turn_state import (
    TEST_TOOL,
    ToolCall,
    changes_project,
    classify_test_output,
    parse_history,
)

PAST_REASONING = ("as_served", "strip", "keep_last")
_REASONING_KEYS = ("reasoning_content", "reasoning")


@dataclass(frozen=True)
class ViewStats:
    turns: int
    boundary: int
    elided: int
    history_chars: int
    sent_chars: int


@dataclass(frozen=True)
class ContextView:
    mask_observations: bool = True
    obs_window: int = 5
    compact_every: int = 10
    past_reasoning: str = "as_served"
    keep_reasoning_turns: int = 1

    def __post_init__(self) -> None:
        if self.past_reasoning not in PAST_REASONING:
            raise ValueError(
                f"past_reasoning must be one of {PAST_REASONING}, "
                f"got {self.past_reasoning!r}"
            )
        if self.obs_window < 1 or self.compact_every < 1:
            raise ValueError("obs_window and compact_every must be positive")
        if self.keep_reasoning_turns < 0:
            raise ValueError("keep_reasoning_turns cannot be negative")

    def boundary(self, finished_turns: int) -> int:
        """Turns before this index have their results elided."""
        if not self.mask_observations:
            return 0
        block = (finished_turns // self.compact_every) * self.compact_every
        return max(0, block - self.obs_window)

    def build(self, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return self.build_with_stats(messages)[0]

    def build_with_stats(
        self, messages: list[dict[str, Any]]
    ) -> tuple[list[dict[str, Any]], ViewStats]:
        turns = parse_history(messages)
        boundary = self.boundary(len(turns))
        stubs: dict[int, str] = {}
        if boundary:
            old_calls = [call for turn in turns[:boundary] for call in turn.calls]
            tests = [c for c in old_calls if c.name == TEST_TOOL and c.observation]
            pinned = tests[-1].result_index if tests else None
            for call in old_calls:
                if (
                    call.result_index is None
                    or call.result_index == pinned
                    or changes_project(call)
                ):
                    continue
                stubs[call.result_index] = elided_result(call)
        reasoning_kept: set[int] = set()
        if self.past_reasoning == "keep_last" and self.keep_reasoning_turns:
            reasoning_kept = {
                turn.message_index for turn in turns[-self.keep_reasoning_turns :]
            }
        view: list[dict[str, Any]] = []
        for position, message in enumerate(messages):
            if position in stubs:
                message = {**message, "content": stubs[position]}
            elif (
                message.get("role") == "assistant"
                and self.past_reasoning != "as_served"
                and position not in reasoning_kept
                and any(key in message for key in _REASONING_KEYS)
            ):
                message = {
                    key: value
                    for key, value in message.items()
                    if key not in _REASONING_KEYS
                }
            view.append(message)
        stats = ViewStats(
            turns=len(turns),
            boundary=boundary,
            elided=len(stubs),
            history_chars=_chars(messages),
            sent_chars=_chars(view),
        )
        return view, stats


def elided_result(call: ToolCall) -> str:
    """The stub that replaces an old tool result."""
    if call.name == TEST_TOOL:
        status = classify_test_output(call.observation).status
        return (
            f"[run_tests result from an earlier turn, elided: {status}. "
            "Run the tests again for the current result.]"
        )
    lines = len(str(call.observation or "").splitlines())
    target = ""
    path = call.arguments.get("file_path") or call.arguments.get("prefab_path")
    if path:
        target = f" of {path}"
    return (
        f"[{call.name} result{target} elided to keep the context short "
        f"({lines} lines). Call {call.name} again if you need it.]"
    )


def _chars(messages: list[dict[str, Any]]) -> int:
    total = 0
    for message in messages:
        total += len(str(message.get("content") or ""))
        for key in _REASONING_KEYS:
            if key == "reasoning" and "reasoning_content" in message:
                continue
            total += len(str(message.get(key) or ""))
        for call in message.get("tool_calls") or []:
            total += len(str((call.get("function") or {}).get("arguments") or ""))
    return total
