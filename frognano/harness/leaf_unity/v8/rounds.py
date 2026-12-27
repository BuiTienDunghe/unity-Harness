"""The rounds of one task: a new chat each, on the best state so far, in the same Editor.

v7 closed the Editor, graded the attempt it had given up, and started another Editor: about
four minutes without the model. Here the files go back to the best state and the next chat
starts. All rounds share one time limit.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from frognano.harness.leaf_unity.fresh_attempt import SEED_STEP
from frognano.harness.leaf_unity.v8 import messages
from frognano.harness.leaf_unity.v8.engine import Engine
from frognano.harness.leaf_unity.v8.patches import diff

logger = logging.getLogger(__name__)
MIN_LEFT_SEC = 120

# run(instruction, seconds left, added to the sampling seed) -> (trajectory, seconds waited for the server)
Run = Callable[[str, int, int], tuple[dict[str, Any], float]]


def instruction(engine: Engine, bug_report: str, repo_path: str) -> str:
    """The first message of a round: the bug report, the tools, and what is measured now."""
    ledger = engine.ledger
    assert ledger is not None
    task = messages.task(engine.system_prompt, engine.revert)
    rows = [task.format(report=bug_report.strip(), repo=repo_path)]
    kept = diff(ledger.origin, ledger.base)
    if engine.notebook:
        note = messages.notebook(diff(ledger.origin, ledger.best), ledger)
    else:
        note = messages.next_round(kept, ledger.aside, ledger.origin_result, ledger.best_result)
    if note:
        rows += ["", "---", messages.NOTEBOOK_HEAD, note]
    found = engine.current()
    rows += ["", "---", messages.TEST_RESULT_HEAD, engine.describe(found)]
    return "\n".join(rows)


def run_rounds(
    engine: Engine,
    run: Run,
    first_message: Callable[[], str],
    *,
    limit: float,
    most: int,
    folder: Path,
    seed: int,
    clock: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    """The last round's trajectory; earlier ones are saved beside it, as v7 names them."""
    began, waited = clock(), 0.0
    records: list[dict[str, Any]] = []
    while True:
        number = len(records) + 1
        left = limit - (clock() - began - waited)
        trajectory, wait = run(first_message(), max(1, int(left)), SEED_STEP * (number - 1))
        waited += wait
        left = limit - (clock() - began - waited)
        if trajectory.get("exit_reason") == "cancelled":
            # Somebody stopped the run: no more tests, and the files stay as the model left them.
            engine.wait(whole=False)
            green = False
        else:
            green = engine.finish_round(left)
        ledger = engine.ledger
        records.append(
            {
                "attempt": number,
                "exit_reason": trajectory.get("exit_reason"),
                "n_steps": trajectory.get("n_steps"),
                "elapsed_sec": round(float(trajectory.get("elapsed_sec") or 0.0), 1),
                "failing": engine.left_failing if not engine.best else 0 if green else len(ledger.best_result.failures),
            }
        )
        left = limit - (clock() - began - waited)
        stopped = trajectory.get("exit_reason") in ("cancelled", "llm_query_error", "tool_error", "unknown")
        if green or stopped or number >= most or left < MIN_LEFT_SEC:
            break
        _save(folder / f"trajectory_seed-{seed}.attempt{number}.json", {**trajectory, "round": records[-1]})
        engine.next_round()
    trajectory["fresh_attempt"] = {
        "second_attempts": len(records) - 1,
        "records": records,
        "steps_all_attempts": sum(int(r["n_steps"] or 0) for r in records),
        "sec_all_attempts": round(clock() - began - waited, 1),
    }
    if engine.over:
        trajectory["undone_after_green"] = engine.polish(time.monotonic() + max(left, 0.0))
    return trajectory


def _save(path: Path, value: dict[str, Any]) -> None:
    try:
        path.write_text(json.dumps(value, ensure_ascii=False, default=str), encoding="utf-8")
    except OSError:
        logger.warning("could not save %s", path, exc_info=True)
