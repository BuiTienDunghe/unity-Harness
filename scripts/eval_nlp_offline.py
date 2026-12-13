"""Offline NLP benchmark for Context Management and Tool-Loop Guard (0 GPU).

Evaluates both core NLP pillars on either real saved Leaf trajectories (e.g. P5
`trajectories/**/trajectory*.json`) or a built-in realistic multi-episode suite:

1. Context Management sweep across `W in (2, 4, 6)`:
   - Total prompt chars, peak context chars, % prompt reduction
   - Edit-Read Dependency Coverage (how often edits reference files still in window W)
   - Turn-by-turn context growth curves (Base vs Mask vs Mask+Prune Reasoning)
2. ToolLoopGuard Precision & Detection:
   - False positive rate on clean passing episodes
   - Loop detection count (`exact_repeat`, `stuck_test`) on failing/looping episodes
3. Token / Character Composition Breakdown (Reasoning vs Action vs Observation)

Usage:
    python scripts/eval_nlp_offline.py --demo --json-out docs/reports/nlp-offline-eval.json
    python scripts/eval_nlp_offline.py --trajectories <p5_trajs_dir> --json-out docs/reports/p5-nlp-offline.json
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parent.parent


def _load(name: str, rel: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, _ROOT / rel)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


cm = _load("nlp_ctx_mgr", "frognano/harness/leaf_unity/context_manager.py")
lg = _load("nlp_loop_guard", "frognano/harness/leaf_unity/loop_guard.py")


def build_demo_trajectories() -> list[dict[str, Any]]:
    """Three representative Unity multi-turn trajectories (clean, long, looping)."""
    trajs: list[dict[str, Any]] = []

    # Episode 1: Clean 10-turn passing episode (should trigger 0 loop false positives)
    m1: list[dict[str, Any]] = [
        {"role": "system", "content": "Unity coding agent system prompt." * 15},
        {"role": "user", "content": "Fix Player jump height bug."},
    ]
    clean_plan = [
        ("run_tests", {"mode": "PlayMode"}, "FAIL: JumpHeight expected 4.0 actual 2.1\n" + "stack\n" * 20),
        ("Glob", {"pattern": "Assets/**/*.cs"}, "Assets/Scripts/Player.cs\nAssets/Scripts/Jump.cs\n" * 10),
        ("Read", {"file_path": "/app/Assets/Scripts/Player.cs"}, "public class Player {\n" + "  // code\n" * 60),
        ("Read", {"file_path": "/app/Assets/Prefabs/Player.prefab"}, "--- !u!114\n" + "  m_JumpForce: 2.1\n" * 80),
        ("manage_prefabs", {"action": "modify_contents", "prefab_path": "Assets/Prefabs/Player.prefab"}, "OK updated m_JumpForce=4.0"),
        ("run_tests", {"mode": "PlayMode"}, "PASS: All 14/14 tests passed (0 failed)"),
    ]
    for i, (tool, targs, obs) in enumerate(clean_plan, 1):
        cid = f"c1_{i}"
        m1.append({
            "role": "assistant",
            "content": "",
            "reasoning_content": f"Step {i}: checking jump mechanics... " * 20,
            "tool_calls": [{"id": cid, "type": "function", "function": {"name": tool, "arguments": json.dumps(targs)}}],
        })
        m1.append({"role": "tool", "tool_call_id": cid, "content": obs})
    trajs.append({"instance_id": "demo-clean-pass", "resolved": True, "messages": m1})

    # Episode 2: Long 28-turn Unity debugging episode (prefab reads + edits + test runs)
    m2: list[dict[str, Any]] = [
        {"role": "system", "content": "Unity coding agent system prompt." * 15},
        {"role": "user", "content": "Fix RedRunner chest trigger range & coin spawn."},
    ]
    for t in range(1, 29):
        cid = f"c2_{t}"
        if t in (1, 9, 17, 24, 28):
            tool, targs = "run_tests", {"mode": "PlayMode"}
            obs = (
                "PASS: All 14/14 tests passed (0 failed)"
                if t == 28
                else f"FAIL turn {t}: ChestRange expected 2.0 actual 0.5\n" + "  at RedRunner.Chest.Open()\n" * 25
            )
        elif t in (5, 13, 21, 27):
            prev_f = f"/app/Assets/Scripts/Sys{t - 1}.cs"
            tool, targs = "Edit", {"file_path": prev_f}
            obs = f"Edited {prev_f} successfully.\n" + "diff line\n" * 18
        else:
            fpath = f"/app/Assets/Scripts/Sys{t}.cs" if t in (4, 12, 20, 26) else f"/app/Assets/Prefabs/Block{t}.prefab"
            tool, targs = "Read", {"file_path": fpath}
            obs = f"--- file {fpath}\n" + "  m_Property: 0.123456\n" * 150
        m2.append({
            "role": "assistant",
            "content": "",
            "reasoning_content": f"Turn {t}: inspecting serialized fields and gameplay loop... " * 28,
            "tool_calls": [{"id": cid, "type": "function", "function": {"name": tool, "arguments": json.dumps(targs)}}],
        })
        m2.append({"role": "tool", "tool_call_id": cid, "content": obs})
    trajs.append({"instance_id": "demo-long-28turn", "resolved": True, "messages": m2})

    # Episode 3: Failing episode with exact_repeat + stuck_test loops
    m3: list[dict[str, Any]] = [
        {"role": "system", "content": "Unity coding agent system prompt." * 15},
        {"role": "user", "content": "Fix saw obstacle collision."},
    ]
    loop_seq = [
        ("run_tests", {"mode": "PlayMode"}, "FAIL: SawKill expected dead=true actual false\n" + "trace\n" * 20),
        ("Read", {"file_path": "/app/Assets/Scripts/Saw.cs"}, "public class Saw {}\n" * 60),
        ("Read", {"file_path": "/app/Assets/Scripts/Saw.cs"}, "public class Saw {}\n" * 60),  # exact_repeat!
        ("Edit", {"file_path": "/app/Assets/Scripts/Saw.cs"}, "Edited Saw.cs"),
        ("run_tests", {"mode": "PlayMode"}, "FAIL: SawKill expected dead=true actual false\n" + "trace\n" * 20),
        ("Edit", {"file_path": "/app/Assets/Scripts/Saw.cs"}, "Edited Saw.cs again"),
        ("run_tests", {"mode": "PlayMode"}, "FAIL: SawKill expected dead=true actual false\n" + "trace\n" * 20),  # stuck_test!
    ]
    for i, (tool, targs, obs) in enumerate(loop_seq, 1):
        cid = f"c3_{i}"
        m3.append({
            "role": "assistant",
            "content": "",
            "reasoning_content": f"Wait, let me re-read Saw.cs again... " * 30,
            "tool_calls": [{"id": cid, "type": "function", "function": {"name": tool, "arguments": json.dumps(targs)}}],
        })
        m3.append({"role": "tool", "tool_call_id": cid, "content": obs})
    trajs.append({"instance_id": "demo-failing-loop", "resolved": False, "messages": m3})

    return trajs


def replay_loop_guard(trajectory: dict[str, Any]) -> dict[str, Any]:
    guard = lg.ToolLoopGuard(
        lg.LoopGuardConfig(enabled=True, repeat_threshold=2, stuck_test_threshold=3)
    )
    raw = list(trajectory.get("messages") or [])
    pending: dict[str, tuple[str, dict[str, Any]]] = {}
    for msg in raw:
        if msg.get("role") == "assistant":
            for call in msg.get("tool_calls") or ():
                fn = call.get("function") or {}
                cid = str(call.get("id") or "")
                cname = str(fn.get("name") or "tool")
                cargs = cm._parse_args(fn.get("arguments"))
                if cid:
                    pending[cid] = (cname, cargs)
        elif msg.get("role") == "tool":
            cid = str(msg.get("tool_call_id") or "")
            cname, cargs = pending.get(cid, ("tool", {}))
            guard.inspect(cname, cargs, str(msg.get("content") or ""))
    return guard.summary()


def composition_chars(messages: list[dict[str, Any]]) -> dict[str, int]:
    reasoning = action = obs = system_user = 0
    for msg in messages:
        role = msg.get("role")
        if role in ("system", "user"):
            system_user += len(str(msg.get("content") or ""))
        elif role == "assistant":
            reasoning += len(str(msg.get("reasoning_content") or msg.get("reasoning") or ""))
            action += len(str(msg.get("content") or ""))
            for call in msg.get("tool_calls") or ():
                fn = call.get("function") or {}
                action += len(str(fn.get("name") or "")) + len(str(fn.get("arguments") or ""))
        elif role == "tool":
            obs += len(str(msg.get("content") or ""))
    return {
        "system_user": system_user,
        "reasoning": reasoning,
        "action_tool": action,
        "observation": obs,
    }


def evaluate_suite(trajs: list[dict[str, Any]]) -> dict[str, Any]:
    # 1. Context window sweep (Base + W=2, 4, 6)
    window_rows: list[dict[str, Any]] = []
    configs: list[tuple[str, Any, int | None]] = [
        ("Base (no management)", cm.ContextManagerConfig(enabled=False), None),
        ("Mask Only (W=4)", cm.ContextManagerConfig(enabled=True, mask_window_turns=4, prune_old_reasoning=False), 4),
        ("Mask + Prune (W=2)", cm.ContextManagerConfig(enabled=True, mask_window_turns=2, prune_old_reasoning=True), 2),
        ("Mask + Prune (W=4)", cm.ContextManagerConfig(enabled=True, mask_window_turns=4, prune_old_reasoning=True), 4),
        ("Mask + Prune (W=6)", cm.ContextManagerConfig(enabled=True, mask_window_turns=6, prune_old_reasoning=True), 6),
    ]

    longest = max(trajs, key=lambda t: len(t.get("messages") or []))
    curves: dict[str, list[int]] = {}

    for label, cfg, w in configs:
        tot_before = tot_after = peak_after = 0
        cov_covered = cov_total = 0
        for tr in trajs:
            res = cm.simulate_trajectory_savings(tr, cfg)
            tot_before += res["total_chars_before"]
            tot_after += res["total_chars_after"]
            peak_after = max(peak_after, res["peak_chars_after"])
            if tr is longest:
                curves[label] = [pt["chars_after"] for pt in res["turn_history"]]
            if w is not None:
                cov = cm.analyze_edit_dependency_coverage(tr, mask_window_turns=w)
                cov_covered += cov["covered_edits"]
                cov_total += cov["covered_edits"] + cov["stale_edits"]
        red_pct = round((1.0 - tot_after / tot_before) * 100.0, 1) if tot_before else 0.0
        cov_pct = round((cov_covered / cov_total) * 100.0, 1) if cov_total > 0 else 100.0
        window_rows.append({
            "config": label,
            "window": w,
            "total_prompt_chars": tot_after,
            "peak_chars": peak_after,
            "reduction_pct": red_pct,
            "edit_read_coverage_pct": cov_pct,
        })

    # 2. Final-turn token composition on the longest episode (Base vs Mask+Prune W=4)
    base_comp = composition_chars(list(longest.get("messages") or []))
    mgr_w4 = cm.ContextManager(cm.ContextManagerConfig(enabled=True, mask_window_turns=4, prune_old_reasoning=True))
    managed_msgs = mgr_w4.transform(list(longest.get("messages") or []))
    managed_comp = composition_chars(managed_msgs)

    # 3. ToolLoopGuard precision/recall across suite
    clean_eps = [t for t in trajs if t.get("resolved") is True]
    fail_eps = [t for t in trajs if t.get("resolved") is False]
    clean_fp = sum(1 for t in clean_eps if replay_loop_guard(t)["tool_loops_detected"] > 0)
    fail_det = sum(1 for t in fail_eps if replay_loop_guard(t)["tool_loops_detected"] > 0)
    per_ep_loops = [
        {"instance_id": t.get("instance_id", "?"), "resolved": t.get("resolved"), **replay_loop_guard(t)}
        for t in trajs
    ]

    return {
        "n_trajectories": len(trajs),
        "longest_episode": longest.get("instance_id", "?"),
        "context_sweep": window_rows,
        "context_growth_curves": curves,
        "composition_longest": {"base": base_comp, "managed_w4": managed_comp},
        "loop_guard": {
            "clean_episodes": len(clean_eps),
            "clean_false_positives": clean_fp,
            "false_positive_rate_pct": round((clean_fp / len(clean_eps)) * 100.0, 1) if clean_eps else 0.0,
            "failing_episodes": len(fail_eps),
            "failing_loops_detected": fail_det,
            "per_episode": per_ep_loops,
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Offline NLP Evaluation (Context + Loop Guard)")
    parser.add_argument("--trajectories", type=Path, default=None)
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--json-out", type=Path, default=None)
    args = parser.parse_args()

    if args.demo or args.trajectories is None:
        trajs = build_demo_trajectories()
    else:
        trajs = [
            json.loads(p.read_text(encoding="utf-8"))
            for p in sorted(args.trajectories.rglob("trajectory*.json"))
        ]
    if not trajs:
        print("No trajectory JSON files found.", file=sys.stderr)
        return 1

    report = evaluate_suite(trajs)
    print(f"=== Offline NLP Evaluation ({report['n_trajectories']} trajectories) ===\n")
    print(f"{'Configuration':<24} | {'Total Prompt':>14} | {'Peak Chars':>10} | {'Reduction':>9} | {'Edit-Read Cov':>13}")
    print("-" * 82)
    for row in report["context_sweep"]:
        print(
            f"{row['config']:<24} | {row['total_prompt_chars']:>14,} | {row['peak_chars']:>10,} | "
            f"{row['reduction_pct']:>8.1f}% | {row['edit_read_coverage_pct']:>12.1f}%"
        )

    lg_res = report["loop_guard"]
    print(
        f"\nToolLoopGuard: clean FP = {lg_res['clean_false_positives']}/{lg_res['clean_episodes']} "
        f"({lg_res['false_positive_rate_pct']}%), failing loops caught = "
        f"{lg_res['failing_loops_detected']}/{lg_res['failing_episodes']}"
    )

    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"\nSaved JSON report to {args.json_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
