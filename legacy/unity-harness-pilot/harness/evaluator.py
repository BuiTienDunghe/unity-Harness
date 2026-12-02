"""Outer evaluator (hidden from the agent) and the metrics of the plan.

Repair success : all of the task's target hidden tests pass.
Regression     : hidden tests that pass on the unmutated project but fail after the fix.
Localization   : hit@k of the locations the agent edited, against the task's valid fault set,
                 at file level and at fine level (method / object+component[+field]); split
                 into code and asset.
"""
from __future__ import annotations

import json
import shutil
import tempfile
from functools import lru_cache
from pathlib import Path

from .backends.base import Backend, RunResult
from .tasks import Materialized, Task, install_hidden_tests
from .unity_yaml import UnityFile, UnityYamlError

_BASELINE: dict[tuple[str, str], dict[str, str]] = {}


def baseline_outcomes(task: Task, backend: Backend) -> dict[str, str]:
    """Hidden-test outcomes on the clean project (cached per game and backend)."""
    key = (task.game, backend.name)
    if key not in _BASELINE:
        tmp = Path(tempfile.mkdtemp(prefix="baseline-"))
        try:
            ws = tmp / "ws"
            shutil.copytree(task.game_dir(), ws, ignore=shutil.ignore_patterns("Library", "Temp", "Logs"))
            backend.prepare(ws)
            install_hidden_tests(task, ws)
            run = backend.run_tests(ws, ["hidden"])
            _BASELINE[key] = {t.name: t.outcome for t in run.tests}
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    return _BASELINE[key]


def evaluate(m: Materialized, backend: Backend) -> dict:
    task = m.task
    base = baseline_outcomes(task, backend)
    tmp = Path(tempfile.mkdtemp(prefix="eval-"))
    try:
        ws = tmp / "ws"
        shutil.copytree(m.workspace, ws, ignore=shutil.ignore_patterns("Library", "Temp", "Logs"))
        if (m.workspace / "Library").exists():
            shutil.copytree(m.workspace / "Library", ws / "Library")
        install_hidden_tests(task, ws)
        run = backend.run_tests(ws, ["hidden"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    outcomes = {t.name: t.outcome for t in run.tests}
    targets = {t: outcomes.get(t, "missing") for t in task.target_tests}
    evaluated = {t: o for t, o in targets.items() if o != "missing"}
    success = run.compiled and bool(evaluated) and all(o == "passed" for o in evaluated.values())
    regressions = [n for n, o in outcomes.items()
                   if base.get(n) == "passed" and o in ("failed", "error") and n not in task.target_tests]
    if not run.compiled:
        regressions = ["<compile>"]
    return {
        "success": bool(success),
        "clean_success": bool(success) and not regressions,
        "targets": targets,
        "partial_eval": len(evaluated) < len(targets),
        "not_evaluated": [t for t, o in targets.items() if o == "missing"],
        "regressions": regressions,
        "compiled": run.compiled,
        "compile_errors": [e.__dict__ for e in run.compile_errors[:10]],
        "hidden_outcomes": outcomes,
        "corrupted_assets": corrupted_assets(m.workspace),
        "eval_duration_s": round(run.duration_s, 2),
        "eval_unity_calls": run.unity_calls,
    }


def corrupted_assets(ws: Path) -> list[str]:
    bad = []
    for p in Path(ws).joinpath("Assets").rglob("*"):
        if p.suffix in (".prefab", ".unity"):
            try:
                UnityFile.load(p)
            except (UnityYamlError, UnicodeDecodeError) as e:
                bad.append(f"{p.relative_to(ws).as_posix()}: {e}")
    return bad


# --------------------------------------------------------------------------------------------
def loc_match(pred: dict, gt: dict, level: str) -> bool:
    if pred.get("file") != gt.get("file"):
        return False
    if level == "file":
        return True
    if gt.get("kind") == "code":
        gs, ps = gt.get("symbol"), pred.get("symbol")
        if not gs:
            return True
        if not ps:
            return False
        return ps == gs or (("." not in gs) and ps.split(".")[0] == gs)
    if pred.get("object") != gt.get("object") or pred.get("component") != gt.get("component"):
        return False
    return not gt.get("field") or pred.get("field") == gt.get("field")


def hit_at_k(preds: list[dict], gts: list[dict], k: int, level: str, kind: str | None = None) -> bool | None:
    gts = [g for g in gts if kind is None or g.get("kind") == kind]
    if not gts:
        return None
    return any(loc_match(p, g, level) for p in preds[:k] for g in gts)


def localization_metrics(preds: list[dict], gts: list[dict], ks=(1, 3, 5)) -> dict:
    out = {}
    for level in ("file", "fine"):
        for k in ks:
            out[f"hit@{k}_{level}"] = hit_at_k(preds, gts, k, level)
            for kind in ("code", "asset"):
                out[f"hit@{k}_{level}_{kind}"] = hit_at_k(preds, gts, k, level, kind)
    return out


def edited_locations(events: list[dict]) -> list[dict]:
    """Ordered, de-duplicated locations the agent changed."""
    out, seen = [], set()
    for e in events:
        for t in e.get("touched") or []:
            key = json.dumps(t, sort_keys=True)
            if key not in seen and e.get("ok"):
                seen.add(key)
                out.append(t)
    return out
