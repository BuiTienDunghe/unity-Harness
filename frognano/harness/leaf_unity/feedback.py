"""Structured feedback conditions F0-F4 for Leaf-Unity (`run_tests`).

Each condition adds strictly one layer of runtime/structural evidence over the
previous one (PLAN.md, Experimental Design):

- F0: `PASS` or `FAIL` only (and `test_names` filtering is disabled so the agent
      cannot binary-search individual test names). Compiler errors are still
      shown so syntax mistakes do not turn into blind failures.
- F1: Raw console log, plain expected/actual failure text, and raw stack traces
      (with `KEYPOINT_FAILED` JSON structure, `state`, and `rules` stripped so
      F1 does not leak F2/F3/F4 structure).
- F2: Structured 3-field runtime counterexample (`Violated`, `Expected`,
      `Actual`, `Tick`), retaining only the innermost project stack frame when
      an unhandled exception is thrown in project C# code.
- F3: F2 + Top-k code-only fault localization over the C# subgraph G_code.
- F4: F2 + Top-k cross-modal Runtime-to-Asset Mapping over the full code + asset
      graph G_full (same seed + Personalized PageRank algorithm as F3).
"""

from __future__ import annotations

import json
from typing import Any

from frognano.harness.leaf_unity.code_asset_graph import (
    CodeAssetGraph,
    CounterexampleInput,
    RankedLocation,
)

FEEDBACK_CONDITIONS = ("F0", "F1", "F2", "F3", "F4")
KEYPOINT_MARKER = "KEYPOINT_FAILED "
_MAX_FAILURES = 8
_MAX_RAW_STACK_LINES = 6


def parse_counterexample(
    *,
    test_name: str,
    message: str,
    stack_trace: str,
    project_frame: str,
) -> CounterexampleInput:
    """Parse a single NUnit test failure into a normalized CounterexampleInput."""
    raw_msg = (message or "").strip()
    raw_stack = (stack_trace or "").strip()
    marker_idx = raw_msg.find(KEYPOINT_MARKER)
    if marker_idx >= 0:
        payload_text = raw_msg[marker_idx + len(KEYPOINT_MARKER) :].strip()
        parsed = _extract_json_object(payload_text)
        if isinstance(parsed, dict):
            tick_raw = parsed.get("tick")
            tick_val = int(tick_raw) if isinstance(tick_raw, int) else None
            if tick_val is None and isinstance(tick_raw, str) and tick_raw.isdigit():
                tick_val = int(tick_raw)
            state_raw = parsed.get("state")
            rules_raw = parsed.get("rules")
            return CounterexampleInput(
                test_name=test_name,
                keypoint=str(parsed.get("keypoint") or ""),
                violated=str(parsed.get("violated") or ""),
                expected=str(parsed.get("expected") or ""),
                actual=str(parsed.get("actual") or ""),
                tick=tick_val,
                state=dict(state_raw) if isinstance(state_raw, dict) else {},
                rules=(
                    tuple(str(r) for r in rules_raw if r)
                    if isinstance(rules_raw, list)
                    else ()
                ),
                project_frame=project_frame,
                raw_message=raw_msg,
                raw_stack=raw_stack,
                is_exception=False,
            )

    compact_msg = " ".join(raw_msg.split())[:600]
    return CounterexampleInput(
        test_name=test_name,
        violated=compact_msg or "unhandled test failure",
        project_frame=project_frame,
        raw_message=compact_msg,
        raw_stack=raw_stack,
        is_exception=True,
    )


def render_test_feedback(
    *,
    condition: str,
    mode: str,
    total: int,
    passed: int,
    failed: int,
    counterexamples: list[CounterexampleInput],
    console_entries: list[str] | None = None,
    graph: CodeAssetGraph | None = None,
    top_k: int = 5,
) -> tuple[str, list[dict[str, Any]]]:
    """Render `(observation_text, localized_locations_logged)` for F0..F4."""
    norm_cond = condition.strip().upper()
    if norm_cond not in FEEDBACK_CONDITIONS:
        raise ValueError(
            f"feedback condition must be one of {FEEDBACK_CONDITIONS}, got {condition!r}"
        )

    if not total:
        if mode == "PlayMode":
            return "This project has no PlayMode tests.", []
        return f"No {mode} tests were found.", []

    if failed <= 0 and not counterexamples:
        if norm_cond == "F0":
            return "PASS", []
        return f"{mode} tests: {passed}/{total} passed, 0 failed.", []

    if norm_cond == "F0":
        return "FAIL", []

    if norm_cond == "F1":
        return (
            _render_f1(
                mode=mode,
                total=total,
                passed=passed,
                failed=failed,
                counterexamples=counterexamples,
                console_entries=console_entries or [],
            ),
            [],
        )

    f2_lines = _render_f2_lines(
        mode=mode,
        total=total,
        passed=passed,
        failed=failed,
        counterexamples=counterexamples,
    )
    if norm_cond == "F2" or graph is None:
        return "\n".join(f2_lines), []

    scope = "code" if norm_cond == "F3" else "all"
    ranked: list[RankedLocation] = graph.localize(counterexamples, scope=scope, k=top_k)
    if ranked:
        header = (
            "Likely code locations (most likely first):"
            if scope == "code"
            else "Likely locations across code and assets (most likely first):"
        )
        f2_lines.append(header)
        for idx, loc in enumerate(ranked, start=1):
            f2_lines.append(f"  {idx}. {loc.render()}")
    return "\n".join(f2_lines), [loc.to_dict() for loc in ranked]


def _render_f1(
    *,
    mode: str,
    total: int,
    passed: int,
    failed: int,
    counterexamples: list[CounterexampleInput],
    console_entries: list[str],
) -> str:
    rows = [f"{mode} tests: {passed}/{total} passed, {failed} failed."]
    groups: dict[tuple[str, str], list[str]] = {}
    stacks: dict[tuple[str, str], str] = {}
    for ce in counterexamples:
        if ce.is_exception:
            plain = ce.raw_message or ce.violated
        else:
            # Reconstruct unstructured assertion failure without JSON, rule,
            # tick, or internal state dictionary.
            plain = f"Expected {ce.expected}; actual {ce.actual}."
        key = (plain, ce.project_frame)
        groups.setdefault(key, []).append(ce.test_name or "?")
        if ce.raw_stack and key not in stacks:
            stacks[key] = ce.raw_stack

    for (plain, _), names in list(groups.items())[:_MAX_FAILURES]:
        rows.append(f"- {', '.join(names)}: {plain}")
        stack = stacks.get((plain, _), "")
        if stack:
            for sline in stack.splitlines()[:_MAX_RAW_STACK_LINES]:
                cleaned = sline.strip()
                if cleaned:
                    rows.append(f"    {cleaned}")
    if len(groups) > _MAX_FAILURES:
        rows.append(f"... {len(groups) - _MAX_FAILURES} more kinds of failure")
    if console_entries:
        rows.append("Console messages:")
        for entry in console_entries[:8]:
            rows.append(f"  {entry}")
    return "\n".join(rows)


def _render_f2_lines(
    *,
    mode: str,
    total: int,
    passed: int,
    failed: int,
    counterexamples: list[CounterexampleInput],
) -> list[str]:
    rows = [f"{mode} tests: {passed}/{total} passed, {failed} failed."]
    groups: dict[tuple[str, str, str, int | None, str, bool], list[str]] = {}
    for ce in counterexamples:
        key = (
            ce.violated,
            ce.expected,
            ce.actual,
            ce.tick,
            ce.project_frame,
            ce.is_exception,
        )
        groups.setdefault(key, []).append(ce.test_name or "?")

    for (violated, expected, actual, tick, frame, is_exc), names in list(
        groups.items()
    )[:_MAX_FAILURES]:
        rows.append(f"- {', '.join(names)}:")
        if is_exc:
            rows.append(f"  Violated: {violated}")
        else:
            tick_str = str(tick) if tick is not None else "n/a"
            rows.append(f"  Violated: {violated}")
            rows.append(f"  Expected: {expected}")
            rows.append(f"  Actual:   {actual}")
            rows.append(f"  Tick:     {tick_str}")
        if frame:
            rows.append(f"  at {frame}")
    if len(groups) > _MAX_FAILURES:
        rows.append(f"... {len(groups) - _MAX_FAILURES} more kinds of failure")
    return rows


def _extract_json_object(text: str) -> dict[str, Any] | None:
    if not text.startswith("{"):
        return None
    depth = 0
    in_str = False
    esc = False
    for idx, ch in enumerate(text):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    obj = json.loads(text[: idx + 1])
                except ValueError:
                    return None
                return obj if isinstance(obj, dict) else None
    try:
        obj = json.loads(text)
    except ValueError:
        return None
    return obj if isinstance(obj, dict) else None
