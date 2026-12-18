"""scripts/free_tasks.py: free requests built as RedRunner tasks, their run config and report."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))

import free_tasks as ft  # noqa: E402
import redrunner_tasks as rt  # noqa: E402

# The keys scripts/redrunner_tasks.py build_task writes; the run report reads them.
BUILD_TASK_KEYS = {
    "task",
    "split",
    "family",
    "kind",
    "difficulty",
    "target_tests",
    "target_keypoints",
    "fault_locations",
    "also_acceptable_locations",
    "alternative_fix",
    "alternative_note",
    "near_misses",
    "near_miss_note",
    "pair",
    "report",
}
SAMPLES = sorted(p.name for p in ft.SOURCES.iterdir() if (p / "request.json").is_file())


def write_request(
    root: Path, rid: str, data: dict, files: dict[str, str] | None = None
) -> Path:
    folder = root / rid
    folder.mkdir(parents=True)
    (folder / "request.json").write_text(
        json.dumps({"id": rid, **data}), encoding="utf-8"
    )
    for rel, body in (files or {}).items():
        (folder / rel).parent.mkdir(parents=True, exist_ok=True)
        (folder / rel).write_text(body, encoding="utf-8")
    return folder


# --- text edits -----------------------------------------------------------------------------------


def test_one_paragraph_joins_lines_and_blank_lines():
    assert ft.one_paragraph("Make it\n\n  jump   higher.\n") == "Make it jump higher."


def test_override_spec_changes_only_the_named_values():
    text = ft.read_text(ft.BASE / ft.SPEC_FILE)
    out = ft.override_spec(text, {"JumpRiseMax": "7.2f"})
    assert "public const float JumpRiseMax = 7.2f;" in out
    assert "public const float JumpRiseMin = 4.2f;" in out
    assert len(out.splitlines()) == len(text.splitlines())
    with pytest.raises(ft.RequestError):
        ft.override_spec(text, {"NoSuchValue": "1f"})


def test_remove_tests_one_line_and_multi_line_methods():
    visible = ft.read_text(ft.BASE / ft.VISIBLE_FILE)
    out = ft.remove_tests(visible, ["Jump_OnlyFromGround"], what="visible")
    assert "Jump_OnlyFromGround" not in out
    assert set(ft.test_names(visible)) - set(ft.test_names(out)) == {
        "Jump_OnlyFromGround"
    }
    hidden = ft.read_text(ft.HIDDEN / ft.HIDDEN_FILE)
    out = ft.remove_tests(hidden, ["BlockHazards_KillOnContact"], what="hidden")
    assert "BlockHazards_KillOnContact" not in out
    assert out.count("{") == out.count("}")
    assert "BlockCoins_CollectedOnce" in out and "Hazard_HarmlessWithoutContact" in out
    with pytest.raises(ft.RequestError):
        ft.remove_tests(visible, ["No_Such_Test"], what="visible")


def test_replace_once_keeps_crlf_and_refuses_ambiguous_text():
    text = "a\r\nb\r\nb\r\n"
    assert ft.replace_once(text, "a\n", "x\n", what="t") == "x\r\nb\r\nb\r\n"
    with pytest.raises(ft.RequestError):
        ft.replace_once(text, "b", "c", what="t")
    with pytest.raises(ft.RequestError):
        ft.replace_once(text, "zzz", "c", what="t")


def test_script_meta_is_fixed_by_the_path():
    assert ft.script_meta("Assets/Tests/Visible/A.cs") == ft.script_meta(
        "Assets/Tests/Visible/A.cs"
    )
    assert ft.script_meta("Assets/Tests/Visible/A.cs") != ft.script_meta(
        "Assets/Tests/Visible/B.cs"
    )


# --- requests -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "rid, data, why",
    [
        ("bad-id", {"level": "A", "request": "Make it faster please."}, "id"),
        ("free-x1", {"level": "C", "request": "Make it faster please."}, "level"),
        ("free-x2", {"level": "A", "request": "short"}, "short"),
        (
            "free-x3",
            {"level": "A", "request": "Make it faster please.", "targets": ["T"]},
            "level A",
        ),
        (
            "free-x4",
            {"level": "B", "request": "Make it faster please.", "targets": ["T"]},
            "sample solution",
        ),
        (
            "free-x5",
            {
                "level": "B",
                "request": "Make it faster please.",
                "solution": [{"path": "Assets/a.cs", "old": "a", "new": "b"}],
            },
            "target",
        ),
        (
            "free-x6",
            {
                "level": "B",
                "request": "Make it faster please.",
                "targets": ["T"],
                "solution": [
                    {"path": "Assets/Tests/TestKit/Spec.cs", "old": "a", "new": "b"}
                ],
            },
            "Assets/Tests",
        ),
        (
            "free-x7",
            {
                "level": "B",
                "request": "Make it faster please.",
                "targets": ["T"],
                "solution": [{"path": "../x.cs", "old": "a", "new": "b"}],
            },
            "under Assets",
        ),
        (
            "free-x8",
            {
                "level": "A",
                "request": "Make it faster please.",
                "spec": {"RunSpeed": "6"},
            },
            "float literals",
        ),
        (
            "free-x9",
            {"level": "A", "request": "Make it faster please.", "extra": 1},
            "unknown keys",
        ),
    ],
)
def test_load_request_refuses_malformed_requests(tmp_path, rid, data, why):
    folder = write_request(tmp_path, rid, data)
    with pytest.raises(ft.RequestError, match=why):
        ft.load_request(folder)


def test_level_a_request_targets_every_hidden_test(tmp_path):
    folder = write_request(
        tmp_path, "free-ok", {"level": "A", "request": "Make the saws\n\nred."}
    )
    exp = ft.build_request(ft.load_request(folder), tmp_path / "out")
    assert exp["target_tests"] == ["*"]
    assert exp["report"] == "Make the saws red."
    assert not (
        tmp_path / "out" / "free-ok" / "workspace"
    ).exists()  # the original game


def test_relax_of_an_unknown_test_is_refused(tmp_path):
    folder = write_request(
        tmp_path,
        "free-relax",
        {"level": "A", "request": "Make it faster please.", "relax": ["Nope"]},
    )
    with pytest.raises(ft.RequestError, match="do not exist"):
        ft.build_request(ft.load_request(folder), tmp_path / "out")


# --- the sample requests ----------------------------------------------------------------------------


def test_there_are_samples_of_both_levels():
    levels = {ft.load_request(ft.SOURCES / rid).level for rid in SAMPLES}
    assert levels == {"A", "B"}


@pytest.mark.parametrize("rid", SAMPLES)
def test_sample_builds_like_the_other_task_sets(tmp_path, rid):
    req = ft.load_request(ft.SOURCES / rid)
    out = tmp_path / "out"
    exp = ft.build_request(req, out)
    dest = out / rid
    assert BUILD_TASK_KEYS <= set(exp)
    assert exp["free"]["source_hash"] == ft.source_hash(req)
    for rel in (
        "task.toml",
        "workspace.json",
        "instruction.md",
        "instruction-unity.md",
        "tests/test.sh",
        "environment/Dockerfile",
        "tests/expected.json",
    ):
        assert (dest / rel).is_file(), rel
    # The harness reads the instruction up to its first blank line as the report.
    first = (
        (dest / "instruction-unity.md").read_text(encoding="utf-8").split("\n\n", 1)[0]
    )
    assert first == "Request: " + req.request
    # Only test files differ from the game in the agent's project.
    overlay = dest / "workspace"
    if overlay.is_dir():
        for p in overlay.rglob("*"):
            if p.is_file():
                assert p.relative_to(overlay).as_posix().startswith("Assets/Tests/"), p
    hidden = ft.read_text(dest / "tests" / "hidden" / "Assets" / ft.HIDDEN_FILE)
    visible_path = overlay / ft.VISIBLE_FILE
    visible = (
        ft.read_text(visible_path)
        if visible_path.is_file()
        else ft.read_text(ft.BASE / ft.VISIBLE_FILE)
    )
    for name in req.relax:
        assert name not in ft.test_names(hidden) and name not in ft.test_names(visible)
    for file in req.visible_files:
        assert (overlay / ft.VISIBLE_DIR / file.name).is_file()
        assert (overlay / ft.VISIBLE_DIR / (file.name + ".meta")).is_file()
    for file in req.hidden_files:
        assert (
            dest / "tests" / "hidden" / "Assets" / ft.HIDDEN_DIR / (file.name + ".meta")
        ).is_file()
    if req.level == "B":
        files = sorted(
            p for p in (dest / "solution" / "files").rglob("*") if p.is_file()
        )
        assert files
        for p in files:
            rel = p.relative_to(dest / "solution" / "files").as_posix()
            assert p.read_bytes() != (ft.BASE / rel).read_bytes()
    else:
        assert not (dest / "solution" / "files").exists()


@pytest.mark.parametrize("rid", SAMPLES)
def test_a_rebuild_writes_the_same_bytes(tmp_path, rid):
    req = ft.load_request(ft.SOURCES / rid)
    ft.build_request(req, tmp_path / "a")
    ft.build_request(req, tmp_path / "b")
    assert rt.tree_hash(tmp_path / "a" / rid) == rt.tree_hash(tmp_path / "b" / rid)


@pytest.mark.parametrize("rid", SAMPLES)
def test_the_committed_build_is_current(rid):
    """tasks/free/<ID> is what `build` writes from tasks/free-requests/<ID> today."""
    req = ft.load_request(ft.SOURCES / rid)
    assert ft.built_hash(ft.TASKS / rid) == ft.source_hash(
        req
    ), f"run: python scripts/free_tasks.py build {rid}"


def test_sample_tasks_load_as_a_local_dataset(tmp_path, monkeypatch):
    from frognano.datasets.local_harbor import load_local_harbor

    tasks = load_local_harbor("local:" + str(ft.TASKS), task_ids=("free-b-jump-high",))
    assert [t["instance_id"] for t in tasks] == ["free-b-jump-high"]
    assert tasks[0]["verifier_kind"] == "unity"


def test_reference_solution_of_level_a_is_the_starting_project(tmp_path, monkeypatch):
    from frognano.datasets.workspace import task_workspace
    from frognano.unity.grading import solved_assets

    task_dir = ft.TASKS / "free-a-mace-slow"
    solved = solved_assets(task_dir, tmp_path)
    assert rt.tree_hash(solved) == rt.tree_hash(
        task_workspace(task_dir).path / "Assets"
    )


# --- running --------------------------------------------------------------------------------------


def test_cell_config_sets_the_one_task(tmp_path):
    from frognano.config import load_config

    text = ft.cell_config(ft.CONFIG.read_text(encoding="utf-8"), "free-b-jump-high")
    path = tmp_path / "config.yaml"
    path.write_text(text, encoding="utf-8")
    cfg = load_config(path)
    assert list(cfg.task_ids) == ["free-b-jump-high"]
    assert str(cfg.dataset).endswith("tasks/free")
    assert (
        cfg.unity.enabled
        and cfg.unity.pretest
        and not cfg.unity.consistency
        and not cfg.unity.pass_note
    )


def test_free_config_has_the_a2_exam_settings():
    """Same agent settings as the A2 arm of the exams; only where it reads and writes differs."""
    import yaml

    free = yaml.safe_load(ft.CONFIG.read_text(encoding="utf-8"))
    a2 = yaml.safe_load(
        (REPO / "configs" / "v5-heldout-a2.yaml").read_text(encoding="utf-8")
    )
    for key in ("dataset", "task_ids", "output_dir"):
        free.pop(key), a2.pop(key)
    for section in ("unity", "unity_grading"):
        free[section].pop("workspace_root"), a2[section].pop("workspace_root")
    assert free == a2


def test_run_env_uses_its_own_ports_and_tasks():
    env = ft.run_env({"PATH": "x"})
    assert env["FROGNANO_UNITY_PORTS"] == ft.FREE_PORTS
    assert env["FROGNANO_LOCAL_TASKS"] == "tasks/free"
    assert env["PYTHONIOENCODING"] == "utf-8"
    assert env["FROGNANO_GPU_TEMP_PAUSE_C"] == "75"


def test_level_b_run_needs_a_passing_check(monkeypatch, capsys):
    monkeypatch.setattr(ft, "load_check", lambda task_dir: None)
    code = ft.main(["run", "free-b-jump-high", "--dry-run"])
    assert code == 2
    assert "check" in capsys.readouterr().err


# --- the report -----------------------------------------------------------------------------------


def fake_run(
    root: Path, task: str, *, grade: dict, prefab_edit: tuple[str, str] | None
) -> Path:
    run_dir = root / "rescue" / "qwen3.5-4b" / "F4"
    traj_dir = run_dir / "trajectories" / task
    kept = traj_dir / "assets_seed-0"
    kept.mkdir(parents=True)
    if prefab_edit:
        text = ft.read_text(ft.BASE / "Assets/Prefabs/RedRunner.prefab").replace(
            *prefab_edit
        )
        (kept / "Prefabs").mkdir()
        (kept / "Prefabs" / "RedRunner.prefab").write_text(
            text, encoding="utf-8", newline=""
        )
    (kept / ft.DIFF_FILE).write_text(
        json.dumps({"format": 1, "deleted": []}), encoding="utf-8"
    )
    traj = {
        "instance_id": task,
        "seed": 0,
        "exit_reason": "agent",
        "n_steps": 12,
        "final_message": "Raised m_JumpStrength to 14.",
        "messages": [],
        "steps": [],
        "leaf_extension": {"final_assets": "assets_seed-0"},
        "unity_grade": grade,
    }
    (traj_dir / "trajectory_seed-0.json").write_text(json.dumps(traj), encoding="utf-8")
    row = {
        "instance_id": task,
        "seed": 0,
        "attempt": 1,
        "status": "completed",
        "reward": grade.get("reward", 0.0),
        "exit_reason": "agent",
        "timings": {"total_sec": 300},
    }
    (run_dir / "results.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
    (run_dir / "config.json").write_text(
        json.dumps({"unity": {"open_scene": "Assets/Scenes/Play.unity"}}),
        encoding="utf-8",
    )
    (run_dir / "summary.json").write_text("{}", encoding="utf-8")
    return run_dir


def test_report_of_a_level_b_success(tmp_path, monkeypatch):
    task = "free-b-jump-high"
    grade = {
        "status": "graded",
        "reward": 1.0,
        "clean_success": True,
        "compiled": True,
        "compile_errors": [],
        "regressions": [],
        "targets": {"Jump_ReachesDesignHeight": "passed"},
        "outcomes": {
            "Jump_ReachesDesignHeight": "passed",
            "Run_FacesMoveDirection": "passed",
        },
    }
    root = tmp_path / "run"
    fake_run(
        root,
        task,
        grade=grade,
        prefab_edit=("  m_JumpStrength: 12\n", "  m_JumpStrength: 14\n"),
    )
    path = ft.write_report(ft.TASKS / task, root)
    text = path.read_text(encoding="utf-8")
    assert "ĐẠT tiêu chí" in text
    assert "-  m_JumpStrength: 12" in text and "+  m_JumpStrength: 14" in text
    assert "`Assets/Prefabs/RedRunner.prefab`" in text
    assert "Raised m_JumpStrength to 14." in text


def test_report_of_a_level_a_run_that_changed_nothing(tmp_path, monkeypatch):
    task = "free-a-mace-slow"
    grade = {
        "status": "graded",
        "reward": 1.0,
        "clean_success": True,
        "compiled": True,
        "compile_errors": [],
        "regressions": [],
        "targets": {},
        "outcomes": {"Run_FacesMoveDirection": "passed"},
    }
    root = tmp_path / "run"
    fake_run(root, task, grade=grade, prefab_edit=None)
    text = ft.write_report(ft.TASKS / task, root).read_text(encoding="utf-8")
    assert "không sửa gì" in text


def test_the_experiment_report_reads_free_tasks(tmp_path, monkeypatch):
    """run_matrix rebuilds report.md from tests/expected.json after every cell."""
    from frognano.harness.leaf_unity.report import (
        build_experiment_report,
        load_experiment_episodes,
        render_experiment_markdown,
    )

    task = "free-b-jump-high"
    grade = {
        "status": "graded",
        "reward": 0.0,
        "clean_success": False,
        "compiled": True,
        "compile_errors": [],
        "regressions": [],
        "targets": {"Jump_ReachesDesignHeight": "failed"},
        "outcomes": {"Jump_ReachesDesignHeight": "failed"},
    }
    root = tmp_path / "run"
    fake_run(
        root,
        task,
        grade=grade,
        prefab_edit=("  m_JumpStrength: 12\n", "  m_JumpStrength: 13\n"),
    )
    episodes, summaries = load_experiment_episodes(
        root, tasks_dir=ft.TASKS, base_project=ft.BASE
    )
    assert [e["task"] for e in episodes] == [task]
    render_experiment_markdown(build_experiment_report(episodes, summaries))
    text = ft.write_report(ft.TASKS / task, root).read_text(encoding="utf-8")
    assert "CHƯA ĐẠT" in text and "Jump_ReachesDesignHeight" in text


def test_smoke_turns_write_the_sample_solution_with_edit():
    req = ft.load_request(ft.SOURCES / "free-b-end-fast")
    turns = ft.smoke_turns(req)
    names = [call.function.name for turn in turns for call in turn]
    assert names == ["run_tests", "Edit", "Edit", "run_tests"]
    edit = json.loads(turns[1][0].function.arguments)
    assert edit["file_path"] == "Assets/Scripts/RedRunner/GameManager.cs"
    level_a = ft.load_request(ft.SOURCES / "free-a-mace-slow")
    assert [c.function.name for t in ft.smoke_turns(level_a) for c in t] == ["run_tests"]
