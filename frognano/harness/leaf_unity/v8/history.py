"""What of the chat is sent to the model. The chat itself, which the trajectory saves, is not changed.

Refused Edits. A small model that sees its failed call sends it again: in the v8 runs up to 2026-12-26,
35 of 74 Edits refused for a text the file does not have repeated the one before. "Feedback That
Backfires" (arXiv 2608.23651, models up to 1.7B): a short description in place of the call cut the runs
that end in a loop from 29% to 8%. Here the call becomes a Read of the lines the refusal printed, and the
result says that it stands for a refused Edit. The model's thinking stays.

The same history always gives the same text, so the server's prompt cache is kept.

The state block goes to the end of the last tool result, for one request only: see `state`.
"""

from __future__ import annotations

import json
import re
from typing import Any

from frognano.harness.leaf_unity.v8.patches import Patch, by_file, in_words
from frognano.harness.leaf_unity.v8.toolset import EDIT, READ, understand

NOT_FOUND = "old_string was not found"
_LINES = re.compile(r" (?:at lines|are) (\d+)(?:-(\d+))?:$", re.M)
MAX_FILES = 6
MAX_NAMES = 6


def _arguments(call: dict[str, Any]) -> dict[str, Any]:
    raw = (call.get("function") or {}).get("arguments")
    try:
        found = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return {}
    return found if isinstance(found, dict) else {}


def _refused(call: dict[str, Any], result: str) -> tuple[dict[str, Any], str] | None:
    """(the call to show, its result) for an Edit whose old_string the file does not have."""
    first, _, rest = result.lstrip().partition("\n")
    if NOT_FOUND not in first:
        return None
    function = call.get("function") or {}
    meant = understand(str(function.get("name") or ""), _arguments(call))
    if meant is None or meant[0] != EDIT or not meant[1].get("file_path"):
        return None
    path, old = str(meant[1]["file_path"]), str(meant[1].get("old_string") or "")
    count = len(old.strip("\n").split("\n"))
    said = f"[harness] In place of your Edit of {path}, which was refused: its old_string ({count} line{'s' if count > 1 else ''}) is not in the file."
    shown = _LINES.search(rest)
    arguments: dict[str, Any] = {"file_path": path}
    if shown:
        start, end = int(shown[1]), int(shown[2] or shown[1])
        arguments |= {"offset": start, "limit": end - start + 1}
    else:
        said += " The file is not shown here."
    text = json.dumps(arguments) if isinstance(function.get("arguments"), str) else arguments
    return {**call, "function": {**function, "name": READ, "arguments": text}}, f"{said}\n{rest}".rstrip()


def without_refused_edits(messages: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    """The chat with each refused Edit described instead of quoted, and how many there were."""
    results = {m.get("tool_call_id"): str(m.get("content") or "") for m in messages if m.get("role") == "tool"}
    said: dict[Any, str] = {}
    out: list[dict[str, Any]] = []
    for message in messages:
        if message.get("role") == "assistant" and message.get("tool_calls"):
            calls = []
            for call in message["tool_calls"]:
                other = _refused(call, results.get(call.get("id"), ""))
                if other is not None:
                    call, said[call.get("id")] = other
                calls.append(call)
            message = {**message, "tool_calls": calls}
        elif message.get("role") == "tool" and message.get("tool_call_id") in said:
            message = {**message, "content": said[message["tool_call_id"]]}
        out.append(message)
    return out, len(said)


def with_state(messages: list[dict[str, Any]], note: str) -> list[dict[str, Any]]:
    if not note or not messages or messages[-1].get("role") != "tool":
        return messages
    last = messages[-1]
    return [*messages[:-1], {**last, "content": f"{str(last.get('content') or '').rstrip()}\n\n{note}"}]


def state(change: Patch, tests: str, failing: list[str], outdated: list[str]) -> str:
    """The state of the files, made anew for each turn: what a long chat makes a small model forget.
    24 of the 74 refused Edits quoted text the model itself had replaced; mp-dev-03 was handed in with a
    wrong line of 15 turns before. "" while nothing is changed. `tests`: "" when the chat has just said it."""
    if not change:
        return ""
    rows = ["[state] The project now, compared with the project as given:"]
    if tests:
        names = ", ".join(failing[:MAX_NAMES]) + (f" and {len(failing) - MAX_NAMES} more" if len(failing) > MAX_NAMES else "")
        rows.append(f"- Tests: {tests}{f'; failing: {names}' if names else ''}.")
    files = by_file(change)
    rows += [f"- Changed: {in_words(patch)}" for patch in files[:MAX_FILES]]
    if len(files) > MAX_FILES:
        rows.append(f"- {len(files) - MAX_FILES} more changed files")
    if outdated:
        rows.append(f"- Changed after you last read {'it' if len(outdated) == 1 else 'them'}: {', '.join(outdated[:MAX_FILES])}")
    return "\n".join(rows)
