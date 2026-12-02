"""The five feedback conditions F0-F4. Each adds exactly one layer over the previous one.

F0 PASS/FAIL only
F1 raw console log + stack traces
F2 runtime counterexample: violated condition, expected vs actual, tick
F3 F2 + code-only localization
F4 F2 + code+asset localization (Runtime-to-Asset Mapping)
"""
from __future__ import annotations

from pathlib import Path

from .backends.base import RunResult
from .counterexample import extract
from .localize import code_only, runtime_to_asset
from .unity_index import UnityIndex

CONDITIONS = ("F0", "F1", "F2", "F3", "F4")


def render(run: RunResult, condition: str, ws: Path, max_items: int = 3, max_chars: int = 2500,
           k: int = 5) -> tuple[str, list[dict]]:
    """Returns (text shown to the agent, localized locations shown, for logging)."""
    if condition not in CONDITIONS:
        raise ValueError(condition)
    total = len(run.tests)
    failing = run.failing()
    if run.passed:
        return f"PASS ({total} tests)", []
    if condition == "F0":
        return "FAIL", []
    if condition == "F1":
        parts = []
        for e in run.compile_errors[:10]:
            parts.append(f"{e.file}({e.line}): error {e.code}: {e.message}")
        for t in failing[:max_items]:
            parts.append(f"--- {t.name} [{t.outcome}]\n{t.message}\n{t.stack}")
        if not run.compile_errors and not failing:
            parts.append(run.log[-1500:])
        return _cap("FAIL\n" + "\n".join(parts), max_chars), []

    ces, compile_fail = extract(run)
    lines = [f"FAIL: {len(failing)} of {total} checks failed" if total else "FAIL"]
    if compile_fail:
        lines = [f"FAIL: the project does not compile ({len(compile_fail)} errors)"]
        for c in compile_fail[:5]:
            lines.append(f"- {c.file} line {c.line}: {c.message} [{c.code}]")
        return _cap("\n".join(lines), max_chars), []
    for i, ce in enumerate(ces[:max_items], 1):
        tick = f"tick {ce.tick}" if ce.tick is not None else "n/a"
        lines.append(f"[{i}] Violated: {ce.violated}\n    Expected: {ce.expected}\n    Actual:   {ce.actual}\n    When:     {tick}")
    shown: list[dict] = []
    if condition in ("F3", "F4"):
        idx = UnityIndex.build(ws)
        locs = code_only(ces, ws, idx, k) if condition == "F3" else runtime_to_asset(ces, ws, idx, k)
        if locs:
            lines.append("Likely locations (most likely first):")
            lines += [f"  {j}. {l.render()}" for j, l in enumerate(locs, 1)]
        shown = [l.to_dict() for l in locs]
    return _cap("\n".join(lines), max_chars), shown


def _cap(s: str, n: int) -> str:
    return s if len(s) <= n else s[: n - 40] + f"\n... [truncated {len(s) - n + 40} chars]"
