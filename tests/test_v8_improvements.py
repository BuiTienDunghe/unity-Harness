"""Unit tests for v8-clean harness improvements (Phases 1-4).

Verifies:
1. Phase 1: Coin Arena / Docker-verified first-attempt grading fix in runner._keep_first_attempt.
2. Phase 2: Warm-Reset AssetsSnapshot byte-exact restore + Rounds.charge_warm_reset timing.
3. Phase 2: Targeted Probes in HarmfulEdits (fast-reject skips full-suite runs when failing tests do not improve).
4. Phase 3: NoteBudget priority-tier filtering (Tier 1 hard > Tier 2 exec > Tier 3 advisory).
5. Phase 3: Multi-file safe RefutedEdits (1-turn grace window for coupled edits + revert on 2nd unchanged run).
6. Phase 3: Semantic Diff Gate in IdleWatch (no reckless guess prompt) & PASS_NOTE_SEMANTIC_GATE.
7. Phase 4: configs/v8-clean.yaml parses cleanly with LoopController (context_view + thinking_policy) active.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from frognano.config import load_config
from frognano.harness.leaf_unity import edit_guidance, fresh_attempt
from frognano.harness.leaf_unity.harmful_edits import HarmfulEdits
from frognano.harness.leaf_unity.idle_note import EVERY, IdleWatch
from frognano.harness.leaf_unity.loop_control import LoopController
from frognano.harness.leaf_unity.note_budget import NoteBudget
from frognano.harness.leaf_unity.refuted_edits import RefutedEdits
from frognano.harness.leaf_unity.warm_reset import AssetsSnapshot
from frognano.runner import _keep_first_attempt


class TestV8Improvements(unittest.TestCase):
    def test_phase1_keep_first_attempt_grades_non_unity_verified(self) -> None:
        """Coin Arena (unity_verified=False) first attempts must be graded via environment.compute_reward()."""
        with tempfile.TemporaryDirectory() as tmp:
            task_dir = Path(tmp)
            env = MagicMock()
            env.compute_reward.return_value = (1.0, "All tests passed")
            ext = MagicMock()
            rounds = fresh_attempt.Rounds(enabled=True, max_extra=2, warm_reset=True)
            rounds.started = 1
            rounds.records.append({"attempt": 1, "decision": fresh_attempt.SECOND})
            traj: dict = {"messages": [], "n_steps": 5}

            _keep_first_attempt(
                config=MagicMock(),
                task={"instance_id": "ex-ca-09"},
                seed=42,
                runtime=MagicMock(),
                extension=ext,
                trajectory=traj,
                task_dir=task_dir,
                fresh=rounds,
                unity_verified=False,
                environment=env,
                keep_open=True,
            )

            env.compute_reward.assert_called_once()
            self.assertEqual(traj["reward"], 1.0)
            self.assertEqual(rounds.records[-1]["reward"], 1.0)
            ext.close.assert_not_called()  # kept open for warm_reset
            saved = json.loads((task_dir / "trajectory_seed-42.attempt1.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["reward"], 1.0)

    def test_phase2_warm_reset_snapshot_restore_and_budget(self) -> None:
        """AssetsSnapshot restores modified/deleted files, removes created files, and ignores Assets/Tests."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Assets" / "Scripts").mkdir(parents=True)
            (root / "Assets" / "Tests").mkdir(parents=True)
            player = root / "Assets" / "Scripts" / "Player.cs"
            coin = root / "Assets" / "Scripts" / "Coin.cs"
            test_file = root / "Assets" / "Tests" / "PlayTests.cs"
            player.write_text("int speed = 5;\n", encoding="utf-8")
            coin.write_text("int value = 1;\n", encoding="utf-8")
            test_file.write_text("// test\n", encoding="utf-8")

            snap = AssetsSnapshot(root)
            self.assertTrue(snap.capture())
            self.assertIn("Assets/Scripts/Player.cs", snap.files)
            self.assertNotIn("Assets/Tests/PlayTests.cs", snap.files)

            # Agent modifies Player.cs, deletes Coin.cs, creates Junk.cs
            player.write_text("int speed = 999;\n", encoding="utf-8")
            coin.unlink()
            junk = root / "Assets" / "Scripts" / "Junk.cs"
            junk.write_text("// junk\n", encoding="utf-8")

            stats = snap.restore()
            self.assertTrue(stats["ok"])
            self.assertEqual(stats["restored"], 1)
            self.assertEqual(stats["recreated"], 1)
            self.assertEqual(stats["removed"], 1)
            self.assertTrue(stats["cs_changed"])
            self.assertEqual(player.read_text(encoding="utf-8"), "int speed = 5;\n")
            self.assertEqual(coin.read_text(encoding="utf-8"), "int value = 1;\n")
            self.assertFalse(junk.exists())

            # Warm reset charges only actual seconds instead of 150s
            rounds = fresh_attempt.Rounds(enabled=True, max_extra=3, restart_sec=0.0, warm_reset=True)
            rounds.charge_warm_reset(12.5)
            self.assertEqual(rounds.warm_resets, 1)
            self.assertAlmostEqual(rounds.spent_sec, 12.5)

    def test_phase2_targeted_probes_fast_reject(self) -> None:
        """With targeted=True, HarmfulEdits runs failing test_names first and skips full run on non-improvement."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Assets").mkdir()
            f1 = root / "Assets" / "A.cs"
            f2 = root / "Assets" / "B.cs"
            f1.write_text("orig A\n", encoding="utf-8")
            f2.write_text("orig B\n", encoding="utf-8")

            calls: list[tuple[str, list[str] | None]] = []

            def fake_probe(mode: str, stop_at: float, *, test_names: list[str] | None = None):
                calls.append((mode, test_names))
                # Reverting A.cs does NOT fix FailTest1 -> targeted fast-reject!
                return [("FailTest1", "still fails")]

            harmful = HarmfulEdits(root, fake_probe, lambda *a, **kw: None, targeted=True)
            # First run sets origin
            harmful.after_run("PlayMode", [("FailTest1", "orig"), ("FailTest2", "orig")])
            # Agent changes both A.cs and B.cs; now only FailTest1 fails
            f1.write_text("mod A\n", encoding="utf-8")
            f2.write_text("mod B\n", encoding="utf-8")
            note = harmful.after_run("PlayMode", [("FailTest1", "still fails")])

            self.assertEqual(note, "")
            # Targeted probe was called with test_names=["FailTest1"], and NO full-suite probe followed!
            self.assertTrue(len(calls) >= 1)
            self.assertTrue(all(tn == ["FailTest1"] for _, tn in calls))
            self.assertGreaterEqual(harmful.stats["targeted_fast_rejects"], 1)

    def test_phase3_note_budget_prioritizes_hard_evidence(self) -> None:
        """NoteBudget keeps Tier 1 hard evidence over Tier 2/3 advisory notes."""
        budget = NoteBudget(max_notes=2)
        notes = budget.select(
            [
                ("consistency", "static peer warning"),
                ("line_runs", "line 42 never ran"),
                ("console_frames", "NullReferenceException at Player.cs:10"),
                ("undo_harmful", "reverted harmful file"),
                ("compensation", "gravity outlier"),
            ]
        )
        self.assertEqual(len(notes), 2)
        self.assertIn("NullReferenceException at Player.cs:10", notes)
        self.assertIn("reverted harmful file", notes)
        self.assertEqual(budget.dropped, 3)
        self.assertEqual(budget.dropped_sources["consistency"], 1)

    def test_phase3_multi_file_safe_grace_window(self) -> None:
        """With multi_file_safe=True, editing file 1 without immediate test change is kept for 1 turn."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Assets").mkdir()
            f1 = root / "Assets" / "Coin.prefab"
            f2 = root / "Assets" / "Coin.cs"
            f1.write_text("m_IsTrigger: 0\n", encoding="utf-8")
            f2.write_text("score += 0;\n", encoding="utf-8")

            refuted = RefutedEdits(root, lambda *a: False, lambda *a, **kw: None, multi_file_safe=True)
            # Baseline run
            refuted.after_run("PlayMode", [("CoinTest", "expected 1 actual 0")])
            # Agent edits File 1 (Coin.prefab) first; CoinTest still fails because Coin.cs isn't fixed yet
            f1.write_text("m_IsTrigger: 1\n", encoding="utf-8")
            note1 = refuted.after_run("PlayMode", [("CoinTest", "expected 1 actual 0")])
            # File 1 MUST be kept (not deleted!) on the first unchanged run
            self.assertEqual(f1.read_text(encoding="utf-8"), "m_IsTrigger: 1\n")
            self.assertIn("kept for one more run", note1)
            self.assertEqual(refuted.stats["grace_kept"], 1)

            # Now agent edits File 2 (Coin.cs) and CoinTest passes!
            f2.write_text("score += 1;\n", encoding="utf-8")
            note2 = refuted.after_run("PlayMode", [])
            self.assertEqual(note2, "")
            self.assertEqual(f1.read_text(encoding="utf-8"), "m_IsTrigger: 1\n")
            self.assertEqual(f2.read_text(encoding="utf-8"), "score += 1;\n")

    def test_phase3_semantic_diff_gate_removes_reckless_guess(self) -> None:
        """semantic_diff_gate replaces guess-prompting in IdleWatch and activates PASS_NOTE_SEMANTIC_GATE."""
        watch = IdleWatch(lambda: None, semantic_diff_gate=True)
        out = None
        for _ in range(EVERY):
            out = watch.record("Read", {"file_path": "Assets/Scripts/A.cs"}, "ok")
        self.assertIsNotNone(out)
        assert out is not None
        self.assertNotIn("wrong guess costs one run", out)
        self.assertIn("root-cause hypothesis", out)
        self.assertIn("not a workaround", edit_guidance.PASS_NOTE_SEMANTIC_GATE)

    def test_phase4_v8_clean_config_loads_with_loop_controller(self) -> None:
        """configs/v8-clean.yaml loads cleanly and instantiates both ContextView and ThinkingPolicy."""
        cfg = load_config(Path("configs/v8-clean.yaml"))
        self.assertTrue(cfg.unity.fresh_attempt_warm_reset)
        self.assertTrue(cfg.unity.targeted_probes)
        self.assertEqual(cfg.unity.note_budget, 2)
        self.assertTrue(cfg.unity.multi_file_safe)
        self.assertTrue(cfg.unity.semantic_diff_gate)
        self.assertFalse(cfg.unity.audit_cards)
        self.assertFalse(cfg.unity.compensation_note)
        self.assertFalse(cfg.unity.special_values)

        controller = LoopController.from_config(cfg.loop)
        self.assertIsNotNone(controller)
        assert controller is not None
        self.assertIsNotNone(controller.view)
        self.assertIsNotNone(controller.policy)

    def test_local_host_runtime_sandboxed_tools(self) -> None:
        """LocalHostRuntime executes Read/Write/Edit/Glob inside workspace and blocks escapes."""
        from frognano.runtimes.local import LocalHostRuntime

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "proj"
            (ws / "Assets" / "Scripts").mkdir(parents=True)
            rt = LocalHostRuntime(
                {
                    "instance_id": "ex-rr-test",
                    "repo_path": "/app",
                    "instruction": "Fix bug",
                    "docker_volumes": [f"{ws / 'Assets'}:/app/Assets"],
                },
                run_id="t1",
            )
            try:
                out = rt._run_tool("Write", {"file_path": "/app/Assets/Scripts/A.cs", "content": "int x = 1;\n"})
                self.assertIn("Wrote", out)
                out = rt._run_tool("Edit", {"file_path": "Assets/Scripts/A.cs", "old_string": "1", "new_string": "2"})
                self.assertIn("Edited", out)
                out = rt._run_tool("Read", {"file_path": "/app/Assets/Scripts/A.cs"})
                self.assertIn("int x = 2;", out)
                # Escape attempt MUST be blocked
                esc = rt._run_tool("Read", {"file_path": "../../Windows/win.ini"})
                self.assertIn("PermissionError", esc)
                # Dangerous bash MUST be blocked
                bad = rt._run_tool("Bash", {"command": "rm -rf /"})
                self.assertIn("blocked", bad)
            finally:
                rt.close()


if __name__ == "__main__":
    unittest.main()
