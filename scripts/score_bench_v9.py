"""Multi-dimensional benchmark scorer for bench-v9-30.

Directly parses real `frognano` run directories containing:
  - `results.jsonl`
  - `unity_grades.jsonl` (optional, when regraded)
  - `trajectories/<task>/trajectory_seed-<seed>.json`
  - `trajectories/<task>/assets_seed-<seed>/.frognano-assets-diff.json`
  - `trajectories/<task>/generated_seed-<seed>.patch`

Computes four research-grounded metrics:
  1. Strict Pass Rate       (clean_success: all hidden targets pass & 0 regressions)
  2. Partial Fault Score    (UnityBench-Mini3D style: k/N faults resolved + milestone_pass_rate)
  3. Localization Recall/F1 (SWE-PolyBench / LocAgent style: edited files vs fault_locations)
  4. Fake-Fix Gap           (SWE-ABS style: visible suite passes while hidden suite fails)

Usage:
    python scripts/score_bench_v9.py --run-dir PATH/TO/RUN [--tasks-root tasks/bench-v9-30] [--out report.json]
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

_GRADE_LINE_RE = re.compile(r"^GRADE\s+(\{.*\})\s*$", re.M)
_PATCH_FILE_RE = re.compile(r"^\+\+\+\s+b/(.+)$", re.M)
_VISIBLE_PASS_RE = re.compile(
    r"(?:\bfailed\s*[:=]\s*0\b|\b0\s+failed\b|all\s+\d+\s+(?:visible\s+)?tests?\s+passed)",
    re.I,
)
_VISIBLE_FAIL_RE = re.compile(
    r"(?:KEYPOINT_FAILED|\bfailed\s*[:=]\s*[1-9]\d*\b|\b[1-9]\d*\s+failed\b|compile\s+error)",
    re.I,
)


def load_expected_map(tasks_root: Path) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for ep in sorted(tasks_root.rglob("expected.json")):
        data = json.loads(ep.read_text(encoding="utf-8"))
        out[str(data["task"])] = data
    return out


def _norm_asset_path(p: str) -> str:
    s = str(p).replace("\\", "/").lstrip("./")
    if s.startswith("/app/"):
        s = s[5:]
    if s.startswith("app/"):
        s = s[4:]
    if not s.startswith("Assets/") and (
        s.startswith(("Scripts/", "Prefabs/", "Scenes/", "Animations/", "Tests/"))
        or s == "Generation Settings.asset"
    ):
        s = "Assets/" + s
    return s


def _parse_grade_from_test_output(text: str) -> dict[str, Any]:
    if not text:
        return {}
    matches = _GRADE_LINE_RE.findall(text)
    if not matches:
        return {}
    try:
        return json.loads(matches[-1])
    except ValueError:
        return {}


def _extract_edited_files(
    run_dir: Path,
    task_id: str,
    seed: int,
    traj: dict[str, Any],
) -> list[str]:
    found: set[str] = set()

    # 1. Explicit list (unit tests / custom episode payloads)
    for k in ("edited_files", "modified_files"):
        for p in traj.get(k) or []:
            found.add(_norm_asset_path(p))

    # 2. Kept assets diff manifest written by Leaf-Unity / kept_assets.py
    ext = traj.get("leaf_extension") or {}
    kept_name = str(ext.get("final_assets") or f"assets_seed-{seed}")
    diff_file = run_dir / "trajectories" / task_id / kept_name / ".frognano-assets-diff.json"
    if diff_file.is_file():
        try:
            d = json.loads(diff_file.read_text(encoding="utf-8"))
            for key in ("changed", "modified", "added", "deleted", "files"):
                val = d.get(key)
                if isinstance(val, list):
                    for item in val:
                        if isinstance(item, str):
                            found.add(_norm_asset_path(item))
                        elif isinstance(item, dict) and item.get("file"):
                            found.add(_norm_asset_path(item["file"]))
                elif isinstance(val, dict):
                    for path_key in val:
                        found.add(_norm_asset_path(path_key))
        except ValueError:
            pass

    # 3. Generated unified patch file or trajectory output_patch
    patch_file = run_dir / "trajectories" / task_id / f"generated_seed-{seed}.patch"
    patch_text = str(traj.get("output_patch") or "")
    if patch_file.is_file():
        patch_text += "\n" + patch_file.read_text(encoding="utf-8", errors="ignore")
    for m in _PATCH_FILE_RE.findall(patch_text):
        if m != "/dev/null":
            found.add(_norm_asset_path(m))

    # 4. Mutating tool calls in trajectory messages/steps (Edit/Write)
    for msg in traj.get("messages") or []:
        if not isinstance(msg, dict):
            continue
        for tc in msg.get("tool_calls") or []:
            fn = (tc.get("function") or {}) if isinstance(tc, dict) else {}
            name = str(fn.get("name") or tc.get("name") or "").lower()
            if name not in {"edit", "write", "edit_file", "write_file"}:
                continue
            args = fn.get("arguments") or tc.get("arguments") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except ValueError:
                    args = {}
            if isinstance(args, dict):
                for pk in ("file_path", "path", "Path"):
                    if args.get(pk):
                        found.add(_norm_asset_path(str(args[pk])))

    return sorted(p for p in found if p and not p.startswith("Assets/Tests/"))


def _infer_visible_all_passed(traj: dict[str, Any]) -> bool:
    if "visible_all_passed" in traj:
        return bool(traj["visible_all_passed"])
    ext = traj.get("leaf_extension") or {}
    if "visible_all_passed" in ext:
        return bool(ext["visible_all_passed"])
    if "last_test_pass" in ext:
        return bool(ext["last_test_pass"])

    # Scan loop_control turns for final phase == after_test_pass
    lc = ext.get("loop_control") or {}
    turns = lc.get("turns") or []
    if turns and isinstance(turns[-1], dict):
        phase = str(turns[-1].get("phase") or "")
        if phase == "after_test_pass":
            return True

    # Scan tool results of run_tests in trajectory messages from newest to oldest
    msgs = traj.get("messages") or []
    tool_names_by_id: dict[str, str] = {}
    for msg in msgs:
        if not isinstance(msg, dict):
            continue
        for tc in msg.get("tool_calls") or []:
            if isinstance(tc, dict):
                tid = str(tc.get("id") or "")
                fn = tc.get("function") or {}
                tname = str(fn.get("name") or tc.get("name") or "")
                if tid:
                    tool_names_by_id[tid] = tname

    for msg in reversed(msgs):
        if not isinstance(msg, dict) or msg.get("role") != "tool":
            continue
        tname = str(msg.get("name") or tool_names_by_id.get(str(msg.get("tool_call_id") or ""), ""))
        if "run_tests" not in tname and "test" not in tname.lower():
            continue
        content = str(msg.get("content") or "")
        if _VISIBLE_FAIL_RE.search(content):
            return False
        if _VISIBLE_PASS_RE.search(content):
            return True
    return False


def discover_run_dirs(root: Path) -> list[Path]:
    if (root / "results.jsonl").is_file() or (root / "unity_grades.jsonl").is_file():
        return [root]
    found: set[Path] = set()
    for p in root.rglob("results.jsonl"):
        found.add(p.parent)
    for p in root.rglob("unity_grades.jsonl"):
        found.add(p.parent)
    return sorted(found)


def load_run_episodes(run_root: Path, exp_map: dict[str, dict[str, Any]]) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """Load latest (task, seed) episodes from real frognano run directories."""
    loaded: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for run_dir in discover_run_dirs(run_root):
        grades_by_key: dict[tuple[str, int], dict[str, Any]] = {}
        grades_file = run_dir / "unity_grades.jsonl"
        if grades_file.is_file():
            for line in grades_file.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                grow = json.loads(line)
                key = (str(grow.get("task") or grow.get("instance_id")), int(grow.get("seed", 0)))
                grades_by_key[key] = grow.get("unity") if isinstance(grow.get("unity"), dict) else grow

        latest_rows: dict[tuple[str, int], dict[str, Any]] = {}
        res_file = run_dir / "results.jsonl"
        if res_file.is_file():
            for line in res_file.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                row = json.loads(line)
                tid = str(row.get("instance_id") or row.get("task") or "")
                seed = int(row.get("seed", 0))
                if tid:
                    latest_rows[(tid, seed)] = row
        else:
            for key in grades_by_key:
                latest_rows[key] = {"instance_id": key[0], "seed": key[1]}

        for (task_id, seed), row in sorted(latest_rows.items()):
            if task_id not in exp_map:
                continue
            traj_path = run_dir / "trajectories" / task_id / f"trajectory_seed-{seed}.json"
            traj: dict[str, Any] = {}
            if traj_path.is_file():
                try:
                    traj = json.loads(traj_path.read_text(encoding="utf-8"))
                except ValueError:
                    traj = {}

            grade = (
                traj.get("unity_grade")
                or grades_by_key.get((task_id, seed))
                or _parse_grade_from_test_output(str(traj.get("test_output") or ""))
                or {}
            )
            if not grade and "reward" in row:
                r = float(row.get("reward") or 0.0)
                grade = {"reward": r, "clean_success": r >= 1.0, "targets": {}, "regressions": []}

            episode = {
                "task": task_id,
                "seed": seed,
                "run_dir": str(run_dir),
                "unity_grade": grade,
                "edited_files": _extract_edited_files(run_dir, task_id, seed, traj),
                "visible_all_passed": _infer_visible_all_passed(traj),
            }
            loaded.append((exp_map[task_id], episode))
    return loaded


def score_episode(expected: dict[str, Any], episode: dict[str, Any]) -> dict[str, Any]:
    grade = episode.get("unity_grade") or episode.get("grade") or {}
    targets: dict[str, str] = grade.get("targets") or {}
    regressions: list[str] = grade.get("regressions") or []
    clean_success = bool(grade.get("clean_success"))

    # Milestone pass rate (fraction of target hidden tests passing)
    total_targets = len(targets) or len(expected.get("target_tests") or [])
    passed_targets = sum(1 for v in targets.values() if v == "passed")
    milestone_rate = (passed_targets / total_targets) if total_targets else 0.0

    # Partial fault score (k / N faults using fault_to_targets map when available)
    f2t: dict[str, list[str]] = expected.get("fault_to_targets") or {}
    if f2t:
        resolved_faults = 0
        for _, req_tests in f2t.items():
            if req_tests and all(targets.get(t) == "passed" for t in req_tests):
                resolved_faults += 1
        total_faults = len(f2t)
    else:
        total_faults = int(expected.get("fault_count") or 1)
        resolved_faults = total_faults if clean_success else 0

    # File-level Localization Recall & F1
    gold_files = {
        _norm_asset_path(loc.get("file") or "")
        for loc in (expected.get("fault_locations") or [])
        if loc.get("file")
    }
    edited_files = {
        _norm_asset_path(p)
        for p in (episode.get("edited_files") or episode.get("modified_files") or [])
        if p
    }
    hit = len(gold_files & edited_files)
    recall = (hit / len(gold_files)) if gold_files else 0.0
    precision = (hit / len(edited_files)) if edited_files else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0

    # SWE-ABS fake-fix detection: visible tests all green, yet hidden grade failed
    vis_pass = bool(episode.get("visible_all_passed"))
    fake_fix = bool(vis_pass and not clean_success)

    return {
        "task": expected["task"],
        "seed": int(episode.get("seed", 0)),
        "suite": expected.get("suite", ""),
        "game": expected.get("game", ""),
        "clean_success": clean_success,
        "regressions": len(regressions),
        "passed_targets": passed_targets,
        "total_targets": total_targets,
        "milestone_pass_rate": round(milestone_rate, 4),
        "resolved_faults": resolved_faults,
        "total_faults": total_faults,
        "partial_fault_rate": round(resolved_faults / max(1, total_faults), 4),
        "loc_recall": round(recall, 4),
        "loc_precision": round(precision, 4),
        "loc_f1": round(f1, 4),
        "fake_fix": fake_fix,
    }


def aggregate(rows: list[dict[str, Any]]) -> dict[str, Any]:
    def _agg(sub: list[dict[str, Any]]) -> dict[str, Any]:
        n = len(sub)
        if n == 0:
            return {"count": 0}
        return {
            "count": n,
            "strict_pass": sum(1 for r in sub if r["clean_success"]),
            "strict_pass_rate": round(sum(1 for r in sub if r["clean_success"]) / n, 4),
            "avg_milestone_pass_rate": round(sum(r["milestone_pass_rate"] for r in sub) / n, 4),
            "resolved_faults": sum(r["resolved_faults"] for r in sub),
            "total_faults": sum(r["total_faults"] for r in sub),
            "partial_fault_rate": round(
                sum(r["resolved_faults"] for r in sub) / max(1, sum(r["total_faults"] for r in sub)),
                4,
            ),
            "avg_loc_recall": round(sum(r["loc_recall"] for r in sub) / n, 4),
            "avg_loc_f1": round(sum(r["loc_f1"] for r in sub) / n, 4),
            "fake_fix_count": sum(1 for r in sub if r["fake_fix"]),
        }

    suites = sorted({r["suite"] for r in rows})
    return {
        "overall": _agg(rows),
        "by_suite": {s: _agg([r for r in rows if r["suite"] == s]) for s in suites},
        "tasks": rows,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Score a frognano bench-v9-30 run with partial-credit & localization metrics.")
    ap.add_argument("--run-dir", required=True, help="Run directory containing results.jsonl / unity_grades.jsonl / trajectories/")
    ap.add_argument("--tasks-root", default="tasks/bench-v9-30")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    exp_map = load_expected_map(Path(args.tasks_root))
    pairs = load_run_episodes(Path(args.run_dir), exp_map)
    rows = [score_episode(exp, ep) for exp, ep in pairs]

    summary = aggregate(rows)
    txt = json.dumps(summary, indent=2) + "\n"
    if args.out:
        Path(args.out).write_text(txt, encoding="utf-8")
    print(txt)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
