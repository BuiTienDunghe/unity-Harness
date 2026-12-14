"""Counterfactual replay of logged states: selection, dry run, re-asking, comparison.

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
         others; see scripts/loop_baseline.py), each arm's plan, and a rough
         GPU time per sample (estimate_sec) for planning a run.

run      asks the model again: every state, arm and sample (seed = --seed +
         sample, the same for every arm, so arms are compared on common
         random numbers), with a client made as the run's preset made it
         (model settings, one request at a time, GPU temperature hold; empty
         --gpu-pause-c turns the hold off for a model served elsewhere). One
         JSON row per answer is appended to --out; rerunning skips rows
         already there. --max-tokens-per-turn lowers the cap for every arm
         alike (a cheaper proxy for "would have been cut"). Runs only on the
         project owner's word: it uses the GPU for hours.
summarize compares each arm with the re-asked baseline (see summarize()).

Arms (ARMS): `baseline` (as P5), the views `strip`, `mask_w5_k10`,
`mask_w5_k10_strip`, and the thinking plans `loop_stop`, `no_think_easy`,
`cap_p90`, `cap_p95`, `cap_p99` and `cap_p95_mask_strip`. Caps come from each
model's scripts/loop_baseline.py output, given as --baseline MODEL=FILE.
Rescue-only arms (2026-12-11, after the Qwen loop pilot, where `cap_p95` stopped
7.9% of turns and lost asset tasks): `cut_only` commits only a turn really cut
at max_tokens_per_turn and is asked exactly as `baseline` until then;
`rescue` also stops a looping thought. Both ask a commit again when it
repeats a call made since the project last changed. Every row says whether its
answer repeats such a call (`repeats_call`).
"""

from __future__ import annotations

import argparse
import json
import math
import os
import random
import sys
import time
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from frognano.harness.leaf.agent import LeafConfig  # noqa: E402
from frognano.harness.leaf.ollama_client import (  # noqa: E402
    LoopDetector,
    OllamaChatClient,
    canonical_call,
)
from frognano.harness.leaf_unity.context_view import ContextView  # noqa: E402
from frognano.harness.leaf_unity.thinking_policy import ThinkingPolicy  # noqa: E402
from frognano.harness.leaf_unity.turn_state import (  # noqa: E402
    ToolCall,
    calls_since_last_change,
    changes_project,
    parse_history,
)

CUT_EXIT = "max_tokens_per_turn"
TASKS = REPO / "tasks" / "redrunner"

PHASE_QUANTILES = ("p90", "p95", "p99")
CAPPED_PHASES = ("after_nav", "after_test_fail")
EASY_PHASES = ("start", "after_edit", "after_test_pass")


@dataclass(frozen=True)
class ArmSpec:
    """One replay arm: what is sent (`view`) and how the turn is asked.

    `cap` caps thinking in `CAPPED_PHASES` at that quantile of the model's own
    normal turns of the phase (scripts/loop_baseline.py `cap_options_by_phase`,
    given per model with --baseline); `no_think_easy` asks the turns of
    `EASY_PHASES` with thinking off; `detect_loops` stops a looping thought.
    Any stop is committed (asked again to act). `commit_cuts` commits a turn
    really cut at max_tokens_per_turn even with nothing else on; such a turn
    is asked exactly as P5 asked it (not streamed) until it is cut.
    `avoid_repeats` asks a commit again when it repeats a call made since the
    project last changed. An arm with none of these is asked as P5 asked it.
    """

    view: ContextView | None = None
    cap: str | None = None
    no_think_easy: bool = False
    detect_loops: bool = False
    commit_cuts: bool = False
    avoid_repeats: bool = False

    @property
    def plans(self) -> bool:
        return bool(
            self.cap or self.no_think_easy or self.detect_loops or self.commit_cuts
        )

    def policy(self, caps: dict[str, Any] | None) -> ThinkingPolicy | None:
        if not self.plans:
            return None
        budgets: dict[str, int] = {}
        if self.cap:
            if not caps:
                raise SystemExit(
                    "an arm with a thinking cap needs --baseline MODEL=FILE "
                    "(scripts/loop_baseline.py output) for every model"
                )
            for phase in CAPPED_PHASES:
                option = ((caps.get(phase) or {}).get("caps") or {}).get(self.cap)
                if option:
                    budgets[phase] = int(option["cap_chars"])
        if self.no_think_easy:
            budgets.update({phase: 0 for phase in EASY_PHASES})
        return ThinkingPolicy(
            phase_budget_chars=budgets,
            commit_on_cut=bool(self.cap or self.detect_loops or self.commit_cuts),
            loop_detector=LoopDetector() if self.detect_loops else None,
            avoid_repeats=self.avoid_repeats,
        )


MASK = ContextView(obs_window=5, compact_every=10)
MASK_STRIP = ContextView(obs_window=5, compact_every=10, past_reasoning="strip")
ARMS: dict[str, ArmSpec] = {
    "baseline": ArmSpec(),
    "strip": ArmSpec(view=ContextView(mask_observations=False, past_reasoning="strip")),
    "mask_w5_k10": ArmSpec(view=MASK),
    "mask_w5_k10_strip": ArmSpec(view=MASK_STRIP),
    "loop_stop": ArmSpec(detect_loops=True),
    "no_think_easy": ArmSpec(no_think_easy=True),
    **{f"cap_{q}": ArmSpec(cap=q, detect_loops=True) for q in PHASE_QUANTILES},
    "cap_p95_mask_strip": ArmSpec(view=MASK_STRIP, cap="p95", detect_loops=True),
    "cut_only": ArmSpec(commit_cuts=True, avoid_repeats=True),
    "rescue": ArmSpec(detect_loops=True, avoid_repeats=True),
}


def view_of(arm: ArmSpec, history: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """What the arm sends. The view is a pure function of the history, so it
    is the view the episode would have sent had the arm been on throughout."""
    if arm.view is None:
        return [dict(message) for message in history]
    return arm.view.build(history)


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


# Rough costs for planning a run, from the G4 probe on the PC GPU
# (phase0/runs/g4-probe-2026-12-10: both models alike within 5%).
CHARS_PER_TOKEN = 3.3
PREFILL_TOK_PER_S = 4500.0  # no prompt cache: the worst case
# Decode speed by context size: (prompt tokens, tokens per second).
DECODE_SPEED = ((900, 114.0), (11500, 106.0), (47500, 80.0), (88000, 63.0))
COMMIT_TOKENS = 150


def decode_tok_per_s(context: int) -> float:
    points = DECODE_SPEED
    if context <= points[0][0]:
        return points[0][1]
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        if context <= x1:
            return y0 + (y1 - y0) * (context - x0) / (x1 - x0)
    return points[-1][1]


def estimate_sec(
    prompt_tokens: int, logged_chars: int, plan: Any, max_tokens: int
) -> float:
    """GPU seconds of one re-asked turn: the whole prompt read without cache,
    and as much output as the logged turn had (capped), less what the plan
    stops, at the decode speed of that context; a stopped turn adds the
    commit request, its prompt read again (Qwen shows earlier reasoning only
    to turns that think, so a commit's prompt differs from the turn's)."""
    speed = decode_tok_per_s(prompt_tokens)
    out = min(logged_chars / CHARS_PER_TOKEN, max_tokens)
    seconds = prompt_tokens / PREFILL_TOK_PER_S
    if plan is not None and not plan.think:
        return seconds + COMMIT_TOKENS / speed
    if plan is not None and plan.budget_chars:
        budget = plan.budget_chars / CHARS_PER_TOKEN
        if out > budget:
            seconds += prompt_tokens / PREFILL_TOK_PER_S
            out = budget + COMMIT_TOKENS
    return seconds + out / speed


def dry_run(
    states: list[dict[str, Any]],
    arms: list[str],
    counter_spec: str,
    caps: dict[str, dict[str, Any]] | None = None,
    max_tokens: int = 8192,
) -> dict[str, Any]:
    unknown = [arm for arm in arms if arm not in ARMS]
    if unknown:
        raise SystemExit(f"unknown arm(s): {', '.join(unknown)}; known: {list(ARMS)}")
    caps = caps or {}
    counters: dict[str, Callable[[str], int]] = {}
    rows = []
    for state in states:
        spec = counter_spec if counter_spec != "auto" else run_token_counter(state)
        if spec not in counters:
            counters[spec] = make_counter(spec)
        count = counters[spec]
        history, tools = state_history(state)
        logged = logged_turn_chars(state)
        for arm in arms:
            view = view_of(ARMS[arm], history)
            sizes = prompt_size(view, tools, count)
            plan = None
            if ARMS[arm].plans and (caps.get(state["model"]) or not ARMS[arm].cap):
                plan = ARMS[arm].policy(caps.get(state["model"])).plan(history)
            rows.append(
                {
                    "id": state["id"],
                    "model": state["model"],
                    "category": state["category"],
                    "arm": arm,
                    "messages": len(view),
                    **sizes,
                    "phase": plan.phase if plan else None,
                    "budget_chars": plan.budget_chars if plan else None,
                    "think": plan.think if plan else True,
                    "est_sec": round(
                        estimate_sec(
                            sizes["prompt_without_reasoning"]
                            + sizes["reasoning_in_history"],
                            logged,
                            plan,
                            max_tokens,
                        ),
                        1,
                    ),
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
                "est_gpu_sec_per_sample": round(sum(i["est_sec"] for i in items)),
            }
        )
    total = round(sum(row["est_sec"] for row in rows))
    return {
        "token_counter": sorted(counters),
        "est_gpu_sec_per_sample": total,
        "summary": summary,
        "rows": rows,
    }


def logged_turn_chars(state: dict[str, Any]) -> int:
    """Reasoning and text of the recorded turn at the state (its output)."""
    trajectory = json.loads(Path(state["trajectory"]).read_text(encoding="utf-8"))
    messages = trajectory.get("messages") or []
    index = int(state["message_index"])
    if index >= len(messages):
        return 0
    turn = messages[index]
    return len(str(turn.get("reasoning_content") or turn.get("reasoning") or "")) + len(
        str(turn.get("content") or "")
    )


# --- asking the model again (`run`) ------------------------------------------------

ClientFactory = Callable[[dict[str, Any], int, argparse.Namespace], Any]


def make_client(
    state: dict[str, Any], seed: int, args: argparse.Namespace
) -> OllamaChatClient:
    """A client as the run's preset made it: same model settings and sampling,
    one request at a time, the GPU temperature hold, and this sample's seed."""
    config = json.loads(
        (Path(state["run_dir"]) / "config.json").read_text(encoding="utf-8")
    )
    model = dict(config.get("model") or {})
    cap = args.max_tokens_per_turn or model.get("max_tokens_per_turn")
    extra = dict(model.get("extra_body") or {})
    if args.max_tokens_per_turn and "max_tokens" in extra:
        extra["max_tokens"] = args.max_tokens_per_turn
    leaf = LeafConfig(
        model=str(model["name"]),
        base_url=str(args.base_url or model["base_url"]),
        api_key=os.environ.get(str(model.get("api_key_env") or "OPENAI_API_KEY"))
        or "ollama",
        temperature=float(model.get("temperature", 0.6)),
        max_tokens_per_turn=cap,
        timeout_sec=int(model.get("timeout_sec") or 1800),
        max_retries=int(model.get("max_retries") or 2),
        parallel_tool_calls=bool(model.get("parallel_tool_calls", True)),
        max_context_tokens=int(config.get("max_context_tokens") or 122880),
        extra_body=extra,
    )
    client = OllamaChatClient(
        leaf,
        max_concurrent_requests=1,
        gpu_temp_pause_c=args.gpu_pause_c,
        gpu_temp_resume_c=args.gpu_resume_c,
    )
    client.set_sampling_seed(seed)
    return client


def fault_files(state: dict[str, Any]) -> list[str]:
    path = state.get("expected")
    if not path or not Path(path).is_file():
        return []
    expected = json.loads(Path(path).read_text(encoding="utf-8"))
    files = [
        str(item.get("file") or "")
        for key in ("fault_locations", "also_acceptable_locations")
        for item in expected.get(key) or []
        if isinstance(item, dict)
    ]
    return sorted({item for item in files if item})


def mentions(text: str, files: list[str]) -> bool:
    """Whether a call's arguments name one of the files (by path or file name)."""
    return any(item in text or Path(item).name in text for item in files)


def elided_paths(view: list[dict[str, Any]]) -> set[str]:
    """Files whose Read result the view replaced by a stub."""
    paths = set()
    for message in view:
        content = str(message.get("content") or "")
        if message.get("role") == "tool" and content.startswith("[Read result of "):
            paths.add(content[len("[Read result of ") :].split(" elided", 1)[0])
    return paths


def answer_row(
    response: Any,
    client: Any,
    *,
    view: list[dict[str, Any]],
    tools: list[Any],
    files: list[str],
    history: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """What one re-asked turn cost and did. `repeats_call`: the answer makes
    a call already made since the project last changed in `history` (the view
    when not given), so its result could not be new."""
    choice = (getattr(response, "choices", None) or [None])[0]
    message = getattr(choice, "message", None)
    calls = list(getattr(message, "tool_calls", None) or [])
    names = [str(call.function.name) for call in calls]
    known = {str((tool.get("function") or {}).get("name")) for tool in tools}
    valid = bool(calls)
    for call in calls:
        try:
            parsed = json.loads(call.function.arguments or "{}")
        except (TypeError, json.JSONDecodeError):
            parsed = None
        valid = valid and isinstance(parsed, dict) and call.function.name in known
    raw = [str(call.function.arguments or "") for call in calls]
    made = calls_since_last_change(parse_history(view if history is None else history))
    elided = elided_paths(view)
    requests = list(getattr(client, "requests", None) or [])
    completion = [r.get("completion_tokens") for r in requests]
    finish = str(getattr(choice, "finish_reason", "") or "")
    content = str(getattr(message, "content", None) or "")
    return {
        "requests": len(requests),
        "sec": round(sum(float(r.get("sec") or 0) for r in requests), 3),
        "prompt_tokens": requests[0].get("prompt_tokens") if requests else None,
        "completion_tokens": (
            sum(completion) if all(isinstance(c, int) for c in completion) else None
        ),
        "reasoning_chars": sum(int(r.get("reasoning_chars") or 0) for r in requests),
        "acted": bool(calls),
        "valid_call": valid,
        "tool_names": names,
        "answered_in_text": not calls and bool(content.strip()),
        "cut": not calls and not content.strip() and finish in ("length", "max_tokens"),
        "committed": bool(getattr(client, "commits", None)),
        "touches_fault": any(mentions(text, files) for text in raw),
        "edits_fault": any(
            mentions(str(call.function.arguments or ""), files)
            and changes_project(_as_turn_call(call))
            for call in calls
        ),
        "rereads_elided": any(
            name == "Read" and any(path in text for path in elided)
            for name, text in zip(names, raw)
        ),
        "repeats_call": any(
            canonical_call(name, text) in made for name, text in zip(names, raw)
        ),
    }


def _as_turn_call(call: Any) -> ToolCall:
    raw = str(call.function.arguments or "")
    try:
        arguments = json.loads(raw or "{}")
    except json.JSONDecodeError:
        arguments = {}
    return ToolCall(
        call_id=str(getattr(call, "id", "") or ""),
        name=str(call.function.name),
        raw_arguments=raw,
        arguments=arguments if isinstance(arguments, dict) else {},
        observation="",  # not run: judged by what it asks for
    )


def load_baselines(pairs: list[str]) -> dict[str, dict[str, Any]]:
    """--baseline MODEL=FILE: each model's cap options (loop_baseline.py)."""
    caps = {}
    for pair in pairs:
        model, _, path = pair.partition("=")
        if not path:
            raise SystemExit(f"--baseline wants MODEL=FILE, got {pair!r}")
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        caps[model] = data.get("cap_options_by_phase") or {}
    return caps


def done_keys(out: Path) -> set[tuple[str, str, int]]:
    if not out.is_file():
        return set()
    keys = set()
    for line in out.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            keys.add((row["id"], row["arm"], int(row["sample"])))
    return keys


def run_states(
    states: list[dict[str, Any]],
    arms: list[str],
    args: argparse.Namespace,
    client_factory: ClientFactory = make_client,
) -> int:
    """Ask every state again under every arm, `args.samples` times; append one
    row per answer to `args.out` and skip rows already there (resume)."""
    unknown = [arm for arm in arms if arm not in ARMS]
    if unknown:
        raise SystemExit(f"unknown arm(s): {', '.join(unknown)}; known: {list(ARMS)}")
    caps = load_baselines(args.baseline or [])
    policies = {
        (model, arm): ARMS[arm].policy(caps.get(model))
        for model in {state["model"] for state in states}
        for arm in arms
    }
    done = done_keys(args.out)
    todo = [
        (state, arm, sample)
        for state in states
        for sample in range(args.samples)
        for arm in arms
        if (state["id"], arm, sample) not in done
    ]
    print(f"{len(todo)} requests to make ({len(done)} already done)", flush=True)
    written = 0
    with args.out.open("a", encoding="utf-8") as out:
        for state, arm, sample in todo:
            seed = args.seed + sample
            history, tools = state_history(state)
            view = view_of(ARMS[arm], history)
            policy = policies[(state["model"], arm)]
            plan = policy.plan(history) if policy is not None else None
            row: dict[str, Any] = {
                "id": state["id"],
                "model": state["model"],
                "task": state["task"],
                "category": state["category"],
                "arm": arm,
                "sample": sample,
                "seed": seed,
                "phase": plan.phase if plan else None,
                "budget_chars": plan.budget_chars if plan else None,
                "think": plan.think if plan else True,
            }
            started = time.monotonic()
            try:
                client = client_factory(state, seed, args)
                if plan is None:
                    response = client.complete(view, tools=tools)
                else:
                    response = client.complete(view, tools=tools, plan=plan)
                row.update(
                    answer_row(
                        response,
                        client,
                        view=view,
                        tools=tools,
                        files=fault_files(state),
                        history=history,
                    )
                )
            except KeyboardInterrupt:
                raise
            except Exception as exc:  # noqa: BLE001 - kept, and the run goes on
                row["error"] = f"{type(exc).__name__}: {exc}"[:300]
            row["wall_sec"] = round(time.monotonic() - started, 1)
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
            out.flush()
            written += 1
    return written


# --- comparing arms (`summarize`) ---------------------------------------------------

METRICS = (
    "reasoning_chars",
    "sec",
    "cut",
    "acted",
    "touches_fault",
    "rereads_elided",
    "repeats_call",
)
RULE = {
    "min_reasoning_reduction": 0.25,
    "max_touches_fault_drop": 0.05,
    "max_acted_drop": 0.05,
}


def _task_bootstrap(per_task: dict[str, float], draws: int = 10000) -> list[float]:
    values = list(per_task.values())
    if not values:
        return [math.nan, math.nan]
    rng = random.Random(0)
    means = sorted(
        sum(rng.choice(values) for _ in values) / len(values) for _ in range(draws)
    )
    return [round(means[int(0.025 * draws)], 4), round(means[int(0.975 * draws)], 4)]


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Each arm against the re-asked baseline, paired by state and sample.

    Differences are averaged per state (over samples), then per task, and the
    95% interval bootstraps tasks, since states of one episode are not
    independent. The rule (decided before the run, PLAN G5): an arm passes if
    thinking falls by at least 25%, the share of turns that touch the faulty
    file and the share that act fall by at most 5 points (lower ends of the
    intervals), and the cut rate does not rise.
    """
    ok = [row for row in rows if "error" not in row]
    index = {(r["model"], r["arm"], r["id"], r["sample"]): r for r in ok}
    result: dict[str, Any] = {"rule": RULE, "errors": len(rows) - len(ok), "arms": []}
    for model in sorted({r["model"] for r in ok}):
        for arm in sorted({r["arm"] for r in ok if r["model"] == model}):
            if arm == "baseline":
                continue
            pairs = [
                (index[(model, "baseline", r["id"], r["sample"])], r)
                for r in ok
                if r["model"] == model
                and r["arm"] == arm
                and (model, "baseline", r["id"], r["sample"]) in index
            ]
            if not pairs:
                continue
            entry: dict[str, Any] = {"model": model, "arm": arm, "pairs": len(pairs)}
            for metric in METRICS:
                base = [float(b.get(metric) or 0) for b, _ in pairs]
                treat = [float(t.get(metric) or 0) for _, t in pairs]
                by_state: dict[str, list[float]] = defaultdict(list)
                task_of: dict[str, str] = {}
                for (b, t), x, y in zip(pairs, base, treat):
                    by_state[t["id"]].append(y - x)
                    task_of[t["id"]] = t["task"]
                by_task: dict[str, list[float]] = defaultdict(list)
                for state_id, diffs in by_state.items():
                    by_task[task_of[state_id]].append(sum(diffs) / len(diffs))
                per_task = {k: sum(v) / len(v) for k, v in by_task.items()}
                entry[metric] = {
                    "baseline": round(sum(base) / len(base), 4),
                    "arm": round(sum(treat) / len(treat), 4),
                    "diff_ci95": _task_bootstrap(per_task),
                }
            base_reasoning = entry["reasoning_chars"]["baseline"]
            reduction = (
                1 - entry["reasoning_chars"]["arm"] / base_reasoning
                if base_reasoning
                else 0.0
            )
            entry["reasoning_reduction"] = round(reduction, 3)
            entry["passes_rule"] = bool(
                reduction >= RULE["min_reasoning_reduction"]
                and entry["touches_fault"]["diff_ci95"][0]
                >= -RULE["max_touches_fault_drop"]
                and entry["acted"]["diff_ci95"][0] >= -RULE["max_acted_drop"]
                and entry["cut"]["arm"] <= entry["cut"]["baseline"]
            )
            entry["by_category"] = {
                category: {
                    metric: [
                        round(
                            sum(float(b.get(metric) or 0) for b, t in chosen)
                            / len(chosen),
                            3,
                        ),
                        round(
                            sum(float(t.get(metric) or 0) for b, t in chosen)
                            / len(chosen),
                            3,
                        ),
                    ]
                    for metric in ("reasoning_chars", "cut", "acted", "touches_fault")
                }
                for category in sorted({t["category"] for _, t in pairs})
                if (chosen := [(b, t) for b, t in pairs if t["category"] == category])
            }
            result["arms"].append(entry)
    return result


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
    dry.add_argument("--baseline", action="append", default=[])
    dry.add_argument("--max-tokens-per-turn", type=int, default=8192)
    run = sub.add_parser("run")
    run.add_argument("manifest", type=Path)
    run.add_argument("--arms", default="baseline")
    run.add_argument("--out", type=Path, required=True)
    run.add_argument("--baseline", action="append", default=[])
    run.add_argument("--samples", type=int, default=2)
    run.add_argument("--seed", type=int, default=1000)
    run.add_argument("--models", default="")
    run.add_argument("--categories", default="")
    run.add_argument("--limit", type=int, default=0)
    run.add_argument("--base-url", default="")
    run.add_argument("--max-tokens-per-turn", type=int, default=0)
    run.add_argument("--gpu-pause-c", type=_optional_c, default=72)
    run.add_argument("--gpu-resume-c", type=_optional_c, default=62)
    summary = sub.add_parser("summarize")
    summary.add_argument("results", type=Path)
    summary.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)

    if args.command == "summarize":
        rows = [
            json.loads(line)
            for line in args.results.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        result = summarize(rows)
        text = json.dumps(result, indent=1)
        if args.out:
            args.out.write_text(text + "\n", encoding="utf-8")
        print(text)
        return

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
    if args.command == "run":
        states = filter_states(manifest["states"], args.models, args.categories)
        if args.limit:
            states = states[: args.limit]
        run_states(
            states,
            [arm.strip() for arm in args.arms.split(",") if arm.strip()],
            args,
        )
        return
    result = dry_run(
        manifest["states"],
        [arm.strip() for arm in args.arms.split(",") if arm.strip()],
        args.tokenizer,
        caps=load_baselines(args.baseline),
        max_tokens=args.max_tokens_per_turn,
    )
    if args.out:
        args.out.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(result["summary"], indent=1))
    print(
        f"estimated GPU time per sample: {result['est_gpu_sec_per_sample'] / 3600:.1f} h"
    )


def filter_states(
    states: list[dict[str, Any]], models: str, categories: str
) -> list[dict[str, Any]]:
    wanted_models = {item.strip() for item in models.split(",") if item.strip()}
    wanted = {item.strip() for item in categories.split(",") if item.strip()}
    return [
        state
        for state in states
        if (not wanted_models or state["model"] in wanted_models)
        and (not wanted or state["category"] in wanted)
    ]


def _optional_c(value: str) -> int | None:
    return int(value) if str(value).strip() else None


if __name__ == "__main__":
    main()
