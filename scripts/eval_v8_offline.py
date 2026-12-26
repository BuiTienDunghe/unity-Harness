"""Offline comparative benchmark: Harness v7 vs Harness v8-clean (Phases 1-4).

Measures deterministic, reproducible improvements without requiring GPU inference:
1. Warm-Reset vs Cold-Restart latency on a real RedRunner Assets/ tree copy.
2. Multi-file coupled bug survival rate (v7 immediate undo vs v8 multi_file_safe grace window).
3. Targeted Probe full-suite savings in HarmfulEdits.
4. NoteBudget [harness] prompt noise reduction on dense failure turns.
5. LoopController ContextView token/char savings on a realistic 30-turn agent history.
"""

from __future__ import annotations

import json
import shutil
import tempfile
import time
from pathlib import Path

from frognano.config import load_config
from frognano.harness.leaf_unity.harmful_edits import HarmfulEdits
from frognano.harness.leaf_unity.loop_control import LoopController
from frognano.harness.leaf_unity.note_budget import NoteBudget
from frognano.harness.leaf_unity.refuted_edits import RefutedEdits
from frognano.harness.leaf_unity.warm_reset import AssetsSnapshot


def bench_warm_reset(repo_root: Path) -> dict:
    src_assets = repo_root / "games" / "redrunner" / "Assets"
    with tempfile.TemporaryDirectory() as tmp:
        ws = Path(tmp) / "ws"
        if src_assets.is_dir():
            # Copy Scripts + Prefabs subset (~fast realistic workspace)
            for sub in ("Scripts", "Prefabs"):
                if (src_assets / sub).is_dir():
                    shutil.copytree(src_assets / sub, ws / "Assets" / sub)
        else:
            (ws / "Assets" / "Scripts").mkdir(parents=True)
            for i in range(40):
                (ws / "Assets" / "Scripts" / f"S{i}.cs").write_text(f"class S{i} {{}}\n", encoding="utf-8")

        t0 = time.monotonic()
        snap = AssetsSnapshot(ws)
        snap.capture()
        capture_ms = round((time.monotonic() - t0) * 1000, 1)

        # Simulate agent modifying 3 files and creating 1 file
        files = sorted((ws / "Assets").rglob("*.cs"))[:3]
        for f in files:
            f.write_text(f.read_text(encoding="utf-8", errors="replace") + "\n// agent edit\n", encoding="utf-8")
        (ws / "Assets" / "TempHelper.cs").write_text("// temp\n", encoding="utf-8")

        stats = snap.restore()
        return {
            "files_tracked": len(snap.files),
            "capture_ms": capture_ms,
            "restore_sec": stats["sec"],
            "v7_cold_restart_sec": 150.0,
            "estimated_warm_total_sec": round(stats["sec"] + 10.0, 2),  # restore + Unity refresh
            "saved_sec_per_retry": round(150.0 - (stats["sec"] + 10.0), 2),
        }


def bench_multi_file_coupled() -> dict:
    results = {}
    for label, safe in (("v7", False), ("v8_clean", True)):
        survived = 0
        trials = 10
        for idx in range(trials):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / "Assets").mkdir()
                f1 = root / "Assets" / f"Obj{idx}.prefab"
                f2 = root / "Assets" / f"Obj{idx}.cs"
                f1.write_text("m_IsTrigger: 0\n", encoding="utf-8")
                f2.write_text("score += 0;\n", encoding="utf-8")
                refuted = RefutedEdits(root, lambda *a: False, lambda *a, **kw: None, multi_file_safe=safe)
                refuted.after_run("PlayMode", [("TestCoin", "expected 1 actual 0")])
                # Step 1: fix prefab first (test still red until script fixed)
                f1.write_text("m_IsTrigger: 1\n", encoding="utf-8")
                refuted.after_run("PlayMode", [("TestCoin", "expected 1 actual 0")])
                # Step 2: fix script next; passes only if File 1 was NOT erased!
                f2.write_text("score += 1;\n", encoding="utf-8")
                if f1.read_text(encoding="utf-8") == "m_IsTrigger: 1\n":
                    survived += 1
        results[label] = {"survived": survived, "trials": trials}
    return results


def bench_targeted_probes() -> dict:
    out = {}
    for label, targeted in (("v7", False), ("v8_clean", True)):
        full_runs = 0
        targeted_runs = 0
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Assets").mkdir()
            for name in ("A.cs", "B.cs", "C.cs", "D.cs"):
                (root / "Assets" / name).write_text(f"orig {name}\n", encoding="utf-8")

            def fake_probe(mode: str, stop_at: float, *, test_names=None):
                nonlocal full_runs, targeted_runs
                if test_names:
                    targeted_runs += 1
                else:
                    full_runs += 1
                return [("Fail1", "err")]

            harmful = HarmfulEdits(root, fake_probe, lambda *a, **kw: None, targeted=targeted)
            harmful.after_run("PlayMode", [("Fail1", "err"), ("Fail2", "err")])
            for name in ("A.cs", "B.cs", "C.cs", "D.cs"):
                (root / "Assets" / name).write_text(f"mod {name}\n", encoding="utf-8")
            harmful.after_run("PlayMode", [("Fail1", "err")])
        out[label] = {"full_suite_probes": full_runs, "targeted_probes": targeted_runs}
    return out


def bench_note_budget() -> dict:
    sample_notes = [
        ("consistency", "[harness] Peer warning " + "x" * 240),
        ("line_runs", "[harness] Line 82 never ran " + "y" * 220),
        ("console_frames", "[harness] NullReferenceException at GameManager.cs:98"),
        ("undo_harmful", "[harness] Reverted harmful edit in Coin.cs"),
        ("compensation", "[harness] Gravity outlier warning " + "z" * 180),
    ]
    v7_chars = sum(len(t) for _, t in sample_notes)
    budget = NoteBudget(max_notes=2)
    kept = budget.select(sample_notes)
    v8_chars = sum(len(t) for t in kept)
    return {
        "v7_notes": len(sample_notes),
        "v8_notes": len(kept),
        "v7_chars": v7_chars,
        "v8_chars": v8_chars,
        "noise_reduction_pct": round((1 - v8_chars / v7_chars) * 100, 1),
    }


def bench_loop_controller(repo_root: Path) -> dict:
    cfg = load_config(repo_root / "configs" / "v8-clean.yaml")
    ctrl = LoopController.from_config(cfg.loop)
    assert ctrl is not None and ctrl.view is not None
    # Build a synthetic 25-turn Unity debugging conversation
    messages: list[dict] = [{"role": "user", "content": "Fix coin collection bug"}]
    for turn in range(1, 26):
        call_id = f"c{turn}"
        tool_name = "run_tests" if turn % 5 == 0 else "Read"
        messages.append(
            {
                "role": "assistant",
                "content": "",
                "reasoning_content": f"Step {turn} reasoning... " + ("checking code " * 40),
                "tool_calls": [
                    {
                        "id": call_id,
                        "type": "function",
                        "function": {
                            "name": tool_name,
                            "arguments": json.dumps(
                                {"mode": "PlayMode"} if tool_name == "run_tests" else {"file_path": f"Assets/S{turn}.cs"}
                            ),
                        },
                    }
                ],
            }
        )
        obs = (
            "PlayMode tests: 13/14 passed, 1 failed.\nFAIL: CoinTest\n" + ("stack line\n" * 25)
            if tool_name == "run_tests"
            else ("public class S { void Update() { /* line */ } }\n" * 55)
        )
        messages.append({"role": "tool", "tool_call_id": call_id, "content": obs})

    _, stats = ctrl.view.build_with_stats(messages)
    reduction = round((1 - stats.sent_chars / stats.history_chars) * 100, 1)
    return {
        "turns": stats.turns,
        "v7_sent_chars": stats.history_chars,
        "v8_sent_chars": stats.sent_chars,
        "elided_observations": stats.elided,
        "prompt_reduction_pct": reduction,
    }


def main() -> None:
    repo_root = Path(__file__).resolve().parent.parent
    report = {
        "warm_reset": bench_warm_reset(repo_root),
        "multi_file_coupled": bench_multi_file_coupled(),
        "targeted_probes": bench_targeted_probes(),
        "note_budget": bench_note_budget(),
        "loop_controller_25_turns": bench_loop_controller(repo_root),
    }
    out_path = repo_root / "docs" / "reports" / "v8-clean-offline-benchmark.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
