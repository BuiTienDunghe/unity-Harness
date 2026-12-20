"""Leaf message history as a list of turns, for loop control and its analysis.

One `TurnRecord` per assistant message: what the model thought and said, which
tools it called, what each call returned, whether the turn changed the project,
and what the last `run_tests` call of the turn reported. The same parser reads
a live history (the `messages` Leaf passes to its chat client) and a recorded
trajectory (its `messages`), so loop control and its offline replay see the
same turns.

`run_tests` results are reduced to a status that every feedback condition
reports alike (F0 says only PASS or FAIL; P5 and F1-F4 say "N/M passed"):
`pass`, `fail`, `compile_error`, `no_tests`, `error` or `unknown`. Pass counts
are kept when the output has them, but nothing that must behave the same in
F0..F4 may depend on them.

Two definitions of a change to the project:

- `is_mutating_call` is the Gate 2 one (docs/go-no-go-proposal.md), kept for
  the locked `loop` flag of analysis.py. It counts a Bash command by loose
  markers, so a read such as `python3 -c "print(open(p).read())"` or
  `grep -n "a > b"` counts as an edit: in P5, all 6 of Spark's Bash-only "edit"
  turns were reads.
- `changes_project` is the one loop control and its analysis use
  (`TurnRecord.mutated`, `history_metrics`, `phase_after`): Bash counts only
  when it writes a file (in-place edit, write call, redirection into Assets/).
"""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from frognano.harness.leaf.ollama_client import canonical_call

TEST_TOOL = "run_tests"
EDIT_TOOLS = frozenset({"Write", "Edit"})
# Bash commands that change files (same markers as the Gate 2 loop definition
# in frognano/harness/leaf_unity/analysis.py).
BASH_MUTATION_MARKERS = (
    "sed -i",
    " > ",
    ">>",
    "tee ",
    "mv ",
    "cp ",
    "python -c",
    "python3 -c",
)

# Bash that writes a file, for loop control: an in-place edit, a write call in
# an inline script, or output redirected into the project's Assets folder.
_BASH_WRITE_RE = re.compile(
    r"sed\s+-i|perl\s+-[a-z]*i|\.write(_text|_bytes)?\(|\btee\s|\bmv\s|\bcp\s"
    r"|>>?\s*['\"]?(/app/)?Assets/"
)
_COUNTS_RE = re.compile(r"\b(\w+) tests: (\d+)/(\d+) passed, (\d+) failed\.")
_NO_TESTS_RE = re.compile(
    r"^(This project has no \w+ tests\.|No \w+ tests were found\.)$", re.M
)


@dataclass(frozen=True)
class TestsOutcome:
    status: str
    passed: int | None = None
    total: int | None = None


@dataclass(frozen=True)
class ToolCall:
    call_id: str
    name: str
    raw_arguments: str
    arguments: dict[str, Any]
    observation: str | None
    # Position of the tool message holding the result in the history.
    result_index: int | None = None

    @property
    def failed(self) -> bool:
        return str(self.observation or "").startswith("ERROR")


@dataclass(frozen=True)
class TurnRecord:
    index: int
    message_index: int
    reasoning: str
    content: str
    calls: tuple[ToolCall, ...] = ()
    mutated: bool = False
    test: TestsOutcome | None = None
    paths: tuple[str, ...] = field(default_factory=tuple)

    @property
    def tool_names(self) -> tuple[str, ...]:
        return tuple(call.name for call in self.calls)


def classify_test_output(text: str | None) -> TestsOutcome:
    """Status of one `run_tests` observation, in any feedback condition."""
    body = str(text or "")
    stripped = body.strip()
    if stripped.startswith("ERROR"):
        return TestsOutcome("error")
    if "Compile errors" in body:
        return TestsOutcome("compile_error")
    match = _COUNTS_RE.search(body)
    if match:
        passed, total, failed = (int(match.group(i)) for i in (2, 3, 4))
        return TestsOutcome("fail" if failed else "pass", passed, total)
    if _NO_TESTS_RE.search(body):
        return TestsOutcome("no_tests")
    lines = {line.strip() for line in body.splitlines()}
    if "FAIL" in lines:
        return TestsOutcome("fail")
    if "PASS" in lines:
        return TestsOutcome("pass")
    return TestsOutcome("unknown")


def is_mutating_call(name: str, raw_arguments: str, observation: str | None) -> bool:
    """Whether a tool call changed the project (the Gate 2 definition).

    A Bash command counts by its text alone, as in Gate 2: its output does not
    say reliably whether the change was made.
    """
    if name == "Bash":
        return any(marker in raw_arguments for marker in BASH_MUTATION_MARKERS)
    if str(observation or "").startswith("ERROR"):
        return False
    if name in EDIT_TOOLS or name == "manage_components":
        return True
    if name == "manage_prefabs":
        return '"modify_contents"' in raw_arguments
    return False


def changes_project(call: ToolCall) -> bool:
    """Whether a call that ran changed the project (the loop-control definition).

    As Gate 2 for the edit tools; a Bash command only when it writes a file. A
    call with no result yet has not run.
    """
    if call.observation is None:
        return False
    if call.name == "Bash":
        return bool(_BASH_WRITE_RE.search(_bash_command(call)))
    return is_mutating_call(call.name, call.raw_arguments, call.observation)


def calls_since_last_change(turns: list[TurnRecord]) -> frozenset[tuple[str, str]]:
    """The calls (`canonical_call`) made since the project last changed.

    Calling one of them again gives the same result, since nothing it reads has
    changed. A call that changes the project starts the set again; calls that
    change it are never in it.
    """
    seen: set[tuple[str, str]] = set()
    for turn in turns:
        for call in turn.calls:
            if changes_project(call):
                seen = set()
            else:
                seen.add(canonical_call(call.name, call.raw_arguments))
    return frozenset(seen)


def parse_history(messages: list[dict[str, Any]]) -> list[TurnRecord]:
    """The assistant turns of a Leaf history, each with its tool results.

    A turn's results are the tool messages between it and the next assistant
    message, matched by `tool_call_id` and else by order: ids are not unique
    across turns when the server sends none (the streamed fallback is
    `call_<index>`).
    """
    turns: list[TurnRecord] = []
    for position, message in enumerate(messages):
        if message.get("role") != "assistant":
            continue
        replies: list[tuple[int, dict[str, Any]]] = []
        for offset, later in enumerate(messages[position + 1 :], start=position + 1):
            if later.get("role") == "assistant":
                break
            if later.get("role") == "tool":
                replies.append((offset, later))
        calls = tuple(
            _tool_call(raw, *_reply_for(raw, order, replies))
            for order, raw in enumerate(message.get("tool_calls") or [])
        )
        test = None
        for call in calls:
            if call.name == TEST_TOOL and call.observation is not None:
                test = classify_test_output(call.observation)
        turns.append(
            TurnRecord(
                index=len(turns),
                message_index=position,
                reasoning=str(
                    message.get("reasoning_content") or message.get("reasoning") or ""
                ),
                content=_text(message.get("content")),
                calls=calls,
                mutated=any(changes_project(call) for call in calls),
                test=test,
                paths=tuple(path for call in calls if (path := _read_path(call))),
            )
        )
    return turns


PHASES = (
    "start",
    "after_nav",
    "after_edit",
    "after_test_pass",
    "after_test_fail",
    "after_compile_error",
)


def phase_after(previous: TurnRecord | None) -> str:
    """What the model has just been shown, known before its next request.

    A turn that both changed the project and ran the tests is judged by the
    test result, which came after the change. Test statuses other than pass,
    fail and compile_error (no tests, an error, unknown output) count as
    navigation.
    """
    if previous is None:
        return "start"
    if previous.test is not None and previous.test.status in (
        "pass",
        "fail",
        "compile_error",
    ):
        return {
            "pass": "after_test_pass",
            "fail": "after_test_fail",
            "compile_error": "after_compile_error",
        }[previous.test.status]
    if previous.mutated:
        return "after_edit"
    return "after_nav"


def history_metrics(turns: list[TurnRecord]) -> dict[str, Any]:
    """Stall signals of one history, the same for live control and analysis."""
    wasted_tests = 0
    test_runs = 0
    changed_since_test = True
    seen: Counter[tuple[str, str]] = Counter()
    duplicates = 0
    streak = longest = 0
    for turn in turns:
        for call in turn.calls:
            key = (call.name, call.raw_arguments.strip())
            if call.name != TEST_TOOL and seen[key]:
                duplicates += 1
            seen[key] += 1
            if call.name == TEST_TOOL and call.observation is not None:
                test_runs += 1
                if not changed_since_test:
                    wasted_tests += 1
                changed_since_test = False
            if changes_project(call):
                changed_since_test = True
        streak = 0 if turn.mutated else streak + 1
        longest = max(longest, streak)
    return {
        "turns": len(turns),
        "reasoning_chars": sum(len(turn.reasoning) for turn in turns),
        "tool_calls": sum(len(turn.calls) for turn in turns),
        "edit_turns": sum(turn.mutated for turn in turns),
        "test_runs": test_runs,
        "wasted_test_runs": wasted_tests,
        "duplicate_calls": duplicates,
        "turns_since_edit": streak,
        "longest_no_edit_streak": longest,
    }


def _bash_command(call: ToolCall) -> str:
    command = call.arguments.get("command")
    return str(command) if command is not None else call.raw_arguments


def _reply_for(
    raw: dict[str, Any], order: int, replies: list[tuple[int, dict[str, Any]]]
) -> tuple[str | None, int | None]:
    """The result of one call and the position of its tool message."""
    call_id = str(raw.get("id") or "")
    if call_id:
        matching = [
            (position, reply)
            for position, reply in replies
            if str(reply.get("tool_call_id") or "") == call_id
        ]
        if len(matching) == 1:
            return _text(matching[0][1].get("content")), matching[0][0]
    if order < len(replies):
        position, reply = replies[order]
        return _text(reply.get("content")), position
    return None, None


def _tool_call(
    raw: dict[str, Any], observation: str | None, result_index: int | None
) -> ToolCall:
    function = raw.get("function") or {}
    raw_arguments = function.get("arguments")
    if not isinstance(raw_arguments, str):
        raw_arguments = json.dumps(raw_arguments or {}, ensure_ascii=False)
    return ToolCall(
        call_id=str(raw.get("id") or ""),
        name=str(function.get("name") or ""),
        raw_arguments=raw_arguments,
        arguments=_json_object(raw_arguments),
        observation=observation,
        result_index=result_index,
    )


def _read_path(call: ToolCall) -> str | None:
    """The file or asset a call read, for counting re-reads."""
    if call.name == "Read":
        value = call.arguments.get("file_path")
    elif call.name == "manage_prefabs" and call.arguments.get("action") != (
        "modify_contents"
    ):
        value = call.arguments.get("prefab_path")
    else:
        return None
    path = str(value or "").strip()
    return path or None


def _json_object(raw: str) -> dict[str, Any]:
    try:
        value = json.loads(raw) if raw else {}
    except (json.JSONDecodeError, TypeError):
        return {}
    return value if isinstance(value, dict) else {}


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "".join(
            str(part.get("text") or "") if isinstance(part, dict) else str(part)
            for part in value
        )
    return str(value)
