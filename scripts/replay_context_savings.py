"""Offline replay to measure NLP Context Management savings without GPU.

Usage:
    # Replay saved Leaf trajectory JSON files (e.g. from P5):
    python scripts/replay_context_savings.py --trajectories <dir_of_trajectory_jsons>

    # Or run a built-in 25-turn Unity debugging workload simulation:
    python scripts/replay_context_savings.py --demo
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parent.parent


def _load_context_manager() -> Any:
    spec = importlib.util.spec_from_file_location(
        "context_manager",
        _ROOT / "frognano" / "harness" / "leaf_unity" / "context_manager.py",
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["context_manager"] = mod
    spec.loader.exec_module(mod)
    return mod


def _synthetic_unity_trajectory(n_turns: int = 25) -> dict[str, Any]:
    """25-turn Unity RedRunner-like trace (prefab reads, C# edits, test runs)."""
    msgs: list[dict[str, Any]] = [
        {"role": "system", "content": "Unity coding agent system prompt." * 20},
        {"role": "user", "content": "Fix RedRunner jump height & chest range bugs."},
    ]
    for t in range(1, n_turns + 1):
        cid = f"call_{t}"
        if t in (1, 10, 18, 25):
            tool, args = "run_tests", {"mode": "PlayMode"}
            obs = f"FAIL turn {t}: JumpHeight expected 4.0 actual 2.1\n" + (
                "  at RedRunner.Characters.RedCharacter.Jump()\n" * 25
            )
        elif t % 4 == 0:
            tool, args = "Edit", {"file_path": f"/app/Assets/Scripts/Sys{t}.cs"}
            obs = f"Edited Sys{t}.cs successfully.\n" + ("context line\n" * 20)
        else:
            tool, args = "Read", {"file_path": f"/app/Assets/Prefabs/Block{t}.prefab"}
            obs = f"--- !u!114 &{t}00\n" + ("  m_Property: 0.123456\n" * 160)
        msgs.append(
            {
                "role": "assistant",
                "content": "",
                "reasoning_content": (
                    f"Turn {t}: analyzing physics and serialized prefab fields... " * 25
                ),
                "tool_calls": [
                    {
                        "id": cid,
                        "type": "function",
                        "function": {"name": tool, "arguments": json.dumps(args)},
                    }
                ],
            }
        )
        msgs.append({"role": "tool", "tool_call_id": cid, "content": obs})
    return {"instance_id": "synthetic-25-turn-unity", "messages": msgs}


def main() -> int:
    parser = argparse.ArgumentParser(description="Offline Context Management replay")
    parser.add_argument("--trajectories", type=Path, default=None)
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--window", type=int, default=4)
    args = parser.parse_args()

    cm = _load_context_manager()
    trajs: list[dict[str, Any]] = []
    if args.demo or args.trajectories is None:
        trajs.append(_synthetic_unity_trajectory(25))
    else:
        for path in sorted(args.trajectories.rglob("trajectory*.json")):
            trajs.append(json.loads(path.read_text(encoding="utf-8")))

    if not trajs:
        print("No trajectory JSON files found.")
        return 1

    configs = [
        ("Base (no masking)", cm.ContextManagerConfig(enabled=False)),
        (
            f"Mask Only (W={args.window})",
            cm.ContextManagerConfig(
                enabled=True,
                mask_window_turns=args.window,
                prune_old_reasoning=False,
            ),
        ),
        (
            f"Mask + Prune Reasoning (W={args.window})",
            cm.ContextManagerConfig(
                enabled=True,
                mask_window_turns=args.window,
                prune_old_reasoning=True,
            ),
        ),
    ]

    print(f"Replayed {len(trajs)} trajectory(ies):\n")
    print(
        f"{'Configuration':<40} | {'Total Prompt Chars':>18} | {'Peak Chars':>10} | {'Reduction':>9}"
    )
    print("-" * 86)
    for label, cfg in configs:
        tot_before = tot_after = peak_after = 0
        for tr in trajs:
            res = cm.simulate_trajectory_savings(tr, cfg)
            tot_before += res["total_chars_before"]
            tot_after += res["total_chars_after"]
            peak_after = max(peak_after, res["peak_chars_after"])
        red = (1.0 - tot_after / tot_before) * 100.0 if tot_before else 0.0
        print(f"{label:<40} | {tot_after:>18,} | {peak_after:>10,} | {red:>8.1f}%")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
