"""Load real trajectories, grades, and benchmark tables for the 3-mode demo UI.

All numbers, thinking excerpts, tool calls, observations, and mechanism badges
are extracted verbatim from saved run logs (never fabricated).
"""

from __future__ import annotations

import difflib
import json
import re
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_EX_ROOT = REPO_ROOT.parent / "ex"
DEFAULT_VERSIONS_JSON = (
    REPO_ROOT.parent / "phase0" / "runs" / "v5-round2-2026-12-14" / "versions.json"
)
DEFAULT_V5_HELDOUT_ROOT = (
    REPO_ROOT.parent / "phase0" / "runs" / "v5-heldout-exam-2026-12-15"
)
DEFAULT_TASKS_DIR = REPO_ROOT / "tasks" / "redrunner"

# Map logical arm key -> (folder under ex/, label, scope_badge)
ARM_SPECS: dict[str, tuple[str, str, str]] = {
    "q-a0": ("q-a0", "Qwen A0 (Leaf gốc)", "out-of-sample exam"),
    "q-a1": ("q-a1", "Qwen A1 (Unity + F4)", "out-of-sample exam"),
    "q-a2": ("q-a2", "Qwen A2 (Kỳ thi v3)", "out-of-sample exam"),
    "q-v4": ("q-v4", "Qwen v4 (Consistency)", "out-of-sample exam"),
    "q-v5": ("q-v5", "Qwen v5 (Ready Fix)", "out-of-sample exam"),
    "f-a1": ("f-a1", "FrogNano A1 (Unity + F4)", "out-of-sample exam"),
    "f-a2": ("f-a2", "FrogNano A2 (Kỳ thi v3)", "out-of-sample exam"),
    "f-v4": ("f-v4", "FrogNano v4 (Consistency)", "out-of-sample exam"),
    "f-v5": ("f-v5", "FrogNano v5 (Ready Fix)", "out-of-sample exam"),
}

FEATURED_DEMO_TASKS: list[dict[str, str]] = [
    {
        "task_id": "rr-test-a4-water-trigger",
        "title": "a4-water-trigger (Chính — A2/v4 trượt 50 bước, v5 giải 3 bước)",
        "story": "Water (18) trong Middle_9.prefab bị tắt m_IsTrigger. A2 và v4 trượt sau 50 bước; v5 giải sạch trong 3 bước nhờ lệnh Fix.",
        "recommended_mode": "replay",
    },
    {
        "task_id": "rr-test-m-chest-water",
        "title": "m-chest-water (Đa lỗi — A2/v4 trượt, v5 giải 3 bước)",
        "story": "Hai lỗi độc lập trên Middle_14.prefab (thiếu ref CoinRigidbody2D + Water tắt trigger). v5 giải sạch nhờ Consistency + Fix.",
        "recommended_mode": "replay",
    },
    {
        "task_id": "rr-test-a4-start-coin-flag",
        "title": "a4-start-coin-flag (Ngắn — v5 giải 3 bước, hợp chạy Live)",
        "story": "Coin trong Start.prefab bị tắt cờ trigger. Nhanh và ổn định cho Chế độ 2 (Live Qwen3.5-4B).",
        "recommended_mode": "live",
    },
    {
        "task_id": "rr-test-cc-ground-layer",
        "title": "cc-ground-layer (Code ↔ TagManager — v5 giải 6 bước)",
        "story": "GroundCheck.cs dùng sai tên layer 'Grounds' thay vì 'Ground'. Cả A0/A1/A2 đều trượt; v4/v5 giải sạch nhờ bảng Layer/Tag.",
        "recommended_mode": "live",
    },
    {
        "task_id": "rr-test-a5-chest-event",
        "title": "a5-chest-event (Phụ — Rương rơi xu, A1 chết bước 39 → A2 4 bước)",
        "story": "AnimationEvent 'OnChestOpen' bị lệch tên. Rất đẹp để so sánh A1 vs A2 (Pretest).",
        "recommended_mode": "compare",
    },
]

_TEST_SUMMARY_RE = re.compile(r"PlayMode tests:\s*(\d+)/(\d+)\s*passed")


def _find_trajectory_file(ex_root: Path, arm_key: str, task_id: str) -> Path | None:
    spec = ARM_SPECS.get(arm_key)
    if spec is None:
        return None
    arm_dir = ex_root / spec[0]
    if not arm_dir.is_dir():
        return None
    matches = sorted(arm_dir.rglob(f"{task_id}/trajectory_seed-*.json"))
    return matches[0] if matches else None


def _find_grade_for_task(traj_path: Path, task_id: str) -> dict[str, Any]:
    # trajectory is under <run_dir>/trajectories/<task_id>/trajectory_seed-0.json
    run_dir = traj_path.parents[2]
    grades_file = run_dir / "unity_grades.jsonl"
    if not grades_file.is_file():
        return {}
    for line in grades_file.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if row.get("task") == task_id:
            return row.get("unity") or {}
    return {}


def load_task_expected(task_id: str, tasks_dir: Path = DEFAULT_TASKS_DIR) -> dict[str, Any]:
    p = tasks_dir / task_id / "tests" / "expected.json"
    if not p.is_file():
        return {}
    return json.loads(p.read_text(encoding="utf-8"))


def list_available_tasks(
    ex_root: Path = DEFAULT_EX_ROOT,
    tasks_dir: Path = DEFAULT_TASKS_DIR,
) -> list[str]:
    tasks = set()
    if tasks_dir.is_dir():
        for d in tasks_dir.iterdir():
            if d.is_dir() and d.name.startswith("rr-test-"):
                tasks.add(d.name)
    q_v5 = ex_root / "q-v5"
    if q_v5.is_dir():
        for p in q_v5.rglob("trajectory_seed-*.json"):
            tasks.add(p.parent.name)
    return sorted(tasks)


def load_benchmark_summary(
    versions_json: Path = DEFAULT_VERSIONS_JSON,
) -> dict[str, Any]:
    if not versions_json.is_file():
        return {"available": False, "rows": []}
    raw = json.loads(versions_json.read_text(encoding="utf-8"))
    rows: list[dict[str, Any]] = []
    for model_key, model_label in (("q", "Qwen3.5-4B"), ("f", "FrogNano-4B")):
        arms = raw.get(model_key) or {}
        for arm_name in ("A0", "A1", "A2", "V4", "V5"):
            if arm_name not in arms:
                continue
            r = arms[arm_name]
            scope = "Kỳ thi mù (out-of-sample)"
            rows.append(
                {
                    "model": model_label,
                    "arm": arm_name,
                    "scope": scope,
                    "n": r.get("n", 30),
                    "solved": r.get("solved", 0),
                    "clean": r.get("clean", 0),
                    "mean_steps": r.get("mean_steps"),
                    "median_steps_solved": r.get("median_steps_solved"),
                    "median_llm_sec": r.get("median_llm_sec"),
                    "median_context": r.get("median_context"),
                    "cuts": r.get("cuts", 0),
                    "after_pass": r.get("after_pass"),
                    "tool_err": r.get("tool_err", ""),
                }
            )
    return {"available": True, "rows": rows}


_V5HO_A23 = frozenset({
    "rr-ho-a2-chest-min",
    "rr-ho-a2-gravity-pfb",
    "rr-ho-a2-smooth-pfb",
    "rr-ho-a3-gravity-ovr",
    "rr-ho-a3-smooth-ovr",
})
_V5HO_A14M = frozenset({
    "rr-v5ho-a1-mace-col",
    "rr-v5ho-a4-coin7",
    "rr-v5ho-a4-spike2",
    "rr-v5ho-a4-water10",
    "rr-v5ho-m-m4-wat-cn",
    "rr-v5ho-m-m7-saw-cn",
})
_V5HO_CODE = frozenset({
    "rr-v5ho-c1-coin-trig",
    "rr-v5ho-c1-move-spd",
    "rr-v5ho-c3-coin-inc",
    "rr-v5ho-c3-mace-kill",
})
_V5HO_LABELS = {
    "rr-ho-a2-chest-min": "A2 · Asset (Rương)",
    "rr-ho-a2-gravity-pfb": "A2 · Asset (Trọng lực)",
    "rr-ho-a2-smooth-pfb": "A2 · Asset (Tăng tốc)",
    "rr-ho-a3-gravity-ovr": "A3 · Scene Override",
    "rr-ho-a3-smooth-ovr": "A3 · Scene Override",
    "rr-v5ho-a1-mace-col": "A1 · Thiếu Collider",
    "rr-v5ho-a4-coin7": "A4 · Cờ Coin",
    "rr-v5ho-a4-spike2": "A4 · Tắt Spike",
    "rr-v5ho-a4-water10": "A4 · Trigger Nước",
    "rr-v5ho-c1-coin-trig": "C1 · Code Coin",
    "rr-v5ho-c1-move-spd": "C1 · Code Chạy",
    "rr-v5ho-c3-coin-inc": "C3 · Code Điểm Xu",
    "rr-v5ho-c3-mace-kill": "C3 · Code Bẫy Mace",
    "rr-v5ho-m-m4-wat-cn": "M · Đa lỗi (Nước+Xu)",
    "rr-v5ho-m-m7-saw-cn": "M · Đa lỗi (Cưa+Xu)",
}


def load_v5_heldout_summary(
    heldout_root: Path = DEFAULT_V5_HELDOUT_ROOT,
) -> dict[str, Any]:
    """Load the 15-task blind held-out exam results (A2 vs V5, Qwen & FrogNano)."""
    if not heldout_root.is_dir():
        return {"available": False, "rows": [], "tasks": []}

    all_tasks = sorted(_V5HO_A23 | _V5HO_A14M | _V5HO_CODE)
    cell_specs = [
        ("qwen3.5-4b", "Qwen3.5-4B", "A2", "qwen3.5-4b-a2", "q_a2"),
        ("qwen3.5-4b", "Qwen3.5-4B", "V5", "qwen3.5-4b-v5", "q_v5"),
        ("frognano-4b", "FrogNano-4B", "A2", "frognano-4b-a2", "f_a2"),
        ("frognano-4b", "FrogNano-4B", "V5", "frognano-4b-v5", "f_v5"),
    ]
    per_cell: dict[str, dict[str, dict[str, Any]]] = {}
    summary_rows: list[dict[str, Any]] = []

    for model_slug, model_label, arm_label, folder, key in cell_specs:
        cdir = heldout_root / folder / "rescue" / model_slug / "F4"
        if not cdir.is_dir():
            continue
        grades: dict[str, dict[str, Any]] = {}
        gfile = cdir / "unity_grades.jsonl"
        if gfile.is_file():
            for ln in gfile.read_text(encoding="utf-8").splitlines():
                if ln.strip():
                    g = json.loads(ln)
                    grades[g.get("task_id") or g.get("instance_id") or ""] = g
        results: dict[str, dict[str, Any]] = {}
        rfile = cdir / "results.jsonl"
        if rfile.is_file():
            for ln in rfile.read_text(encoding="utf-8").splitlines():
                if ln.strip():
                    r = json.loads(ln)
                    results[r.get("instance_id") or r.get("task_id") or ""] = r

        cell_map: dict[str, dict[str, Any]] = {}
        steps_all: list[int] = []
        steps_solved: list[int] = []
        for tid in all_tasks:
            g = grades.get(tid, {})
            r = results.get(tid, {})
            tpath = cdir / "trajectories" / tid / "trajectory_seed-0.json"
            steps = 0
            if tpath.is_file():
                try:
                    tj = json.loads(tpath.read_text(encoding="utf-8"))
                    steps = len(tj.get("steps") or [])
                except Exception:  # noqa: BLE001
                    steps = 0
            reward = float(g.get("reward", r.get("reward", 0.0)) or 0.0)
            clean = bool(g.get("clean_success", reward >= 1.0))
            cell_map[tid] = {"reward": reward, "clean": clean, "steps": steps}
            if steps:
                steps_all.append(steps)
                if clean:
                    steps_solved.append(steps)
        per_cell[key] = cell_map
        steps_solved_sorted = sorted(steps_solved)
        mid = len(steps_solved_sorted) // 2
        if not steps_solved_sorted:
            med_sol = 0.0
        elif len(steps_solved_sorted) % 2 == 1:
            med_sol = float(steps_solved_sorted[mid])
        else:
            med_sol = (steps_solved_sorted[mid - 1] + steps_solved_sorted[mid]) / 2.0

        summary_rows.append(
            {
                "model": model_label,
                "arm": arm_label,
                "scope": "Kỳ thi mù (out-of-sample)",
                "n": len(all_tasks),
                "solved": sum(1 for v in cell_map.values() if v["reward"] >= 1.0),
                "clean": sum(1 for v in cell_map.values() if v["clean"]),
                "a23": sum(1 for t in _V5HO_A23 if cell_map[t]["clean"]),
                "a14m": sum(1 for t in _V5HO_A14M if cell_map[t]["clean"]),
                "code": sum(1 for t in _V5HO_CODE if cell_map[t]["clean"]),
                "mean_steps": round(sum(steps_all) / len(steps_all), 1) if steps_all else 0.0,
                "median_steps_solved": round(med_sol, 1),
            }
        )

    task_rows: list[dict[str, Any]] = []
    for tid in all_tasks:
        row: dict[str, Any] = {"task_id": tid, "group": _V5HO_LABELS.get(tid, "")}
        for k in ("q_a2", "q_v5", "f_a2", "f_v5"):
            row[k] = per_cell.get(k, {}).get(tid)
        task_rows.append(row)

    return {"available": bool(summary_rows), "rows": summary_rows, "tasks": task_rows}


def _make_edit_diff(old_str: str, new_str: str, file_path: str) -> str:
    diff_lines = list(
        difflib.unified_diff(
            old_str.splitlines(),
            new_str.splitlines(),
            fromfile=f"a/{file_path}",
            tofile=f"b/{file_path}",
            lineterm="",
            n=2,
        )
    )
    return "\n".join(diff_lines)


def _thinking_preview(text: str, limit: int = 280) -> tuple[str, bool]:
    cleaned = " ".join(text.strip().split())
    if len(cleaned) <= limit:
        return cleaned, False
    return cleaned[:limit].rstrip() + "…", True


def _extract_test_counts(text: str) -> dict[str, int] | None:
    m = _TEST_SUMMARY_RE.search(text or "")
    if not m:
        return None
    return {"passed": int(m.group(1)), "total": int(m.group(2))}


# Exact texts the harness writes (frognano/harness/leaf_unity/*.py), so a badge
# shows only when that mechanism really spoke in this step. Order = display order.
_BADGE_MARKERS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Ready Fix (v5)", re.compile(r"\bFix \([^)\n]*\): Edit \{")),
    (
        "Consistency (v4)",
        re.compile(
            r"Checks of the project against itself"
            r"|\[harness\] After this edit \S.* has a reference that points at nothing"
        ),
    ),
    ("Read Annotation (v4)", re.compile(r"(?:#|//) \[harness\] ")),
    ("F4 Graph (M6)", re.compile(r"Likely locations across code and assets")),
    ("Edit Reindent (M2)", re.compile(r"only with different indentation; it was applied there")),
    ("YAML Outline (M4)", re.compile(r"\[harness\] Too long to read whole")),
    (
        "Value Note (M6)",
        re.compile(
            r"\[harness\] (?:For objects saved in prefabs, scenes or assets"
            r"|Scenes override script fields)"
        ),
    ),
    ("Test Reminder", re.compile(r"\[harness\] You have made \d+ changes since the last test run")),
    ("Fixation Note (M3)", re.compile(r"\[harness\] The last \d+ test runs failed")),
    ("YAML Edit Guard (v5)", re.compile(r"\[harness\] What each place is:|places agreed with their peers before this edit")),
    ("New Failure Note (v5)", re.compile(r"\[harness\] New failure\(s\), not in the earlier runs")),
    ("Pass Note (v5)", re.compile(r"\[harness\] All \d+ visible tests pass\.")),
    (
        "Error Hint (v4)",
        re.compile(
            r"\[harness\] (?:An object named|'[^']+' is a (?:script|C# property)"
            r"|The tool could not convert)"
        ),
    ),
    (
        "Tool Repair (M2)",
        re.compile(
            r"\[harness\] (?:'[^']+' is a component, not an object|'[^']+' in \S.* is an instance of"
            r"|Objects in this file:|Prefabs with a similar name|Serialized fields of)"
        ),
    ),
)


def detect_badges(text: str) -> list[str]:
    """Mechanism badges whose exact harness text occurs in `text`."""
    return [label for label, pattern in _BADGE_MARKERS if pattern.search(text or "")]


def _detect_step_badges(
    turn_num: int,
    calls: list[dict[str, Any]],
    obs_list: list[str],
    rescue_turns: set[int],
) -> list[str]:
    badges: list[str] = []
    if turn_num in rescue_turns:
        badges.append("Rescue (M1)")
    badges.extend(detect_badges("\n".join(obs_list)))
    return list(dict.fromkeys(badges))


def parse_trajectory(
    traj_path: Path,
    *,
    arm_key: str,
    task_id: str,
) -> dict[str, Any]:
    raw = json.loads(traj_path.read_text(encoding="utf-8"))
    grade = _find_grade_for_task(traj_path, task_id)
    le = raw.get("leaf_extension") or {}

    # Detect pretest & initial badges from first user message
    msgs = raw.get("messages") or []
    user0 = next((str(m.get("content") or "") for m in msgs if m.get("role") == "user"), "")
    has_pretest = "Before your first turn, run_tests was called" in user0
    pretest_text = ""
    pretest_counts = None
    pretest_badges: list[str] = []
    if has_pretest:
        idx = user0.find("Before your first turn, run_tests was called")
        pretest_text = user0[idx:].strip()
        pretest_counts = _extract_test_counts(pretest_text)
        pretest_badges.append("Pretest (M5)")
        pretest_badges.extend(detect_badges(pretest_text))

    commits = ((le.get("loop_control") or {}).get("commits") or [])
    rescue_turns = {int(c["turn"]) for c in commits if isinstance(c, dict) and "turn" in c}

    steps_out: list[dict[str, Any]] = []
    raw_steps = raw.get("steps") or []
    for i, s in enumerate(raw_steps, start=1):
        a = s.get("assistant") or {}
        obs_items = s.get("observations") or []
        thinking = str(a.get("reasoning_content") or "")
        content = str(a.get("content") or "")
        preview, truncated = _thinking_preview(thinking)

        tool_calls_out: list[dict[str, Any]] = []
        obs_texts: list[str] = []
        step_test_counts = None

        for j, c in enumerate(a.get("tool_calls") or []):
            fn = c["function"]["name"]
            raw_args = c["function"].get("arguments") or "{}"
            try:
                args = json.loads(raw_args)
            except Exception:
                args = {"_raw": raw_args}
            obs_text = (
                str(obs_items[j].get("observation") or "")
                if j < len(obs_items) and isinstance(obs_items[j], dict)
                else ""
            )
            obs_texts.append(obs_text)
            if fn == "run_tests":
                counts = _extract_test_counts(obs_text)
                if counts:
                    step_test_counts = counts

            diff_text = ""
            if fn == "Edit" and isinstance(args, dict):
                diff_text = _make_edit_diff(
                    str(args.get("old_string") or ""),
                    str(args.get("new_string") or ""),
                    str(args.get("file_path") or ""),
                )

            tool_calls_out.append(
                {
                    "name": fn,
                    "arguments": args,
                    "observation": obs_text,
                    "diff": diff_text,
                }
            )

        badges = _detect_step_badges(i, tool_calls_out, obs_texts, rescue_turns)
        steps_out.append(
            {
                "turn": i,
                "thinking_preview": preview,
                "thinking_full": thinking,
                "thinking_chars": len(thinking),
                "thinking_truncated": truncated,
                "content": content,
                "tool_calls": tool_calls_out,
                "badges": badges,
                "test_counts": step_test_counts,
            }
        )

    reward = float(grade.get("reward", raw.get("reward") or 0.0))
    clean = bool(grade.get("clean_success", False))
    regressions = list(grade.get("regressions") or [])
    arm_meta = ARM_SPECS.get(arm_key, (arm_key, arm_key, ""))

    return {
        "arm_key": arm_key,
        "arm_label": arm_meta[1],
        "scope": arm_meta[2],
        "task_id": task_id,
        "trajectory_path": str(traj_path),
        "n_steps": len(steps_out),
        "exit_reason": raw.get("exit_reason") or "",
        "reward": reward,
        "clean": clean,
        "regressions": regressions,
        "context_tokens": raw.get("context_tokens"),
        "timings": raw.get("timings") or {},
        "has_pretest": has_pretest,
        "pretest_text": pretest_text,
        "pretest_counts": pretest_counts,
        "pretest_badges": pretest_badges,
        "rescue_commits": len(commits),
        "steps": steps_out,
    }


def load_episode(
    arm_key: str,
    task_id: str,
    ex_root: Path = DEFAULT_EX_ROOT,
) -> dict[str, Any] | None:
    traj = _find_trajectory_file(ex_root, arm_key, task_id)
    if traj is None:
        return None
    return parse_trajectory(traj, arm_key=arm_key, task_id=task_id)


def load_compare_pair(
    task_id: str,
    left_arm: str,
    right_arm: str,
    ex_root: Path = DEFAULT_EX_ROOT,
) -> dict[str, Any]:
    return {
        "task_id": task_id,
        "expected": load_task_expected(task_id),
        "left": load_episode(left_arm, task_id, ex_root=ex_root),
        "right": load_episode(right_arm, task_id, ex_root=ex_root),
    }


ALL_VISIBLE_TESTS: tuple[str, ...] = (
    "ChestCoins_CanBeCollected",
    "Chests_DropCoins",
    "Coins_CollectedOnce",
    "Death_OpensEndScreenAfterDelay",
    "Fall_BelowLevelKills",
    "Hazards_KillOnContact",
    "Jump_OnlyFromGround",
    "Jump_ReachesDesignHeight",
    "Restart_AfterLongRunIsClean",
    "Restart_RestoresRun",
    "Run_StartsAtRunSpeedAndAccelerates",
    "Score_FollowsFurthestDistance",
    "Terrain_StaysAhead",
    "Terrain_UsesEveryMiddleBlock",
)


def parse_visible_test_states(text: str) -> dict[str, Any] | None:
    """Parse real PlayMode test pass/fail details from a run_tests / pretest text."""
    counts = _extract_test_counts(text)
    if counts is None:
        return None
    failing: dict[str, str] = {}
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        s = lines[i].strip()
        if s.startswith("- ") and ":" in s:
            head = s[2:].split(":", 1)[0].strip()
            names = [p.strip() for p in head.split(",") if p.strip() and p.strip().replace("_", "").isalnum()]
            detail_lines: list[str] = []
            j = i + 1
            while j < len(lines) and (lines[j].startswith("  ") or not lines[j].strip()):
                if lines[j].strip():
                    detail_lines.append(lines[j].strip())
                j += 1
            detail = " | ".join(detail_lines[:3])
            for name in names:
                if name in ALL_VISIBLE_TESTS or "_" in name:
                    failing[name] = detail
            i = j
            continue
        i += 1
    # If full 14-test suite ran, populate all 14 tests; otherwise only mentioned tests
    if counts["total"] >= len(ALL_VISIBLE_TESTS):
        items = [
            {
                "name": name,
                "status": "FAIL" if name in failing else "PASS",
                "detail": failing.get(name, ""),
            }
            for name in ALL_VISIBLE_TESTS
        ]
    else:
        items = [
            {"name": name, "status": "FAIL", "detail": detail}
            for name, detail in failing.items()
        ]
    return {"counts": counts, "failing": failing, "items": items}


def load_task_cross_arm_summary(
    task_id: str,
    ex_root: Path = DEFAULT_EX_ROOT,
) -> list[dict[str, Any]]:
    """Compact summary of how A0/A1/A2/v4/v5 performed on this exact task."""
    rows: list[dict[str, Any]] = []
    for key in ("q-a0", "q-a1", "q-a2", "q-v4", "q-v5", "f-a1", "f-a2", "f-v4", "f-v5"):
        ep = load_episode(key, task_id, ex_root=ex_root)
        if ep is None:
            continue
        rows.append(
            {
                "arm_key": key,
                "label": ep["arm_label"],
                "scope": ep["scope"],
                "reward": ep["reward"],
                "clean": ep["clean"],
                "n_steps": ep["n_steps"],
                "exit_reason": ep["exit_reason"],
            }
        )
    return rows
