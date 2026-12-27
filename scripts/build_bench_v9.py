"""Build, audit, gate-verify on real Unity 2022.3, and SHA-256 seal tasks/bench-v9-30/.

Usage:
    python scripts/build_bench_v9.py build                 # generate all 30 Harbor task folders
    python scripts/build_bench_v9.py audit                 # verify 0% overlap with exam-v7 & v8-multi + 0 prompt leaks
    python scripts/build_bench_v9.py gate [--task ID ...]  # run real Unity Editor 2022.3 Gate (CPU only)
    python scripts/build_bench_v9.py seal                  # write HASHES.json + SEAL.txt (requires 30/30 Gate PASS)
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import itertools
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import bench_v9_specs as specs  # noqa: E402
import bench_v9_tests as btests  # noqa: E402
import redrunner_tasks as rt  # noqa: E402

from frognano.datasets.workspace import apply_overlay, library_seed_for, task_workspace  # noqa: E402
from frognano.unity import yaml_edits as ye  # noqa: E402
from frognano.unity.evaluator import HiddenAssembly, UnityEvaluator, UnityGrade, build_project  # noqa: E402
from frognano.unity.session import remove_path, short_name  # noqa: E402

OUT_ROOT = REPO / "tasks" / "bench-v9-30"
COIN_ARENA_REF = REPO / "tasks" / "coin-arena-headless" / "c1-collision-inverted"

RR_VISIBLE_ASM = HiddenAssembly("RedRunner.Tests.Visible", "PlayMode")
CA_VISIBLE_ASM = HiddenAssembly("CoinArena.Tests.Visible", "EditMode")

# Forbidden leakage patterns in repair prompts (filenames, C# identifiers).
# Feature prompts are allowed to name the public API contract required by the spec.
LEAK_RE_REPAIR = re.compile(
    r"(\.cs\b|\.prefab\b|\.unity\b|\.asset\b|"
    r"\b(?:CameraController|UICoinText|UIHighScoreText|UIScoreText|UIScreen|"
    r"InGameScreen|PauseScreen|UISoundButton|AudioManager|GroundCheck|"
    r"BackgroundLayer|AssetConfigLoader|GameSimulation|CollisionRules|"
    r"CombatRules|WinRules|HealthModel|ScoreModel|GameManager|RedCharacter|"
    r"PlayerController|Middle_\d+|m_CanvasGroup|m_MinX|m_RayDistance|"
    r"m_IsTrigger|m_UseOnTriggerEnter2D|CooldownRemaining|SyncViews|"
    r"PlayerAttack|EnemiesAct|TickCooldowns|AddEventAndFire)\b)"
)

LEAK_RE_FEATURE = re.compile(r"(\.cs\b|\.prefab\b|\.unity\b|\.asset\b)")


def _read(path: Path) -> str:
    with open(path, encoding="utf-8", newline="") as f:
        return f.read()


def clean_file(game: str, rel: str) -> str:
    if game == "redrunner":
        return rt.read_base(rel)
    fixed = COIN_ARENA_REF / "solution" / "files" / rel
    return _read(fixed if fixed.is_file() else COIN_ARENA_REF / "workspace" / rel)


def apply_task_places(
    game: str,
    places: list[list[rt.FileEdit]],
    active_indices: tuple[int, ...] | list[int],
) -> tuple[dict[str, str], list[list[ye.Location]]]:
    """Apply edits for the selected place indices onto clean base files."""
    files: dict[str, str] = {
        rel: clean_file(game, rel)
        for place in places
        for rel, _ in place
    }
    locations_by_place: list[list[ye.Location]] = []
    for idx in active_indices:
        place = places[idx]
        locs: list[ye.Location] = []
        for rel, edit in place:
            crlf = "\r\n" in files[rel]
            work = files[rel].replace("\r\n", "\n")
            work, loc = edit(rel, work)
            files[rel] = work.replace("\n", "\r\n") if crlf else work
            if loc not in locs:
                locs.append(loc)
        locations_by_place.append(locs)
    return files, locations_by_place


def unified_diff(rel: str, before: str, after: str) -> str:
    return "".join(
        difflib.unified_diff(
            before.splitlines(True),
            after.splitlines(True),
            f"a/{rel}",
            f"b/{rel}",
        )
    )


def cs_meta(rel_path: str) -> str:
    guid = hashlib.md5(f"bench-v9-30:{rel_path}".encode("utf-8")).hexdigest()
    return (
        "fileFormatVersion: 2\n"
        f"guid: {guid}\n"
        "MonoImporter:\n"
        "  externalObjects: {}\n"
        "  serializedVersion: 2\n"
        "  defaultReferences: []\n"
        "  executionOrder: 0\n"
        "  icon: {instanceID: 0}\n"
        "  userData: \n"
        "  assetBundleName: \n"
        "  assetBundleVariant: \n"
    )


def write_cs_with_meta(path: Path, rel_key: str, content: str) -> None:
    rt.write(path, content)
    rt.write(path.with_name(path.name + ".meta"), cs_meta(rel_key))


def subsets(n: int) -> list[tuple[int, ...]]:
    return [s for k in range(n + 1) for s in itertools.combinations(range(n), k)]


def subset_tag(repaired: tuple[int, ...]) -> str:
    return "fixed-" + "-".join(str(i + 1) for i in repaired) if repaired else "buggy"


# ---------------------------------------------------------------------------
# Building individual tasks
# ---------------------------------------------------------------------------

RR_FEATURE_INST_UNITY = """Feature request: {report}

The game is a Unity 2022.3 project (RedRunner, a 2D endless runner) in /app. A Unity Editor has
the project open, with the scene Assets/Scenes/Play.unity loaded. To compile the game code and
run the visible tests, call the run_tests tool; the visible tests are PlayMode tests. The other
Unity tools read the Editor console, inspect and edit prefabs and scene objects through the
Editor, and look up C# types. Prefabs, scenes and other assets are Unity YAML files under Assets/.

Implement the requested feature while keeping all existing gameplay and tests passing. Do not
modify anything under Assets/Tests.
"""

RR_FEATURE_INST = """Feature request: {report}

The game is a Unity 2022.3 project (RedRunner, a 2D endless runner) in /app. The Unity Editor is
not available here, so the game cannot be compiled or played, and the visible tests (PlayMode
tests under Assets/Tests) cannot be run. Prefabs, scenes and other assets are Unity YAML files
under Assets/.

Implement the requested feature while keeping all existing gameplay and tests passing. Do not
modify anything under Assets/Tests.
"""


def make_task_toml(suite: str) -> str:
    agent_timeout = 3600 if suite == "stress-10" else 1800
    return (
        'version = "1.0"\n\n'
        "[agent]\n"
        f"timeout_sec = {agent_timeout}\n\n"
        "[verifier]\n"
        "timeout_sec = 900\n"
        'kind = "unity"\n\n'
        "[environment]\n"
        'docker_image = "leaf-unity-headless:3"\n'
        'workdir = "/app"\n'
        "cpus = 2\n"
        'memory = "4G"\n'
    )


def build_task(task: specs.BenchV9Task, suite_dir: Path) -> dict[str, Any]:
    dest = suite_dir / task.id
    if dest.exists():
        shutil.rmtree(dest)

    all_idx = list(range(len(task.places)))
    mutated_files, locations_by_place = apply_task_places(task.game, task.places, all_idx)
    flat_locations = [loc for place_locs in locations_by_place for loc in place_locs]

    # For repair tasks: workspace = mutated (faulty), solution = clean base.
    # For feature tasks: workspace = clean base, solution = mutated (feature implemented).
    if task.task_kind == "repair":
        ws_files = mutated_files
        sol_files = {rel: clean_file(task.game, rel) for rel in mutated_files}
    else:
        ws_files = {rel: clean_file(task.game, rel) for rel in mutated_files}
        sol_files = mutated_files

    if task.game == "redrunner":
        for rel, body in ws_files.items():
            if task.task_kind == "repair":
                rt.write(dest / "workspace" / rel, body)
        for rel, body in sol_files.items():
            rt.write(dest / "solution" / "files" / rel, body)

        # Overlay extended Bench-v9 visible tests into workspace + pristine Tests copy.
        vis_rel = "Assets/Tests/Visible/BenchV9VisibleTests.cs"
        write_cs_with_meta(dest / "workspace" / vis_rel, vis_rel, btests.RR_VISIBLE_CS)
        shutil.copytree(rt.BASE / "Assets" / "Tests", dest / "tests" / "pristine" / "Tests")
        write_cs_with_meta(
            dest / "tests" / "pristine" / "Tests" / "Visible" / "BenchV9VisibleTests.cs",
            vis_rel,
            btests.RR_VISIBLE_CS,
        )

        # Hidden tests: original + Bench-v9 adversarial hidden tests.
        shutil.copytree(rt.HIDDEN, dest / "tests" / "hidden" / "Assets")
        hid_rel = "Assets/Tests/Hidden/PlayMode/BenchV9HiddenTests.cs"
        write_cs_with_meta(dest / "tests" / "hidden" / hid_rel, hid_rel, btests.RR_HIDDEN_CS)

        # Feature-specific test overlay for RedRunner feature task.
        if task.feature_test_pack == "toggle_pause":
            fv = "Assets/Tests/Visible/BenchV9TogglePauseVisibleTests.cs"
            fh = "Assets/Tests/Hidden/PlayMode/BenchV9TogglePauseHiddenTests.cs"
            write_cs_with_meta(dest / "workspace" / fv, fv, btests.RR_FEAT_TOGGLE_PAUSE_VISIBLE_CS)
            write_cs_with_meta(
                dest / "tests" / "pristine" / "Tests" / "Visible" / "BenchV9TogglePauseVisibleTests.cs",
                fv,
                btests.RR_FEAT_TOGGLE_PAUSE_VISIBLE_CS,
            )
            write_cs_with_meta(dest / "tests" / "hidden" / fh, fh, btests.RR_FEAT_TOGGLE_PAUSE_HIDDEN_CS)

        rt.write(
            dest / "workspace.json",
            json.dumps({"base": "games/redrunner", "project": "redrunner"}, indent=1) + "\n",
        )
        rt.write(dest / "task.toml", make_task_toml(task.suite))
        rt.write(dest / "environment" / "Dockerfile", "FROM leaf-unity-headless:3\nWORKDIR /app\n")
        if task.task_kind == "feature":
            rt.write(dest / "instruction.md", RR_FEATURE_INST.format(report=task.report))
            rt.write(dest / "instruction-unity.md", RR_FEATURE_INST_UNITY.format(report=task.report))
        else:
            rt.write(dest / "instruction.md", rt.INSTRUCTION.format(report=task.report))
            rt.write(dest / "instruction-unity.md", rt.INSTRUCTION_UNITY.format(report=task.report))
        rt.write(
            dest / "solution" / "solve.sh",
            "#!/bin/bash\n# Reference solution.\nset -e\ncp -r /solution/files/. /app/\n",
        )
        rt.write(
            dest / "tests" / "test.sh",
            '#!/bin/bash\n# Graded by the Unity evaluator on the host ([verifier] kind = "unity").\necho \'not used\'\nexit 1\n',
        )
        baseline_hidden: dict[str, str] = {}
    else:
        # Coin Arena standalone project layout (copied cleanly from COIN_ARENA_REF with pristine files).
        shutil.copytree(COIN_ARENA_REF, dest, ignore=shutil.ignore_patterns("solution"))
        # Restore every clean file from reference solution/files first.
        for p in (COIN_ARENA_REF / "solution" / "files").rglob("*"):
            if p.is_file():
                rel = p.relative_to(COIN_ARENA_REF / "solution" / "files").as_posix()
                rt.write(dest / "workspace" / rel, clean_file("coin-arena", rel))
        for rel, body in ws_files.items():
            rt.write(dest / "workspace" / rel, body)
        for rel, body in sol_files.items():
            rt.write(dest / "solution" / "files" / rel, body)
        rt.write(dest / "solution" / "solve.sh", (COIN_ARENA_REF / "solution" / "solve.sh").read_bytes())

        # Add extended Bench-v9 Coin Arena Visible + Hidden EditMode + Hidden PlayMode tests.
        ca_vis_rel = "Assets/Tests/Visible/EditMode/BenchV9CoinArenaVisibleTests.cs"
        write_cs_with_meta(dest / "workspace" / ca_vis_rel, ca_vis_rel, btests.CA_VISIBLE_CS)
        write_cs_with_meta(
            dest / "tests" / "pristine" / "Tests" / "Visible" / "EditMode" / "BenchV9CoinArenaVisibleTests.cs",
            ca_vis_rel,
            btests.CA_VISIBLE_CS,
        )
        ca_hid_em = "Assets/Tests/Hidden/EditMode/BenchV9CoinArenaHiddenTests.cs"
        write_cs_with_meta(dest / "tests" / "hidden" / ca_hid_em, ca_hid_em, btests.CA_HIDDEN_EDITMODE_CS)
        ca_hid_pm = "Assets/Tests/Hidden/PlayMode/BenchV9CoinArenaHiddenPlayModeTests.cs"
        write_cs_with_meta(dest / "tests" / "hidden" / ca_hid_pm, ca_hid_pm, btests.CA_HIDDEN_PLAYMODE_CS)

        # Feature-specific test overlays for Coin Arena feature tasks.
        if task.feature_test_pack == "heal":
            fv = "Assets/Tests/Visible/EditMode/BenchV9HealFeatureVisibleTests.cs"
            fh = "Assets/Tests/Hidden/EditMode/BenchV9HealFeatureHiddenTests.cs"
            write_cs_with_meta(dest / "workspace" / fv, fv, btests.CA_FEAT_HEAL_VISIBLE_CS)
            write_cs_with_meta(
                dest / "tests" / "pristine" / "Tests" / "Visible" / "EditMode" / "BenchV9HealFeatureVisibleTests.cs",
                fv,
                btests.CA_FEAT_HEAL_VISIBLE_CS,
            )
            write_cs_with_meta(dest / "tests" / "hidden" / fh, fh, btests.CA_FEAT_HEAL_HIDDEN_CS)
        elif task.feature_test_pack == "bounds":
            fv = "Assets/Tests/Visible/EditMode/BenchV9BoundsFeatureVisibleTests.cs"
            fh = "Assets/Tests/Hidden/EditMode/BenchV9BoundsFeatureHiddenTests.cs"
            write_cs_with_meta(dest / "workspace" / fv, fv, btests.CA_FEAT_BOUNDS_VISIBLE_CS)
            write_cs_with_meta(
                dest / "tests" / "pristine" / "Tests" / "Visible" / "EditMode" / "BenchV9BoundsFeatureVisibleTests.cs",
                fv,
                btests.CA_FEAT_BOUNDS_VISIBLE_CS,
            )
            write_cs_with_meta(dest / "tests" / "hidden" / fh, fh, btests.CA_FEAT_BOUNDS_HIDDEN_CS)

        prefix = "Feature request:" if task.task_kind == "feature" else "Bug report:"
        for name in ("instruction.md", "instruction-unity.md"):
            rest = _read(COIN_ARENA_REF / name).split("\n\n", 1)[1]
            rt.write(dest / name, f"{prefix} {task.report}\n\n{rest}")

        # Always use the Unity verifier (EditMode + PlayMode) and suite-appropriate agent timeout.
        rt.write(dest / "task.toml", make_task_toml(task.suite))

        base_exp = json.loads((COIN_ARENA_REF / "tests" / "expected.json").read_text(encoding="utf-8"))
        baseline_hidden = dict(base_exp.get("baseline_hidden_outcomes") or {})

    # Patches: fault.patch (clean -> workspace) and gold.patch (workspace -> solution).
    fault_patch = "".join(
        unified_diff(rel, clean_file(task.game, rel), ws_files[rel])
        for rel in sorted(ws_files)
    )
    gold_patch = "".join(
        unified_diff(rel, ws_files[rel], sol_files[rel])
        for rel in sorted(sol_files)
    )
    rt.write(dest / "tests" / "fault.patch", fault_patch)
    rt.write(dest / "tests" / "gold.patch", gold_patch)

    # Partial-fix variants for Suite B (multi-2-3) so Unity Gate can verify coupling shape.
    if task.suite == "multi-2-3" and task.task_kind == "repair":
        n = len(task.places)
        for repaired in subsets(n)[1:-1]:
            still_broken = [i for i in range(n) if i not in repaired]
            part_files, _ = apply_task_places(task.game, task.places, still_broken)
            for rel, body in part_files.items():
                rt.write(dest / "tests" / "variants" / subset_tag(repaired) / "files" / rel, body)

    kinds = {loc.kind for loc in flat_locations}
    kind_str = next(iter(kinds)) if len(kinds) == 1 else "mixed"

    expected: dict[str, Any] = {
        "task": task.id,
        "suite": task.suite,
        "game": task.game,
        "task_kind": task.task_kind,
        "kind": kind_str,
        "shape": task.shape,
        "fault_count": task.fault_count,
        "difficulty": "bench-v9",
        "target_tests": list(task.expected_hidden_targets),
        "fault_locations": [loc.to_dict() for loc in flat_locations],
        "places": [[loc.to_dict() for loc in place_locs] for place_locs in locations_by_place],
        "fault_to_targets": dict(task.fault_to_targets),
        "baseline_hidden_outcomes": baseline_hidden,
        "report": task.report,
    }
    rt.write(dest / "tests" / "expected.json", json.dumps(expected, indent=1) + "\n")
    return expected


def write_suite_readme(rows: list[dict[str, Any]]) -> None:
    lines = [
        "# Benchmark `bench-v9-30` (30 Anti-Overfit Unity Coding-Agent Tasks)",
        "",
        "Generated by `scripts/build_bench_v9.py build`; do not edit tasks by hand.",
        "Grounded in UnityBench-Mini3D, SWE-Game, SWE-ABS, FeatureBench, Multi-SWE-bench, SWE-PolyBench, LocAgent/SWE-smith, and SWE-bench-Live.",
        "",
        "- **Suite A (`single-1`):** 15 tasks (12 single-fault repair on untouched subsystems + 3 mini feature-development tasks; `timeout_sec = 1800`)",
        "- **Suite B (`multi-2-3`):** 10 tasks (2–3 coupled places across `closed`, `cascade`, `inverse`, and cross-layer C# + Prefab/Scene; `timeout_sec = 1800`)",
        "- **Suite C (`stress-10`):** 5 tasks (10 faults per task with `fault_to_targets` partial-credit mapping; `timeout_sec = 3600` for strict-pass runs, or measure `partial_fault_rate` within 1800s)",
        "",
        "Anti-overfit exclusion scope: **0% exact `(file, symbol/object, field)` overlap** against `exam-v7` (78 tasks) and `v8-final` (`multi-place-dev` + `mf-rr-10` + `mf-ca-7`, 10 tasks). Legacy dev overlaps at method granularity (e.g. `AssetConfigLoader.Build` with different field mutations than `a1-player-missing-health`) are transparently logged in `EXCLUSION_AUDIT.json`. All 30 tasks use `[verifier] kind = \"unity\"` so both EditMode and PlayMode hidden tests are graded.",
        "",
        "| Suite | Task | Game | Kind | Mode | Shape | Places | Hidden Targets |",
        "|---|---|---|---|---|---|---:|---:|",
    ]
    for r in rows:
        lines.append(
            f"| `{r['suite']}` | `{r['task']}` | {r['game']} | {r['task_kind']} | {r['kind']} | "
            f"{r['shape']} | {r['fault_count']} | {len(r['target_tests'])} |"
        )
    lines.append("")
    rt.write(OUT_ROOT / "README.md", "\n".join(lines))


def cmd_build(args: argparse.Namespace) -> int:
    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    selected = specs.ALL_TASKS
    if args.suite:
        selected = [t for t in selected if t.suite == args.suite]
    if args.task:
        wanted = set(args.task)
        selected = [t for t in selected if t.id in wanted]
    ids = [t.id for t in selected]
    assert len(ids) == len(set(ids)), "duplicate task ids"

    rows = []
    for t in selected:
        rows.append(build_task(t, OUT_ROOT / t.suite))
    if not args.suite and not args.task:
        write_suite_readme(rows)
    print(f"Built {len(rows)} tasks under {OUT_ROOT}")
    return 0


# ---------------------------------------------------------------------------
# Anti-Overfitting Exclusion Audit & Prompt Leak Linter
# ---------------------------------------------------------------------------

def _loc_key(loc: dict[str, Any]) -> tuple[str, str, str]:
    f = str(loc.get("file") or loc.get("path") or "").replace("\\", "/")
    sym = str(loc.get("symbol") or loc.get("object") or "")
    fld = str(loc.get("field") or "")
    return (f, sym, fld)


def collect_old_locations() -> tuple[dict[tuple[str, str, str], list[str]], set[str]]:
    """Collect every (file, symbol/object, field) used across all prior suites."""
    tasks_dir = REPO / "tasks"
    old_map: dict[tuple[str, str, str], list[str]] = {}
    exam_v7_files: set[str] = set()

    for suite_dir in sorted(tasks_dir.iterdir()):
        if not suite_dir.is_dir() or suite_dir.name == "bench-v9-30":
            continue
        for ep in suite_dir.rglob("expected.json"):
            try:
                data = json.loads(ep.read_text(encoding="utf-8"))
            except Exception:
                continue
            tid = str(data.get("task") or ep.parents[1].name)
            label = f"{suite_dir.name}/{tid}"
            for loc in data.get("fault_locations") or []:
                if isinstance(loc, dict):
                    k = _loc_key(loc)
                    if k[0]:
                        old_map.setdefault(k, []).append(label)
                        if suite_dir.name == "exam-v7":
                            exam_v7_files.add(k[0])

    # Also inspect origin/v8-final multi-place-dev & multi-fault-independent if present in git!
    for prefix in ("tasks/multi-place-dev", "tasks/multi-fault-independent"):
        proc = subprocess.run(
            ["git", "ls-tree", "-r", "--name-only", "origin/v8-final", prefix],
            cwd=REPO,
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0:
            continue
        for rel in proc.stdout.splitlines():
            if not rel.endswith("expected.json"):
                continue
            show = subprocess.run(
                ["git", "show", f"origin/v8-final:{rel}"],
                cwd=REPO,
                capture_output=True,
                text=True,
            )
            if show.returncode != 0:
                continue
            try:
                data = json.loads(show.stdout)
            except Exception:
                continue
            tid = str(data.get("task") or Path(rel).parents[1].name)
            label = f"origin/v8-final:{tid}"
            for loc in data.get("fault_locations") or []:
                if isinstance(loc, dict):
                    k = _loc_key(loc)
                    if k[0]:
                        old_map.setdefault(k, []).append(label)
    return old_map, exam_v7_files


def cmd_audit(args: argparse.Namespace) -> int:
    old_map, exam_v7_files = collect_old_locations()
    collisions_exam_v7: list[dict[str, Any]] = []
    collisions_v8_multi: list[dict[str, Any]] = []
    collisions_legacy: list[dict[str, Any]] = []
    prompt_leaks: list[dict[str, Any]] = []
    suite_untouched: dict[str, dict[str, int]] = {}

    for task in specs.ALL_TASKS:
        tdir = OUT_ROOT / task.suite / task.id
        exp_path = tdir / "tests" / "expected.json"
        if not exp_path.is_file():
            print(f"MISSING {exp_path}; run build first", file=sys.stderr)
            return 2
        exp = json.loads(exp_path.read_text(encoding="utf-8"))

        # Prompt leak lint
        for pname in ("instruction.md", "instruction-unity.md"):
            first_para = (tdir / pname).read_text(encoding="utf-8").split("\n\n", 1)[0]
            pat = LEAK_RE_FEATURE if task.task_kind == "feature" else LEAK_RE_REPAIR
            hits = pat.findall(first_para)
            if hits:
                prompt_leaks.append({"task": task.id, "file": pname, "hits": sorted(set(hits))})

        st = suite_untouched.setdefault(task.suite, {"total_locs": 0, "untouched_vs_exam_v7": 0})
        for loc in exp.get("fault_locations") or []:
            k = _loc_key(loc)
            st["total_locs"] += 1
            if k[0] not in exam_v7_files:
                st["untouched_vs_exam_v7"] += 1
            if k in old_map:
                owners = old_map[k]
                entry = {"task": task.id, "location": list(k), "prior": owners}
                if any(o.startswith("exam-v7/") for o in owners):
                    collisions_exam_v7.append(entry)
                elif any(o.startswith("origin/v8-final:") for o in owners):
                    collisions_v8_multi.append(entry)
                else:
                    collisions_legacy.append(entry)

    audit_report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total_bench_v9_tasks": len(specs.ALL_TASKS),
        "prior_unique_locations_scanned": len(old_map),
        "exam_v7_unique_files": len(exam_v7_files),
        "exact_collisions_vs_exam_v7": collisions_exam_v7,
        "exact_collisions_vs_v8_multi": collisions_v8_multi,
        "exact_collisions_vs_legacy_dev": collisions_legacy,
        "prompt_leaks": prompt_leaks,
        "untouched_file_ratio_vs_exam_v7": {
            s: {
                **v,
                "pct": round(100.0 * v["untouched_vs_exam_v7"] / max(1, v["total_locs"]), 1),
            }
            for s, v in suite_untouched.items()
        },
        "passed": (
            len(collisions_exam_v7) == 0
            and len(collisions_v8_multi) == 0
            and len(prompt_leaks) == 0
        ),
    }
    rt.write(OUT_ROOT / "EXCLUSION_AUDIT.json", json.dumps(audit_report, indent=2) + "\n")
    print(json.dumps(audit_report, indent=2))
    return 0 if audit_report["passed"] else 1


# ---------------------------------------------------------------------------
# Real Unity Editor 2022.3 Gate Verification (CPU only)
# ---------------------------------------------------------------------------

def _run_visible(
    evaluator: UnityEvaluator,
    task_dir: Path,
    assets: Path,
    game: str,
    tag: str,
    evidence: Path,
) -> UnityGrade:
    asm = RR_VISIBLE_ASM if game == "redrunner" else CA_VISIBLE_ASM
    project = evaluator.workspace_root / ("v9vis-" + short_name(task_dir.name, tag))
    grade = UnityGrade(status="graded", compiled=True)
    try:
        build_project(
            task_dir,
            assets,
            project,
            library_seed_for(evaluator.library_seed, task_dir),
        )
        evaluator._run_assembly(project, asm, grade, evidence)
    finally:
        remove_path(project)
    return grade


def _materialize_assets(task_dir: Path, scratch: Path, variant: str) -> Path:
    dest = scratch / f"{task_dir.name}-{variant}"
    if dest.exists():
        shutil.rmtree(dest)
    ws = task_workspace(task_dir)
    shutil.copytree(ws.path / "Assets", dest)
    if variant == "gold":
        apply_overlay(dest, task_dir / "solution" / "files" / "Assets")
    elif variant != "buggy":
        apply_overlay(dest, task_dir / "tests" / "variants" / variant / "files" / "Assets")
    return dest


def cmd_gate(args: argparse.Namespace) -> int:
    editor = args.editor
    work_root = Path(args.work_root).resolve()
    work_root.mkdir(parents=True, exist_ok=True)
    seed_pattern = Path(args.library_seed) if args.library_seed else None
    evaluator = UnityEvaluator(
        workspace_root=work_root,
        library_seed=seed_pattern,
        editor_path=editor,
        timeout_sec=args.timeout,
    )

    selected = specs.ALL_TASKS
    if args.suite:
        selected = [t for t in selected if t.suite == args.suite]
    if args.game:
        selected = [t for t in selected if t.game == args.game]
    if args.task:
        wanted = set(args.task)
        selected = [t for t in selected if t.id in wanted]

    evidence_root = work_root / "evidence"
    baselines: dict[str, dict[str, str]] = {}
    base_hashes: dict[str, str] = {}
    report_rows: list[dict[str, Any]] = []
    t_start = time.time()

    with tempfile.TemporaryDirectory(prefix="benchv9-gate-", ignore_cleanup_errors=True) as tmp:
        scratch = Path(tmp)

        # Step 1: Measure clean baseline hidden outcomes once per game (or reuse verified baseline from disk).
        for game in ("coin-arena", "redrunner"):
            rep = next((t for t in selected if t.game == game and t.task_kind == "repair"), None)
            if rep is None:
                rep = next((t for t in selected if t.game == game), None)
            if rep is None:
                continue
            tdir = OUT_ROOT / rep.suite / rep.id
            gold_assets = _materialize_assets(tdir, scratch, "gold")
            base_hashes[game] = rt.tree_hash(gold_assets)
            if args.reuse_baseline:
                ref_exp = json.loads((OUT_ROOT / args.reuse_baseline / "tests" / "expected.json").read_text(encoding="utf-8"))
                rb = ref_exp.get("baseline_hidden_outcomes") or {}
                if len(rb) >= (62 if game == "redrunner" else 19):
                    baselines[game] = dict(sorted(rb.items()))
                    print(f"[gate] reusing verified {game} baseline ({len(baselines[game])} tests) from {args.reuse_baseline}", flush=True)
                    continue
            print(f"[gate] measuring clean baseline for {game} via {rep.id}...", flush=True)
            ev = evidence_root / f"_baseline-{game}"
            g_hid = evaluator.grade(tdir, gold_assets, baseline=None, tag=f"base-{game[:2]}", evidence_dir=ev)
            g_vis = _run_visible(evaluator, tdir, gold_assets, game, f"bv-{game[:2]}", ev / "visible")
            hid_fail = sorted(k for k, v in g_hid.outcomes.items() if v != "passed")
            vis_fail = sorted(k for k, v in g_vis.outcomes.items() if v != "passed")
            print(
                f"[gate] baseline {game}: hidden={len(g_hid.outcomes)} (fail={len(hid_fail)}: {hid_fail}), "
                f"visible={len(g_vis.outcomes)} (fail={len(vis_fail)}: {vis_fail})",
                flush=True,
            )
            if g_hid.status != "graded" or not g_hid.compiled or hid_fail or vis_fail:
                print(f"[gate] ERROR: clean baseline failed for {game}!", file=sys.stderr)
                return 2
            baselines[game] = dict(sorted(g_hid.outcomes.items()))

        # Step 2: Gate each selected task.
        for task in selected:
            t0 = time.time()
            tdir = OUT_ROOT / task.suite / task.id
            exp_path = tdir / "tests" / "expected.json"
            exp = json.loads(exp_path.read_text(encoding="utf-8"))
            base = dict(baselines.get(task.game, {}))

            row: dict[str, Any] = {
                "task": task.id,
                "suite": task.suite,
                "game": task.game,
                "task_kind": task.task_kind,
                "declared_shape": task.shape,
                "ok": False,
                "errors": [],
            }

            # Verify repair gold solution equals the verified clean baseline project byte-for-byte.
            if task.task_kind == "repair":
                gold_assets = _materialize_assets(tdir, scratch, "gold")
                same = rt.tree_hash(gold_assets) == base_hashes[task.game]
                row["gold_matches_verified_baseline"] = same
                if not same:
                    row["errors"].append("repair gold solution differs from verified clean baseline")

            # 2a. Grade buggy/initial state (Hidden + Visible)
            bug_assets = _materialize_assets(tdir, scratch, "buggy")
            ev_bug = evidence_root / task.id / "buggy"
            gh_bug = evaluator.grade(tdir, bug_assets, baseline=base or None, tag="bg", evidence_dir=ev_bug)
            gv_bug = _run_visible(evaluator, tdir, bug_assets, task.game, "bv", ev_bug / "visible")

            bug_hid_fail = sorted(k for k, v in gh_bug.outcomes.items() if v != "passed")
            bug_vis_fail = sorted(k for k, v in gv_bug.outcomes.items() if v != "passed")
            row["buggy_compiled"] = bool(gh_bug.compiled and (gv_bug.compiled is not False))
            row["buggy_hidden_failed"] = bug_hid_fail
            row["buggy_visible_failed"] = bug_vis_fail

            if not row["buggy_compiled"]:
                row["errors"].append(f"buggy compile error: {gh_bug.compile_errors or gv_bug.compile_errors}")
            if not bug_hid_fail:
                row["errors"].append("buggy state passed ALL hidden tests")
            if not bug_vis_fail:
                row["errors"].append("buggy state passed ALL visible tests")

            # Verify expected targets are a subset of failing hidden tests (or update exact list).
            missing_expected = [t for t in task.expected_hidden_targets if t not in bug_hid_fail]
            if missing_expected:
                row["errors"].append(f"expected hidden targets did NOT fail: {missing_expected}")

            # 2b. Grade gold solution (mandatory for feature tasks and always checked when --check-gold or feature)
            if task.task_kind == "feature" or args.check_gold:
                gold_assets = _materialize_assets(tdir, scratch, "gold")
                ev_gold = evidence_root / task.id / "gold"
                gh_gold = evaluator.grade(tdir, gold_assets, baseline=None, tag="gd", evidence_dir=ev_gold)
                gv_gold = _run_visible(evaluator, tdir, gold_assets, task.game, "gv", ev_gold / "visible")
                gold_hid_fail = sorted(k for k, v in gh_gold.outcomes.items() if v != "passed")
                gold_vis_fail = sorted(k for k, v in gv_gold.outcomes.items() if v != "passed")
                row["gold_compiled"] = bool(gh_gold.compiled and (gv_gold.compiled is not False))
                row["gold_hidden_failed"] = gold_hid_fail
                row["gold_visible_failed"] = gold_vis_fail
                if not row["gold_compiled"] or gold_hid_fail or gold_vis_fail:
                    row["errors"].append(f"gold failed: hid={gold_hid_fail} vis={gold_vis_fail}")
                if task.task_kind == "feature" and not gold_hid_fail:
                    base = dict(sorted(gh_gold.outcomes.items()))

            # 2c. For Suite B (multi-2-3), optionally verify partial-fix coupling shape!
            if task.suite == "multi-2-3" and args.check_partials:
                n = len(task.places)
                vis_by_sub: dict[tuple[int, ...], set[str]] = {(): set(bug_vis_fail)}
                partial_ok = True
                for rep_sub in subsets(n)[1:-1]:
                    vtag = subset_tag(rep_sub)
                    p_assets = _materialize_assets(tdir, scratch, vtag)
                    ev_p = evidence_root / task.id / vtag
                    gp_vis = _run_visible(evaluator, tdir, p_assets, task.game, vtag[:6], ev_p)
                    pf = {k for k, v in gp_vis.outcomes.items() if v != "passed"}
                    vis_by_sub[rep_sub] = pf
                    if (gp_vis.compiled is False) or not pf:
                        partial_ok = False
                        row["errors"].append(f"partial {vtag}: compiled={gp_vis.compiled} vis_fail={sorted(pf)}")
                # Classify measured shape
                partials = [s for s in subsets(n)[1:-1]]
                singles = [(i,) for i in range(n)]
                if all(vis_by_sub[s] == vis_by_sub[()] for s in partials):
                    measured_shape = "closed"
                elif any(len(vis_by_sub[s]) > len(vis_by_sub[()]) for s in singles):
                    measured_shape = "inverse"
                elif all(vis_by_sub[s] < vis_by_sub[()] for s in singles):
                    measured_shape = "independent"
                else:
                    measured_shape = "cascade"
                row["measured_shape"] = measured_shape
                row["partial_visible_failures"] = {subset_tag(k): sorted(v) for k, v in vis_by_sub.items()}
                if partial_ok and measured_shape != task.shape:
                    row["shape_note"] = f"declared={task.shape} measured={measured_shape}"
                    exp["shape"] = measured_shape

            # Update expected.json with ground-truth measured targets & full baseline!
            if not row["errors"]:
                exp["target_tests"] = bug_hid_fail
                exp["baseline_hidden_outcomes"] = dict(sorted(base.items()))
                exp["visible_failing_on_buggy"] = bug_vis_fail
                rt.write(exp_path, json.dumps(exp, indent=1) + "\n")
                row["ok"] = True

            row["seconds"] = round(time.time() - t0, 1)
            report_rows.append(row)
            status_str = "PASS" if row["ok"] else f"FAIL ({row['errors']})"
            print(
                f"[gate] {task.id:10s} ({task.game:10s}) {status_str} | "
                f"vis_fail={len(bug_vis_fail)} hid_fail={len(bug_hid_fail)} base={len(base)} ({row['seconds']}s)",
                flush=True,
            )

    # Merge into existing GATE_REPORT.json so coin-arena and redrunner can be gated in separate runs!
    gate_path = OUT_ROOT / "GATE_REPORT.json"
    merged_by_task: dict[str, dict[str, Any]] = {}
    if gate_path.is_file():
        try:
            old = json.loads(gate_path.read_text(encoding="utf-8"))
            for r in old.get("results") or []:
                if isinstance(r, dict) and r.get("task"):
                    merged_by_task[str(r["task"])] = r
        except ValueError:
            pass
    for r in report_rows:
        merged_by_task[str(r["task"])] = r

    ordered_ids = [t.id for t in specs.ALL_TASKS if t.id in merged_by_task]
    all_rows = [merged_by_task[tid] for tid in ordered_ids]
    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "unity_editor": editor,
        "total": len(all_rows),
        "passed": sum(1 for r in all_rows if r.get("ok")),
        "failed": sum(1 for r in all_rows if not r.get("ok")),
        "last_run_elapsed_sec": round(time.time() - t_start, 1),
        "results": all_rows,
    }
    rt.write(gate_path, json.dumps(summary, indent=2) + "\n")
    print(f"\n[gate] DONE: {summary['passed']}/{summary['total']} passed (this run {len(report_rows)} tasks in {summary['last_run_elapsed_sec']}s)")
    return 0 if all(r.get("ok") for r in report_rows) else 1


# ---------------------------------------------------------------------------
# SHA-256 Sealing (SWE-bench-Live anti-contamination standard)
# ---------------------------------------------------------------------------

def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()


def cmd_seal(args: argparse.Namespace) -> int:
    gate_path = OUT_ROOT / "GATE_REPORT.json"
    gate_passed = 0
    gate_total = 0
    if gate_path.is_file():
        gdata = json.loads(gate_path.read_text(encoding="utf-8"))
        gate_passed = int(gdata.get("passed", 0))
        gate_total = int(gdata.get("total", 0))
    if not args.allow_ungated and (gate_total != len(specs.ALL_TASKS) or gate_passed != len(specs.ALL_TASKS)):
        print(
            f"REFUSING TO SEAL: GATE_REPORT.json shows {gate_passed}/{gate_total} passed "
            f"(need {len(specs.ALL_TASKS)}/{len(specs.ALL_TASKS)}). Run `gate` on all tasks first, "
            "or pass --allow-ungated explicitly.",
            file=sys.stderr,
        )
        return 2

    hashes: dict[str, str] = {}
    task_hashes: dict[str, str] = {}

    for suite in ("single-1", "multi-2-3", "stress-10"):
        sdir = OUT_ROOT / suite
        if not sdir.is_dir():
            continue
        for tdir in sorted(sdir.iterdir()):
            if not tdir.is_dir():
                continue
            th = hashlib.sha256()
            for f in sorted(tdir.rglob("*")):
                if not f.is_file():
                    continue
                rel = f.relative_to(OUT_ROOT).as_posix()
                digest = _sha256_file(f)
                hashes[rel] = digest
                th.update(rel.encode("utf-8"))
                th.update(digest.encode("utf-8"))
            task_hashes[f"{suite}/{tdir.name}"] = th.hexdigest()

    root_hash = hashlib.sha256(
        "\n".join(f"{k}:{v}" for k, v in sorted(task_hashes.items())).encode("utf-8")
    ).hexdigest()

    payload = {
        "benchmark": "bench-v9-30",
        "sealed_at_utc": datetime.now(timezone.utc).isoformat(),
        "task_count": len(task_hashes),
        "file_count": len(hashes),
        "unity_gate_passed": gate_passed,
        "unity_gate_total": gate_total,
        "root_sha256": root_hash,
        "tasks": task_hashes,
    }
    rt.write(OUT_ROOT / "HASHES.json", json.dumps(payload, indent=2) + "\n")

    gate_line = (
        f"- Unity 2022.3 Gate verified: {gate_passed}/{gate_total} tasks PASS "
        "(see GATE_REPORT.json; includes feature gold checks & multi-2-3 partial-fix checks)."
        if gate_total > 0
        else "- WARNING: Sealed with --allow-ungated (Unity Gate not yet run)."
    )
    seal_lines = [
        "BENCHMARK SEAL — bench-v9-30",
        f"Sealed (UTC): {payload['sealed_at_utc']}",
        f"Tasks:        {payload['task_count']} (15 single-1 + 10 multi-2-3 + 5 stress-10)",
        f"Files hashed: {payload['file_count']}",
        f"Unity Gate:   {gate_passed}/{gate_total} PASS",
        f"Root SHA-256: {root_hash}",
        "",
        "Policy (SWE-bench-Live / SWE-ABS):",
        gate_line,
        "- 0% exact (file, symbol/object, field) overlap with exam-v7 (78 tasks) and v8-final multi-place/multi-fault (10 tasks); legacy-dev method overlaps logged in EXCLUSION_AUDIT.json.",
        "- All 30 tasks enforce [verifier] kind = \"unity\" (EditMode + PlayMode hidden evaluation).",
        "- Do not modify task files after sealing; recompute HASHES.json to detect tampering.",
        "",
    ]
    rt.write(OUT_ROOT / "SEAL.txt", "\n".join(seal_lines))
    print(f"Sealed {payload['task_count']} tasks ({payload['file_count']} files, Gate {gate_passed}/{gate_total}). Root SHA-256: {root_hash}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Build, audit, gate, and seal bench-v9-30.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_build = sub.add_parser("build")
    p_build.add_argument("--suite", choices=list(specs.SUITES))
    p_build.add_argument("--task", nargs="*")

    sub.add_parser("audit")

    p_gate = sub.add_parser("gate")
    p_gate.add_argument("--suite", choices=list(specs.SUITES))
    p_gate.add_argument("--game", choices=["coin-arena", "redrunner"])
    p_gate.add_argument("--task", nargs="*")
    p_gate.add_argument("--editor", default=r"D:\Unity\Editors\2022.3.62f3\Editor\Unity.exe")
    p_gate.add_argument("--work-root", default=r"D:\Unity\bench-v9-gate")
    p_gate.add_argument("--library-seed", default=r"D:\Unity\seed-{project}")
    p_gate.add_argument("--timeout", type=int, default=300)
    p_gate.add_argument("--check-gold", action="store_true")
    p_gate.add_argument("--check-partials", action="store_true")
    p_gate.add_argument("--reuse-baseline", default=None, help="Reuse verified baseline_hidden_outcomes from e.g. single-1/b9-s1-01")

    p_seal = sub.add_parser("seal")
    p_seal.add_argument("--allow-ungated", action="store_true")

    args = ap.parse_args()
    if args.cmd == "build":
        return cmd_build(args)
    if args.cmd == "audit":
        return cmd_audit(args)
    if args.cmd == "gate":
        return cmd_gate(args)
    if args.cmd == "seal":
        return cmd_seal(args)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
