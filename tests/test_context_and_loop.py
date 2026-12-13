"""Unit tests for Phase 1 NLP modules: ContextManager and ToolLoopGuard.

Compatible with both `pytest` and `python -m unittest`.
"""

from __future__ import annotations

import copy
import importlib.util
import json
import sys
import unittest
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parent.parent


def _load_module(name: str, rel_path: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, _ROOT / rel_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


cm_mod = _load_module(
    "test_ctx_mgr_mod", "frognano/harness/leaf_unity/context_manager.py"
)
lg_mod = _load_module(
    "test_loop_guard_mod", "frognano/harness/leaf_unity/loop_guard.py"
)

ContextManager = cm_mod.ContextManager
ContextManagerConfig = cm_mod.ContextManagerConfig
simulate_trajectory_savings = cm_mod.simulate_trajectory_savings
analyze_edit_dependency_coverage = cm_mod.analyze_edit_dependency_coverage
ToolLoopGuard = lg_mod.ToolLoopGuard
LoopGuardConfig = lg_mod.LoopGuardConfig

eval_mod = _load_module("test_eval_nlp_mod", "scripts/eval_nlp_offline.py")
plot_mod = _load_module("test_plot_nlp_mod", "scripts/plot_nlp_report.py")


def _make_turn(
    turn_id: int,
    tool_name: str,
    args: dict[str, Any],
    obs_text: str,
    reasoning: str = "Thinking step by step...",
) -> list[dict[str, Any]]:
    call_id = f"call_{turn_id}"
    return [
        {
            "role": "assistant",
            "content": "",
            "reasoning_content": reasoning,
            "tool_calls": [
                {
                    "id": call_id,
                    "type": "function",
                    "function": {
                        "name": tool_name,
                        "arguments": json.dumps(args),
                    },
                }
            ],
        },
        {
            "role": "tool",
            "tool_call_id": call_id,
            "content": obs_text,
        },
    ]


class TestContextManager(unittest.TestCase):
    def _build_conversation(self, n_turns: int = 8) -> list[dict[str, Any]]:
        msgs: list[dict[str, Any]] = [
            {"role": "system", "content": "You are a Unity coding agent."},
            {"role": "user", "content": "Fix the jump height bug."},
        ]
        # Turn 1: run_tests fail (should be pinned if it's the latest run_tests)
        msgs.extend(
            _make_turn(
                1,
                "run_tests",
                {"mode": "PlayMode"},
                "FAIL: JumpHeight expected 4.0 actual 2.1\n" + ("stack line\n" * 40),
                reasoning="R1 " * 200,
            )
        )
        # Turn 2: Edit a C# script (tracked in working memory)
        msgs.extend(
            _make_turn(
                2,
                "Edit",
                {"file_path": "/app/Assets/Scripts/Player.cs"},
                "OK edited " + ("diff context\n" * 30),
                reasoning="R2 " * 200,
            )
        )
        # Turns 3..n: Read bulky Unity prefab/script files
        for t in range(3, n_turns + 1):
            msgs.extend(
                _make_turn(
                    t,
                    "Read",
                    {"file_path": f"/app/Assets/Prefabs/Obj{t}.prefab"},
                    f"YAML dump {t}\n" + ("  m_Field: 12345\n" * 80),
                    reasoning=f"R{t} " * 200,
                )
            )
        return msgs

    def test_disabled_returns_unchanged(self) -> None:
        msgs = self._build_conversation(6)
        mgr = ContextManager(ContextManagerConfig(enabled=False))
        out = mgr.transform(msgs)
        self.assertIs(out, msgs)
        self.assertEqual(mgr.summary()["masked_obs_count"], 0)
        self.assertEqual(mgr.summary()["masked_chars_saved"], 0)

    def test_sliding_window_masks_old_and_preserves_recent_and_pinned_test(
        self,
    ) -> None:
        msgs = self._build_conversation(8)
        original = copy.deepcopy(msgs)
        mgr = ContextManager(
            ContextManagerConfig(
                enabled=True,
                mask_window_turns=3,
                min_mask_chars=200,
                prune_old_reasoning=True,
                pin_latest_test=True,
                inject_working_memory=True,
            )
        )
        out = mgr.transform(msgs)

        # Must never mutate the original messages recorded in trajectory
        self.assertEqual(msgs, original)

        # System prompt stays strictly unchanged to preserve KV prefix cache!
        self.assertEqual(out[0]["content"], msgs[0]["content"])
        self.assertNotIn("[WORKING MEMORY", out[0]["content"])

        # Working Memory note is appended at the tail instead
        self.assertIn("[WORKING MEMORY", out[-1]["content"])
        self.assertIn("/app/Assets/Scripts/Player.cs", out[-1]["content"])

        # Turn 1 run_tests is pinned -> NOT masked
        turn1_tool = out[3]
        self.assertIn("FAIL: JumpHeight", turn1_tool["content"])
        self.assertNotIn("masked to save context", turn1_tool["content"])

        # Turn 2..5 (older than window 3) non-test bulky outputs ARE masked
        turn2_tool = out[5]
        self.assertIn("masked to save context", turn2_tool["content"])
        self.assertIn("Edit(/app/Assets/Scripts/Player.cs)", turn2_tool["content"])

        # Turn 2 assistant reasoning was pruned
        turn2_assistant = out[4]
        self.assertNotIn("reasoning_content", turn2_assistant)

        # Turns 6..8 (inside window of 3) stay completely intact with reasoning
        last_assistant = out[-2]
        last_tool = out[-1]
        self.assertIn("reasoning_content", last_assistant)
        self.assertIn("YAML dump 8", last_tool["content"])

        stats = mgr.summary()
        self.assertGreater(stats["masked_obs_count"], 0)
        self.assertGreater(stats["masked_chars_saved"], 3000)
        self.assertGreater(stats["reasoning_chars_pruned"], 2000)
        self.assertGreater(stats["prompt_char_reduction_ratio"], 0.3)

    def test_simulate_trajectory_savings_offline(self) -> None:
        msgs = self._build_conversation(10)
        traj = {"messages": msgs}
        summary = simulate_trajectory_savings(
            traj,
            ContextManagerConfig(
                enabled=True, mask_window_turns=3, prune_old_reasoning=True
            ),
        )
        self.assertEqual(summary["calls"], 10)
        self.assertLess(summary["peak_chars_after"], summary["peak_chars_before"])
        self.assertGreater(summary["prompt_char_reduction_ratio"], 0.30)

    def test_working_memory_disabled_omits_header(self) -> None:
        msgs = self._build_conversation(8)
        mgr = ContextManager(
            ContextManagerConfig(
                enabled=True,
                mask_window_turns=3,
                inject_working_memory=False,
            )
        )
        out = mgr.transform(msgs)
        self.assertNotIn("[WORKING MEMORY", out[0]["content"])
        self.assertNotIn("[WORKING MEMORY", out[-1]["content"])

    def test_empty_and_short_conversations_are_safe(self) -> None:
        mgr = ContextManager(ContextManagerConfig(enabled=True, mask_window_turns=4))
        msgs = [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "usr"},
        ]
        out = mgr.transform(msgs)
        self.assertEqual(out, msgs)
        self.assertEqual(mgr.summary()["masked_obs_count"], 0)


class TestToolLoopGuard(unittest.TestCase):
    def test_exact_repeat_triggers_on_threshold(self) -> None:
        guard = ToolLoopGuard(LoopGuardConfig(enabled=True, repeat_threshold=2))
        obs1 = guard.inspect("Read", {"file_path": "a.cs"}, "line 1\nline 2")
        self.assertNotIn("LOOP GUARD", obs1)

        obs2 = guard.inspect("Read", {"file_path": "a.cs"}, "line 1\nline 2")
        self.assertIn("[LOOP GUARD: exact_repeat]", obs2)
        self.assertEqual(guard.summary()["exact_repeat_count"], 1)

        # Different target resets streak
        obs3 = guard.inspect("Read", {"file_path": "b.cs"}, "other content")
        self.assertNotIn("LOOP GUARD", obs3)

    def test_stuck_test_triggers_across_intermediate_edits(self) -> None:
        guard = ToolLoopGuard(
            LoopGuardConfig(enabled=True, repeat_threshold=3, stuck_test_threshold=3)
        )
        fail_msg = "FAIL: ChestRange expected 2.0 actual 0.5\n[45 turns left]"
        out1 = guard.inspect("run_tests", {"mode": "PlayMode"}, fail_msg)
        self.assertNotIn("stuck_test", out1)

        # Agent makes an edit that didn't fix the root cause
        guard.inspect("Edit", {"file_path": "Chest.cs"}, "OK edited")
        out2 = guard.inspect(
            "run_tests",
            {"mode": "PlayMode"},
            "FAIL: ChestRange expected 2.0 actual 0.5\n[43 turns left]",
        )
        self.assertNotIn("stuck_test", out2)

        guard.inspect("Edit", {"file_path": "Chest.cs"}, "OK edited 2")
        out3 = guard.inspect(
            "run_tests",
            {"mode": "PlayMode"},
            "FAIL: ChestRange expected 2.0 actual 0.5\n[41 turns left]",
        )
        self.assertIn("[LOOP GUARD: stuck_test]", out3)
        self.assertEqual(guard.summary()["stuck_test_count"], 1)

        # Passing test resets streak
        out_pass = guard.inspect("run_tests", {"mode": "PlayMode"}, "PASS: 14/14 passed")
        self.assertNotIn("LOOP GUARD", out_pass)


class TestOfflineEvalAndPlots(unittest.TestCase):
    def test_edit_dependency_coverage_and_offline_suite(self) -> None:
        trajs = eval_mod.build_demo_trajectories()
        rep = eval_mod.evaluate_suite(trajs)
        self.assertEqual(rep["n_trajectories"], 3)
        # Clean passing episodes must have 0% false positives
        self.assertEqual(rep["loop_guard"]["false_positive_rate_pct"], 0.0)
        # Failing looping episode must be caught
        self.assertEqual(rep["loop_guard"]["failing_loops_detected"], 1)

        # Verify SVG renderers produce valid vector charts
        svg1 = plot_mod.render_context_growth(rep["context_growth_curves"], "Test")
        svg2 = plot_mod.render_token_breakdown(rep["composition_longest"])
        svg3 = plot_mod.render_window_tradeoff(rep["context_sweep"])
        for svg in (svg1, svg2, svg3):
            self.assertTrue(svg.startswith("<svg "))
            self.assertIn("</svg>", svg)

    def test_edit_dependency_coverage_stale_detection(self) -> None:
        msgs: list[dict[str, Any]] = [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "usr"},
        ]
        msgs.extend(_make_turn(1, "Read", {"file_path": "A.cs"}, "code"))
        for t in range(2, 7):
            msgs.extend(_make_turn(t, "Read", {"file_path": f"Other{t}.cs"}, "code"))
        msgs.extend(_make_turn(7, "Edit", {"file_path": "A.cs"}, "ok"))
        cov_w4 = analyze_edit_dependency_coverage({"messages": msgs}, mask_window_turns=4)
        cov_w6 = analyze_edit_dependency_coverage({"messages": msgs}, mask_window_turns=6)
        self.assertEqual(cov_w4["stale_edits"], 1)
        self.assertEqual(cov_w4["edit_read_coverage"], 0.0)
        self.assertEqual(cov_w6["covered_edits"], 1)
        self.assertEqual(cov_w6["edit_read_coverage"], 1.0)


if __name__ == "__main__":
    unittest.main()
