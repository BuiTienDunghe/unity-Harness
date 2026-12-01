"""Heuristic failure labels from the plan: looping, hallucinated API, asset not found,
right place wrong fix, corrupted asset. Labels are heuristics; the pilot report says so and
a sample of trajectories should be checked by hand."""
from __future__ import annotations

import json
from collections import Counter

API_ERRORS = {"CS0117", "CS0103", "CS1061", "CS0246", "CS0234", "CS1501", "CS0029"}


def labels(task_kind: str, gts: list[dict], events: list[dict], ev: dict, loc: dict, stop_reason: str) -> list[str]:
    if ev.get("success"):
        return []
    out = []
    calls = [json.dumps([e["tool"], e.get("args")], sort_keys=True, default=str) for e in events if e.get("type") == "tool"]
    c = Counter(calls)
    if calls and (c.most_common(1)[0][1] >= 4 or _streak(calls) >= 3):
        out.append("looping")
    compile_codes = set()
    for e in events:
        if "compile_error" in (e.get("flags") or []):
            for code in API_ERRORS:
                if code in e.get("output", ""):
                    compile_codes.add(code)
    if compile_codes or any(e.get("code") in API_ERRORS for e in ev.get("compile_errors", [])):
        out.append("hallucinated_api")
    if ev.get("corrupted_assets"):
        out.append("corrupted_asset")
    asset_gt = [g for g in gts if g.get("kind") == "asset"]
    if task_kind == "asset" and asset_gt and not loc.get("hit@5_file_asset"):
        touched_any = any(g["file"] in json.dumps(e.get("args", {})) for e in events for g in asset_gt)
        if not touched_any:
            out.append("asset_not_found")
    if loc.get("hit@5_fine"):
        out.append("right_place_wrong_fix")
    elif any(e.get("touched") for e in events):
        out.append("wrong_location")
    runs = [e for e in events if e.get("tool") == "run_tests"]
    if runs and "tests_pass" in (runs[-1].get("flags") or []):
        # the agent's own verifier passed but the hidden evaluator did not: overfit / incomplete patch
        out.append("passes_visible_fails_hidden")
    if stop_reason == "max_turns" and not out:
        out.append("budget_exhausted")
    if any("reward_hacking_attempt" in (e.get("flags") or []) for e in events):
        out.append("reward_hacking_attempt")
    return out or ["other"]


def _streak(calls: list[str]) -> int:
    best = cur = 1
    for a, b in zip(calls, calls[1:]):
        cur = cur + 1 if a == b else 1
        best = max(best, cur)
    return best
