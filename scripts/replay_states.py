"""Counterfactual replay of logged states (G0: selection and dry run).

A state is the history of a recorded episode just before one of its assistant
turns. Replaying asks the model that turn again under a loop-control arm (a
different view of the history, a different thinking plan) and compares the
answer with the same turn asked again as recorded (the `baseline` arm), state
by state. States picked because their turn went badly will tend to do better
when asked again whatever the arm, so arms are compared with the re-asked
baseline, never with the logged answer.

usage:
  python scripts/replay_states.py select RUN_DIR [RUN_DIR ...] --out MANIFEST
         [--late N] [--pre-edit N] [--seed S]
  python scripts/replay_states.py dry-run MANIFEST [--arms baseline,...]
         [--tokenizer auto|ID|chars] [--out FILE]

select   writes the manifest: every turn cut at max_tokens_per_turn
         (`pre_cut`), N sampled turns that changed the project (`pre_edit`,
         turn_state.changes_project) and N sampled turns from the later half
         of the context sizes (`late`), per run, taken in turn from each task
         with a fixed seed. The manifest is the frozen sample: arms added
         later are run on the same states. States of one episode are not
         independent, so differences between arms are to be bootstrapped by
         task (as frognano/harness/leaf_unity/report.py does).
dry-run  builds the request of every state under every arm without calling a
         model, and reports the prompt sizes (tokens of the history with and
         without earlier reasoning, which is shown to some models and not to
         others; see scripts/loop_baseline.py).

Arms so far change what is sent (ContextView, G2): `strip`, `mask_w5_k10`,
`mask_w5_k10_strip`. Arms that change how a turn is asked (ThinkingPolicy, G1)
need each model's budgets, read off scripts/loop_baseline.py, and come with
asking the model (`run`), which runs only on the project owner's word with the
preset's OllamaChatClient, seed and GPU temperature hold.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import sys
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from frognano.harness.leaf_unity.context_view import ContextView  # noqa: E402
from frognano.harness.leaf_unity.turn_state import parse_history  # noqa: E402

CUT_EXIT = "max_tokens_per_turn"
TASKS = REPO / "tasks" / "redrunner"

# An arm turns the recorded history before a turn into what is sent.
Arm = Callable[[list[dict[str, Any]]], list[dict[str, Any]]]


def baseline_arm(history: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [dict(message) for message in history]


def view_arm(view: ContextView) -> Arm:
    """An arm that sends a ContextView of the history (G2). The view is a pure
    function of the history, so it is the view the episode would have sent
    at that turn had the arm been on from the start."""
    return view.build


ARMS: dict[str, Arm] = {
    "baseline": baseline_arm,
    "strip": view_arm(ContextView(mask_observations=False, past_reasoning="strip")),
    "mask_w5_k10": view_arm(ContextView(obs_window=5, compact_every=10)),
    "mask_w5_k10_strip": view_arm(
        ContextView(obs_window=5, compact_every=10, past_reasoning="strip")
    ),
}


def load_run(run_dir: Path) -> tuple[str, list[tuple[str, int, Path]]]:
    """The run's model name and its latest trajectory per (task, seed)."""
    config = json.loads((run_dir / "config.json").read_text(encoding="utf-8"))
    model = str((config.get("model") or {}).get("name") or run_dir.parent.name)
    latest: dict[tuple[str, int], Path] = {}
    order: list[tuple[str, int]] = []
    for line in (run_dir / "results.jsonl").read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        key = (str(row["instance_id"]), int(row["seed"]))
        path = Path(str(row.get("trajectory") or ""))
        if not path.is_file():
            path = run_dir / "trajectories" / key[0] / f"trajectory_seed-{key[1]}.json"
        if key not in latest:
            order.append(key)
        latest[key] = path
    return model, [(task, seed, latest[(task, seed)]) for task, seed in order]


def history_chars(messages: list[dict[str, Any]]) -> int:
    """Size of a history without reasoning, in characters (model-agnostic)."""
    total = 0
    for message in messages:
        total += len(str(message.get("content") or ""))
        for call in message.get("tool_calls") or []:
            function = call.get("function") or {}
            total += len(str(function.get("arguments") or ""))
    return total


def select_states(
    run_dirs: list[Path], *, late: int, pre_edit: int, seed: int
) -> list[dict[str, Any]]:
    states: list[dict[str, Any]] = []
    for run_dir in run_dirs:
        model, episodes = load_run(run_dir)
        candidates: dict[str, list[dict[str, Any]]] = defaultdict(list)
        sizes: list[int] = []
        for task, episode_seed, path in episodes:
            trajectory = json.loads(path.read_text(encoding="utf-8"))
            messages = trajectory.get("messages") or []
            turns = parse_history(messages)
            cut = trajectory.get("exit_reason") == CUT_EXIT
            for turn in turns:
                state = {
                    "id": f"{model}/{task}/s{episode_seed}/t{turn.index}",
                    "model": model,
                    "run_dir": str(run_dir),
                    "task": task,
                    "seed": episode_seed,
                    "trajectory": str(path),
                    "turn": turn.index,
                    "message_index": turn.message_index,
                    "history_chars": history_chars(messages[: turn.message_index]),
                }
                expected = TASKS / task / "tests" / "expected.json"
                if expected.is_file():
                    state["expected"] = str(expected)
                if cut and turn is turns[-1] and not turn.calls:
                    candidates["pre_cut"].append(state)
                    continue
                if turn.index == 0:
                    continue
                sizes.append(state["history_chars"])
                if turn.mutated:
                    candidates["pre_edit"].append(state)
                candidates["any"].append(state)
        middle = float(np.median(sizes)) if sizes else 0.0
        rng = random.Random(f"{seed}:{model}")
        chosen = {state["id"] for state in candidates["pre_cut"]}
        picked = [dict(state, category="pre_cut") for state in candidates["pre_cut"]]
        pools = (
            ("pre_edit", candidates["pre_edit"], pre_edit),
            (
                "late",
                [s for s in candidates["any"] if s["history_chars"] >= middle],
                late,
            ),
        )
        for category, pool, wanted in pools:
            pool = [state for state in pool if state["id"] not in chosen]
            for state in stratified_sample(pool, wanted, rng):
                chosen.add(state["id"])
                picked.append(dict(state, category=category))
        states.extend(picked)
    return states


def stratified_sample(
    pool: list[dict[str, Any]], wanted: int, rng: random.Random
) -> list[dict[str, Any]]:
    """Up to `wanted` states taken in turn from each task, so that long
    episodes of a few tasks do not fill the sample."""
    by_task: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for state in pool:
        by_task[state["task"]].append(state)
    queues = []
    for task in sorted(by_task):
        items = list(by_task[task])
        rng.shuffle(items)
        queues.append(items)
    taken: list[dict[str, Any]] = []
    while len(taken) < wanted and any(queues):
        for queue in queues:
            if queue and len(taken) < wanted:
                taken.append(queue.pop())
    return taken


def state_history(state: dict[str, Any]) -> tuple[list[dict[str, Any]], list[Any]]:
    trajectory = json.loads(Path(state["trajectory"]).read_text(encoding="utf-8"))
    messages = trajectory.get("messages") or []
    return messages[: int(state["message_index"])], trajectory.get("tools") or []


def run_token_counter(state: dict[str, Any]) -> str:
    """The run's own token counter (summary.json), else 4 characters a token."""
    summary = Path(state["run_dir"]) / "summary.json"
    if summary.is_file():
        value = json.loads(summary.read_text(encoding="utf-8")).get("token_counter")
        if value:
            return str(value).split(":")[-1]
    return "chars"


def make_counter(spec: str) -> Callable[[str], int]:
    if spec == "chars":
        return lambda text: math.ceil(len(text or "") / 4)
    from transformers import AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(spec, local_files_only=True)
    return lambda text: (
        len(tokenizer.encode(text, add_special_tokens=False)) if text else 0
    )


def prompt_size(
    view: list[dict[str, Any]], tools: list[Any], count: Callable[[str], int]
) -> dict[str, int]:
    plain = count(json.dumps(tools, ensure_ascii=False))
    reasoning = 0
    for message in view:
        plain += count(str(message.get("content") or ""))
        for call in message.get("tool_calls") or []:
            function = call.get("function") or {}
            plain += count(
                str(function.get("name") or "") + str(function.get("arguments") or "")
            )
        reasoning += count(
            str(message.get("reasoning_content") or message.get("reasoning") or "")
        )
    return {"prompt_without_reasoning": plain, "reasoning_in_history": reasoning}


def dry_run(
    states: list[dict[str, Any]], arms: list[str], counter_spec: str
) -> dict[str, Any]:
    unknown = [arm for arm in arms if arm not in ARMS]
    if unknown:
        raise SystemExit(f"unknown arm(s): {', '.join(unknown)}; known: {list(ARMS)}")
    counters: dict[str, Callable[[str], int]] = {}
    rows = []
    for state in states:
        spec = counter_spec if counter_spec != "auto" else run_token_counter(state)
        if spec not in counters:
            counters[spec] = make_counter(spec)
        count = counters[spec]
        history, tools = state_history(state)
        for arm in arms:
            view = ARMS[arm](history)
            rows.append(
                {
                    "id": state["id"],
                    "model": state["model"],
                    "category": state["category"],
                    "arm": arm,
                    "messages": len(view),
                    **prompt_size(view, tools, count),
                }
            )
    groups: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        groups[(row["model"], row["category"], row["arm"])].append(row)
    summary = []
    for (model, category, arm), items in sorted(groups.items()):
        plain = [item["prompt_without_reasoning"] for item in items]
        reasoning = [item["reasoning_in_history"] for item in items]
        summary.append(
            {
                "model": model,
                "category": category,
                "arm": arm,
                "states": len(items),
                "median_prompt_without_reasoning": int(np.median(plain)),
                "max_prompt_without_reasoning": int(max(plain)),
                "median_reasoning_in_history": int(np.median(reasoning)),
            }
        )
    return {"token_counter": sorted(counters), "summary": summary, "rows": rows}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    select = sub.add_parser("select")
    select.add_argument("run_dirs", type=Path, nargs="+")
    select.add_argument("--out", type=Path, required=True)
    select.add_argument("--late", type=int, default=40)
    select.add_argument("--pre-edit", type=int, default=20)
    select.add_argument("--seed", type=int, default=0)
    dry = sub.add_parser("dry-run")
    dry.add_argument("manifest", type=Path)
    dry.add_argument("--arms", default="baseline")
    dry.add_argument("--tokenizer", default="auto")
    dry.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)

    if args.command == "select":
        states = select_states(
            args.run_dirs, late=args.late, pre_edit=args.pre_edit, seed=args.seed
        )
        manifest = {
            "seed": args.seed,
            "late": args.late,
            "pre_edit": args.pre_edit,
            "states": states,
        }
        args.out.write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8")
        counts: dict[tuple[str, str], int] = defaultdict(int)
        for state in states:
            counts[(state["model"], state["category"])] += 1
        for (model, category), number in sorted(counts.items()):
            print(f"{model}\t{category}\t{number}")
        return

    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    result = dry_run(
        manifest["states"],
        [arm.strip() for arm in args.arms.split(",") if arm.strip()],
        args.tokenizer,
    )
    if args.out:
        args.out.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(result["summary"], indent=1))


if __name__ == "__main__":
    main()
