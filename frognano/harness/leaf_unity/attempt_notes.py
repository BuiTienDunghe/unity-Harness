"""unity.attempt_notes (v7): what a given-up attempt changed is told to the next attempt.

With unity.fresh_attempt an attempt that ends with failing visible tests is thrown away and a new
one starts from the original project with an empty conversation. Development runs showed the new
attempt often edits the same wrong files again (5 of 11 retry cases, 2026-12-23). The harness knows
two facts the new attempt does not: which places the earlier attempt changed, and that the visible
tests still failed afterwards. This module turns them into a short note under the first prompt.

Nothing here knows a game: the places come from the attempt's own tool calls. Off by default.
"""

from __future__ import annotations

import difflib
import json
import re
from typing import Any

from frognano.harness.leaf_unity.consistency import strip_annotations
from frognano.harness.leaf_unity.turn_state import TEST_TOOL, classify_test_output

MAX_PLACES = 8
MAX_CHANGES = 3  # changed lines quoted for one place
MAX_QUOTE = 110
MAX_FULL = 420  # for a change that was never tested: the next attempt has to be able to write it again
_EDITED = re.compile(r"^Edited\b")
_LINES = re.compile(r"Lines (\d+)-(\d+) after the edit")
_ASSET_SUFFIXES = (".prefab", ".unity", ".asset", ".mat", ".controller", ".anim")
# Editor tools change the scene or a prefab only with these actions (read-only ones are not places).
_READ_ACTIONS = frozenset({"", "get", "get_components", "get_component", "list", "get_info", "get_hierarchy",
                           "open_stage", "close_stage", "find"})
_EDITOR_TOOLS = ("manage_components", "manage_prefabs")
_TARGET_KEYS = ("target", "prefab_path", "path", "name", "game_object", "gameobject")


def _arguments(call: dict[str, Any]) -> dict[str, Any]:
    raw = (call.get("function") or {}).get("arguments")
    if isinstance(raw, dict):
        return raw
    try:
        value = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def places(trajectory: dict[str, Any]) -> list[dict[str, Any]]:
    """The places the attempt changed, in first-change order: files it edited or wrote (with the
    line ranges the Edit tool reported) and objects it changed through the Editor tools."""
    results = {
        m.get("tool_call_id"): str(m.get("content") or "")
        for m in trajectory.get("messages") or []
        if m.get("role") == "tool"
    }
    found: dict[str, dict[str, Any]] = {}
    for message in trajectory.get("messages") or []:
        if message.get("role") != "assistant":
            continue
        for call in message.get("tool_calls") or []:
            name = str((call.get("function") or {}).get("name") or "")
            args = _arguments(call)
            result = results.get(call.get("id"), "")
            if name in ("Edit", "Write"):
                path = str(args.get("file_path") or args.get("path") or "").replace("\\", "/")
                path = path[5:] if path.startswith("/app/") else path
                if not path or result.startswith("ERROR") or (name == "Edit" and not _EDITED.match(result)):
                    continue
                entry = found.setdefault(path, {"place": path, "kind": _kind(path), "lines": [], "changes": []})
                span = _LINES.search(result)
                if span and name == "Edit":
                    entry["lines"].append((int(span.group(1)), int(span.group(2))))
                if name == "Edit":
                    entry["changes"].extend(c for c in _changes(args) if c not in entry["changes"])
                    entry.setdefault("full", []).extend(_changes(args, MAX_FULL, code_only=True))
                    entry.setdefault("replaced", []).extend(_replaced(args))
            elif name in _EDITOR_TOOLS:
                if str(args.get("action") or "").lower() in _READ_ACTIONS or result.startswith("ERROR"):
                    continue
                target = next((str(args[k]) for k in _TARGET_KEYS if args.get(k)), "")
                label = f"{target} (through {name})" if target else f"an object (through {name})"
                found.setdefault(label, {"place": label, "kind": "asset", "lines": []})
    return list(found.values())


def _replaced(args: dict[str, Any]) -> list[str]:
    """The lines of old_string that new_string no longer has, layout and harness notes left out."""

    def lines(key: str) -> list[str]:
        text = args.get(key)
        rows = strip_annotations(text).splitlines() if isinstance(text, str) else []
        return [" ".join(row.split()) for row in rows if row.strip()]

    new = set(lines("new_string"))
    return [row for row in lines("old_string") if row not in new]


def _changes(args: dict[str, Any], limit: int = MAX_QUOTE, *, code_only: bool = False) -> list[tuple[str, str]]:
    """The lines an Edit call replaced, as (old, new) with layout and harness notes left out."""

    def lines(key: str) -> list[str]:
        text = args.get(key)
        rows = strip_annotations(text).splitlines() if isinstance(text, str) else []
        return [row for row in (" ".join(line.split()) for line in rows) if row and not (code_only and row.startswith("//"))]

    old, new = lines("old_string"), lines("new_string")
    found = []
    for tag, a, b, c, d in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if tag != "equal":
            found.append((" ".join(old[a:b])[:limit], " ".join(new[c:d])[:limit]))
    return found


def changed_lines(records: list[dict[str, Any]] | None) -> list[str] | None:
    """The lines given-up attempts replaced; None in a first attempt."""
    if not records:
        return None
    return [
        old
        for r in records
        for place in [*(r.get("places") or []), *(r.get("untested") or [])]
        for old in place.get("replaced") or []
    ]


def _quoted(change: tuple[str, str]) -> str:
    old, new = change
    if not old:
        return f"added `{new}`"
    return f"`{old}` was made `{new}`" if new else f"removed `{old}`"


def _kind(path: str) -> str:
    low = path.lower()
    if low.endswith(".cs"):
        return "code"
    return "asset" if low.endswith(_ASSET_SUFFIXES) else "other"


_CODE_SEEN = re.compile(r"\.cs\b")
_ASSET_SEEN = re.compile(r"\.(?:unity|prefab|asset)\b")
_OBJECT_TOOLS = frozenset({"find_gameobjects", "manage_components", "manage_prefabs"})


def looked_at(trajectory: dict[str, Any]) -> set[str]:
    """Which kinds of place the attempt opened at all: "code" (a call that names a .cs file),
    "asset" (a call that names a scene, prefab or asset file, or one of the object tools)."""
    kinds: set[str] = set()
    for message in trajectory.get("messages") or []:
        if message.get("role") != "assistant":
            continue
        for call in message.get("tool_calls") or []:
            function = call.get("function") or {}
            raw = function.get("arguments")
            text = raw if isinstance(raw, str) else json.dumps(raw or {})
            if _CODE_SEEN.search(text):
                kinds.add("code")
            if _ASSET_SEEN.search(text) or function.get("name") in _OBJECT_TOOLS:
                kinds.add("asset")
    return kinds


def _split_at_last_run(trajectory: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """The calls up to the attempt's last test run that compiled, and those after it, each as a history of its own. A turn can
    hold several calls, so the cut is between calls, not between messages."""
    messages = trajectory.get("messages") or []
    results = {m.get("tool_call_id"): m for m in messages if m.get("role") == "tool"}
    calls = [call for m in messages if m.get("role") == "assistant" for call in m.get("tool_calls") or []]
    last = -1
    for i, call in enumerate(calls):
        if (call.get("function") or {}).get("name") == TEST_TOOL:
            result = results.get(call.get("id")) or {}
            if classify_test_output(result.get("content")).status in ("pass", "fail"):
                last = i

    def history(part: list[dict[str, Any]]) -> dict[str, Any]:
        found = [results[call.get("id")] for call in part if call.get("id") in results]
        return {"messages": [{"role": "assistant", "tool_calls": part}, *found]}

    return history(calls[: last + 1]), history(calls[last + 1 :])


def describe(
    trajectory: dict[str, Any], failing: int | None, attempt: int, *, compile_errors: list[str] | None = None
) -> dict[str, Any]:
    """The record of one given-up attempt (kept by the runner until the task ends). `compile_errors`
    (unity.untested_notes): the project as the attempt left it did not compile, so what it changed
    after its last real test run was never tested, and `failing` is no count of tests."""
    runs = (trajectory.get("leaf_extension") or {}).get("localized_runs") or []
    before = runs[0].get("failed") if runs and isinstance(runs[0], dict) else None
    if compile_errors:
        tested, rest = _split_at_last_run(trajectory)
        return {
            "attempt": attempt,
            "failing": None,
            "failing_before": before if isinstance(before, int) else None,
            "places": places(tested),
            "untested": places(rest),
            "compile_error": " ".join(str(compile_errors[0]).split())[:240],
            "looked_at": sorted(looked_at(trajectory)),
        }
    return {
        "attempt": attempt,
        "failing": failing,
        # Failing visible tests in the run before the attempt's first turn (None: not on record).
        "failing_before": before if isinstance(before, int) else None,
        "places": places(trajectory),
        "looked_at": sorted(looked_at(trajectory)),
    }


def render(records: list[dict[str, Any]]) -> str:
    """The note under the first prompt of the next attempt; "" when there is nothing to tell."""
    records = [r for r in records if r]
    if not records:
        return ""
    many = len(records) > 1
    head = (
        f"{len(records)} earlier attempts at this task were given up"
        if many
        else "An earlier attempt at this task was given up"
    )
    lines = [
        f"{head}: after {'their' if many else 'its'} changes the visible tests still failed. The project "
        "has been put back exactly as it was given. What was changed, and did not fix the bug:"
    ]
    if any(r.get("untested") for r in records):
        lines = [
            f"{head} with the visible tests still failing. The project has been put back exactly as it was given. "
            "What was changed:"
        ]
    seen: set[str] = set()
    any_place = False
    helped = False
    pending = False
    for record in records:
        seen.update(record.get("looked_at") or ())
        shown = record["places"][:MAX_PLACES]
        failing, before = record.get("failing"), record.get("failing_before")
        tail = f" ({failing} visible test(s) still failing afterwards)" if failing else ""
        if failing and before and failing < before:
            # The changes were part of a fix: say so, or the next attempt is steered away from them.
            tail = f" (visible tests failing: {before} before, {failing} after, so these changes helped but were not enough)"
            helped = True
        untested = (record.get("untested") or [])[:MAX_PLACES]
        if untested:
            pending = True
            lines.append(
                f"- attempt {record['attempt']}, NOT TESTED: its last change did not compile ({record['compile_error']}), so "
                "nobody knows yet whether it is right:"
            )
            for place in untested:
                quotes = "; ".join(_quoted(tuple(c)) for c in (place.get("full") or place.get("changes") or [])[:MAX_CHANGES])
                lines.append(f"  - {place['place']}" + (f": {quotes}" if quotes else ""))
            if not shown:
                continue
        if record.get("compile_error") and not untested:
            tail = f" (at its end the project did not compile: {record['compile_error']})"
        if not shown:
            lines.append(f"- attempt {record['attempt']}: changed nothing{tail}")
            continue
        any_place = True
        lines.append(f"- attempt {record['attempt']}{tail}:")
        for place in shown:
            spans = sorted(set(map(tuple, place.get("lines") or [])))[:4]
            where = ", ".join(f"lines {a}-{b}" for a, b in spans)
            quotes = "; ".join(_quoted(tuple(change)) for change in (place.get("changes") or [])[:MAX_CHANGES])
            lines.append(f"  - {place['place']}" + (f": {quotes}" if quotes else f" ({where})" if where else ""))
        more = len(record["places"]) - len(shown)
        if more > 0:
            lines.append(f"  - ... and {more} more place(s)")
    if any_place:
        if helped:
            lines.append(
                "Changes after which fewer tests failed are probably part of the fix: make them again if you agree, "
                "then find what is still missing, at a line or in an object that was not changed."
            )
        else:
            lines.append(
                f"{'The tested changes' if pending else 'Those changes'} did not fix the bug, so do not make the same changes again. Most likely the cause is at a "
                "line or in an object that was not changed there: in another part of the same files, or in another file. "
                "If the test result still points at one of these lines, that line needs a different change."
            )
    elif not pending:
        lines.append("Nothing was changed in those attempts: this time find the cause and change the project.")
    if pending:
        lines.append(
            "Look at the untested change first: if you agree with its idea, make it again in the simplest form that "
            "compiles, and run the tests."
        )
    # A fact, not a guess: a kind of place that no earlier attempt opened even once.
    if seen == {"code"}:
        lines.append(
            "No earlier attempt opened a scene or a prefab, or inspected an object: the cause can also be there "
            "(an inactive object, a disabled component, a wrong value, a missing reference)."
        )
    elif seen == {"asset"}:
        lines.append("No earlier attempt opened a code file: the cause can also be in the game code.")
    return "\n".join(lines)
