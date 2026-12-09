"""Baseline of a finished run for loop control (G0): where the thinking goes.

usage:
  python scripts/loop_baseline.py RUN_DIR [--tokenizer ID|chars] [--time-first N]
                                  [--out FILE]

RUN_DIR is one model's run folder (results.jsonl, summary.json, trajectories/),
for example phase0/runs/p5-2026-12-07/qwen3.5-4b/redrunner-unity-128k.

Reports, per run:
- whether the model was shown its earlier reasoning: the prompt is rebuilt from
  the trajectory with and without it and compared with the context size the
  server reported (`past_reasoning`);
- reasoning tokens per turn (percentiles of turns that were not cut, so the
  P99 cap rule of loop control can be read off), the share of output in turns
  cut at max_tokens_per_turn, and P(cut | reasoning >= x);
- reasoning by the phase the turn followed (turn_state.phase_after);
- stall signals (turn_state.history_metrics);
- cut-offs per 1 000 turns by quartile of the context the model saw;
- a fit of each episode's model seconds:
      llm_sec ~ a * out + g * sum(out_t * ctx_t / 1000) + b * prompt
  giving decode speed as a function of context and the split of model time
  into prefill, thinking and acting. P5 kept only episode totals, so this is
  an estimate; the request log (OllamaChatClient.requests) measures it.

--tokenizer defaults to the run's own counter (summary.json token_counter);
`chars` counts 4 characters as a token (tests). Tokenizers are loaded from the
local Hugging Face cache only. --time-first N fits time on the first N episodes
of results.jsonl only (P5 Spark: the first 9 ran on the PC GPU).
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from frognano.harness.leaf_unity.turn_state import (  # noqa: E402
    PHASES,
    history_metrics,
    parse_history,
    phase_after,
)

MESSAGE_OVERHEAD = 12  # role markers and separators per turn, roughly
CUT_EXIT = "max_tokens_per_turn"
REACH_THRESHOLDS = (1000, 2000, 3000, 4000, 5000, 6000, 7000)


def make_counter(spec: str) -> Callable[[str], int]:
    if spec == "chars":
        return lambda text: math.ceil(len(text or "") / 4)
    from transformers import AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(spec, local_files_only=True)
    return lambda text: (
        len(tokenizer.encode(text, add_special_tokens=False)) if text else 0
    )


def load_episodes(run_dir: Path) -> list[dict[str, Any]]:
    """The latest attempt of every (task, seed), in results.jsonl order."""
    rows = [
        json.loads(line)
        for line in (run_dir / "results.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    latest: dict[tuple[str, int], dict[str, Any]] = {}
    first: dict[tuple[str, int], int] = {}
    for position, row in enumerate(rows):
        key = (str(row["instance_id"]), int(row["seed"]))
        latest[key] = row
        first.setdefault(key, position)
    episodes = []
    for key in sorted(latest, key=first.__getitem__):
        row = latest[key]
        path = Path(str(row.get("trajectory") or ""))
        if not path.is_file():
            path = run_dir / "trajectories" / key[0] / f"trajectory_seed-{key[1]}.json"
        episodes.append({"row": row, "trajectory": json.loads(path.read_text("utf-8"))})
    return episodes


def turn_rows(trajectory: dict[str, Any], count: Callable[[str], int]) -> dict:
    """Token counts per turn and the context sizes before each turn."""
    messages = trajectory.get("messages") or []
    turns = parse_history(messages)
    base = sum(
        count(str(m.get("content") or ""))
        for m in messages
        if m.get("role") in ("system", "user")
    ) + count(json.dumps(trajectory.get("tools") or [], ensure_ascii=False))
    cut_exit = trajectory.get("exit_reason") == CUT_EXIT
    rows = []
    seen_with = seen_without = base
    for turn in turns:
        reasoning = count(turn.reasoning)
        acting = count(turn.content) + sum(
            count(call.name + call.raw_arguments) for call in turn.calls
        )
        observed = sum(count(call.observation or "") for call in turn.calls)
        rows.append(
            {
                "reasoning": reasoning,
                "reasoning_chars": len(turn.reasoning),
                "acting": acting,
                "observed": observed,
                "ctx_with": seen_with,
                "ctx_without": seen_without,
                "cut": cut_exit and turn is turns[-1] and not turn.calls,
                "phase": phase_after(turns[turn.index - 1] if turn.index else None),
            }
        )
        seen_without += acting + observed + MESSAGE_OVERHEAD
        seen_with += reasoning + acting + observed + MESSAGE_OVERHEAD
    return {
        "turns": turns,
        "rows": rows,
        "final_with": seen_with,
        "final_without_past": seen_without + (rows[-1]["reasoning"] if rows else 0),
    }


def percentiles(values: list[float], points=(50, 90, 95, 99)) -> dict[str, float]:
    if not values:
        return {}
    return {f"p{p}": round(float(np.percentile(values, p)), 1) for p in points}


def analyse(
    run_dir: Path, counter_spec: str | None = None, time_first: int | None = None
) -> dict[str, Any]:
    summary = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
    spec = counter_spec or str(summary.get("token_counter") or "chars").split(":")[-1]
    count = make_counter(spec)
    episodes = load_episodes(run_dir)
    for episode in episodes:
        episode.update(turn_rows(episode["trajectory"], count))

    # 1. Was the model shown its earlier reasoning?
    ratios_with, ratios_without = [], []
    for episode in episodes:
        reported = episode["trajectory"].get("context_tokens")
        if isinstance(reported, int) and reported > 0:
            ratios_with.append(reported / episode["final_with"])
            ratios_without.append(reported / episode["final_without_past"])
    with_ratio = float(np.median(ratios_with)) if ratios_with else math.nan
    without_ratio = float(np.median(ratios_without)) if ratios_without else math.nan
    retained = abs(with_ratio - 1) < abs(without_ratio - 1)
    seen_key = "ctx_with" if retained else "ctx_without"

    rows = [row for episode in episodes for row in episode["rows"]]
    normal = [row for row in rows if not row["cut"]]
    cuts = [row for row in rows if row["cut"]]
    out_total = sum(row["reasoning"] + row["acting"] for row in rows) or 1

    # 2. Reasoning per turn and the point of no return.
    reach = {}
    for threshold in REACH_THRESHOLDS:
        reached = [row for row in rows if row["reasoning"] >= threshold]
        if reached:
            reach[str(threshold)] = f"{sum(r['cut'] for r in reached)}/{len(reached)}"
    chars_normal = [
        len(turn.reasoning)
        for episode in episodes
        for turn, row in zip(episode["turns"], episode["rows"])
        if not row["cut"]
    ]

    # 3. Reasoning by phase.
    phases = {}
    reasoning_total = sum(row["reasoning"] for row in normal) or 1
    for phase in PHASES:
        values = [row["reasoning"] for row in normal if row["phase"] == phase]
        if values:
            phases[phase] = {
                "turns": len(values),
                "median": float(np.median(values)),
                "mean": round(float(np.mean(values)), 1),
                "share_of_reasoning": round(sum(values) / reasoning_total, 3),
            }

    # 4. Stall signals.
    stalls = [history_metrics(episode["turns"]) for episode in episodes]
    stall_totals = {
        key: sum(item[key] for item in stalls)
        for key in ("test_runs", "wasted_test_runs", "duplicate_calls", "edit_turns")
    }

    # 5. Cut-offs by quartile of the context seen.
    seen = [row[seen_key] for row in rows]
    edges = np.percentile(seen, [0, 25, 50, 75, 100]) if seen else []
    quartiles = []
    for index in range(len(edges) - 1):
        low, high = edges[index], edges[index + 1]
        chosen = [
            row
            for row in rows
            if (row[seen_key] > low or index == 0) and row[seen_key] <= high
        ]
        quartiles.append(
            {
                "ctx": [int(low), int(high)],
                "turns": len(chosen),
                "cuts": sum(row["cut"] for row in chosen),
                "cuts_per_1000": round(
                    1000 * sum(row["cut"] for row in chosen) / max(len(chosen), 1), 1
                ),
                "median_reasoning": float(
                    np.median([r["reasoning"] for r in chosen if not r["cut"]] or [0])
                ),
            }
        )

    return {
        "run_dir": str(run_dir),
        "token_counter": spec,
        "episodes": len(episodes),
        "clean_success": sum(
            bool((e["trajectory"].get("unity_grade") or {}).get("clean_success"))
            for e in episodes
        ),
        "turns": len(rows),
        "cut_turns": len(cuts),
        "past_reasoning": {
            "reported_over_estimate_with": round(with_ratio, 3),
            "reported_over_estimate_without": round(without_ratio, 3),
            "verdict": "shown" if retained else "not_shown",
        },
        "reasoning_tokens_normal_turns": percentiles(
            [row["reasoning"] for row in normal]
        ),
        "reasoning_chars_normal_turns": percentiles(chars_normal),
        "share_of_output_reasoning": round(
            sum(row["reasoning"] for row in rows) / out_total, 3
        ),
        "share_of_output_in_cut_turns": round(
            sum(row["reasoning"] + row["acting"] for row in cuts) / out_total, 3
        ),
        "cut_given_reasoning_at_least": reach,
        "reasoning_by_phase": phases,
        "cap_options_by_phase": cap_options(rows, out_total),
        "stall_signals": stall_totals,
        "cuts_by_seen_context_quartile": quartiles,
        "time": fit_time(episodes, seen_key, time_first),
    }


def cap_options(rows: list[dict[str, Any]], out_total: int) -> dict[str, Any]:
    """Thinking caps per phase at quantiles of that phase's normal turns.

    For each cap (in characters, the unit of the client's budget): the share of
    all output tokens above it (a turn capped at c of its n characters keeps
    c/n of its reasoning tokens; same actions assumed, so an upper bound), and
    how many normal and cut turns it would stop.
    """
    options: dict[str, Any] = {}
    for phase in PHASES:
        in_phase = [row for row in rows if row["phase"] == phase]
        normal = [row["reasoning_chars"] for row in in_phase if not row["cut"]]
        if len(normal) < 5:
            continue
        caps = {}
        for point in (90, 95, 99):
            cap = float(np.percentile(normal, point))
            if cap <= 0:
                continue
            over = [row for row in in_phase if row["reasoning_chars"] > cap]
            saved = sum(
                row["reasoning"] * (1 - cap / row["reasoning_chars"]) for row in over
            )
            caps[f"p{point}"] = {
                "cap_chars": int(cap),
                "saved_share_of_output": round(saved / out_total, 3),
                "normal_turns_stopped": sum(not row["cut"] for row in over),
                "cut_turns_stopped": sum(row["cut"] for row in over),
            }
        options[phase] = {"turns": len(in_phase), "caps": caps}
    return options


def fit_time(
    episodes: list[dict[str, Any]], seen_key: str, time_first: int | None
) -> dict[str, Any]:
    chosen = [
        e
        for e in episodes[: time_first or None]
        if isinstance((e["row"].get("timings") or {}).get("llm_sec"), (int, float))
    ]
    if len(chosen) < 4:
        return {"episodes": len(chosen), "note": "too few episodes to fit"}
    features, seconds = [], []
    for episode in chosen:
        rows = episode["rows"]
        out = sum(r["reasoning"] + r["acting"] for r in rows)
        weighted = sum((r["reasoning"] + r["acting"]) * r[seen_key] for r in rows)
        prompt = sum(r[seen_key] for r in rows)
        features.append([out, weighted / 1000, prompt])
        seconds.append(float(episode["row"]["timings"]["llm_sec"]))
    x, y = np.array(features, float), np.array(seconds, float)
    coef, *_ = np.linalg.lstsq(x, y, rcond=None)
    a, g, b = (float(c) for c in coef)
    residual = y - x @ coef
    r2 = 1 - float((residual**2).sum()) / float(((y - y.mean()) ** 2).sum())
    think = act = 0.0
    for episode in chosen:
        for row in episode["rows"]:
            per_token = a + g * row[seen_key] / 1000
            think += row["reasoning"] * per_token
            act += row["acting"] * per_token
    prefill = b * float(x[:, 2].sum())
    total = think + act + prefill or 1.0
    speed = {
        f"{k}k": round(1 / (a + g * k), 1) if a + g * k > 0 else None
        for k in (1, 13, 54, 100)
    }
    return {
        "episodes": len(chosen),
        "r2": round(r2, 3),
        "ms_per_token_at_0": round(a * 1000, 3),
        "extra_ms_per_token_per_1k_context": round(g * 1000, 4),
        "ms_per_1k_prompt_tokens": round(b * 1e6, 2),
        "decode_tok_per_s_at": speed,
        "mean_llm_sec": round(float(y.mean()), 1),
        "split": {
            "prefill": round(prefill / total, 3),
            "decode_thinking": round(think / total, 3),
            "decode_acting": round(act / total, 3),
        },
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("run_dir", type=Path)
    parser.add_argument("--tokenizer", default=None)
    parser.add_argument("--time-first", type=int, default=None)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)
    result = analyse(args.run_dir, args.tokenizer, args.time_first)
    text = json.dumps(result, indent=1, ensure_ascii=False)
    if args.out:
        args.out.write_text(text + "\n", encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
