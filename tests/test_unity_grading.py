"""Unity grading of runs without Unity or Docker: config, kept Assets, the
post-run grading in the runner, and the CLI on top of the shared module."""

import importlib.util
import json
import logging
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from frognano import runner
from frognano.config import DockerConfig, EvalConfig, UnityGradingConfig, load_config
from frognano.runtimes import docker as docker_module
from frognano.runtimes.docker import DockerTaskRuntime
from frognano.unity import grading
from frognano.unity.evaluator import UnityGrade

REPO = Path(__file__).resolve().parents[1]
OUTCOMES = {"Target": "passed", "Other": "passed"}


def _config(tmp_path, **overrides):
    value = {
        "dataset": "local:tasks",
        "output_dir": str(tmp_path / "out"),
        "model": {
            "name": "model",
            "base_url": "http://model/v1",
            "api_key_env": "TEST_MODEL_KEY",
        },
        "runtime": "docker",
        "unity_grading": {"enabled": True, "workspace_root": str(tmp_path / "ws")},
    }
    value.update(overrides)
    return EvalConfig.from_dict(value)


def _task(root, name, solution="fixed"):
    """A task folder shaped like the coin-arena ones (enough for a fake Editor)."""
    task = root / name
    for relative, text in {
        "task.toml": "",
        "workspace/Assets/Scripts/Game.cs": "broken",
        "solution/files/Assets/Scripts/Game.cs": solution,
        "tests/expected.json": json.dumps({"target_tests": ["Target"]}),
    }.items():
        path = task / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return task


class FakeEvaluator:
    """Grades by the text of Scripts/Game.cs: "fixed" passes, anything else fails."""

    def __init__(self):
        self.calls = []

    def grade(self, task_dir, assets, *, baseline, tag, evidence_dir=None):
        text = (assets / "Scripts" / "Game.cs").read_text(encoding="utf-8")
        self.calls.append((task_dir.name, tag, text, baseline, evidence_dir))
        if text == "editor-error":
            return UnityGrade(status="error", notes=["Editor killed"])
        fixed = text == "fixed"
        outcomes = {"Target": "passed" if fixed else "failed", "Other": "passed"}
        return UnityGrade(
            status="graded",
            reward=1.0 if fixed else 0.0,
            clean_success=fixed,
            compiled=True,
            targets={"Target": outcomes["Target"]},
            outcomes=outcomes,
        )


# --- config ---------------------------------------------------------------------


def test_unity_grading_is_off_by_default():
    config = EvalConfig.from_dict(
        {"dataset": "d", "model": {"name": "m", "base_url": "http://m/v1"}}
    )
    assert config.unity_grading == UnityGradingConfig()
    assert config.unity_grading.enabled is False
    for name in ("local-smoke", "coin-arena-headless", "coin-arena-unity"):
        assert not load_config(REPO / "configs" / f"{name}.yaml").unity_grading.enabled


def test_unity_grading_block_is_parsed_and_checked(tmp_path):
    config = _config(
        tmp_path,
        unity_grading={
            "enabled": True,
            "workspace_root": "/w/eval",
            "library_seed": "/w/eval/_library-seed",
            "editor_path": "C:/Unity/Editor/Unity.exe",
            "timeout_sec": 120,
            "baseline": "/runs/oracle/baseline.json",
        },
    )
    assert config.unity_grading == UnityGradingConfig(
        enabled=True,
        workspace_root=Path("/w/eval"),
        library_seed=Path("/w/eval/_library-seed"),
        editor_path="C:/Unity/Editor/Unity.exe",
        timeout_sec=120,
        baseline=Path("/runs/oracle/baseline.json"),
    )
    empty = _config(tmp_path, unity_grading={"enabled": True, "baseline": ""})
    assert empty.unity_grading.baseline is None
    assert empty.unity_grading.library_seed is None
    with pytest.raises(ValueError, match="timeout_sec"):
        _config(tmp_path, unity_grading={"timeout_sec": 0})
    with pytest.raises(ValueError, match="keep_assets"):
        _config(tmp_path, unity={"enabled": True, "keep_assets": False})


def test_both_128k_presets_grade_with_unity_the_same_way(monkeypatch):
    for name in ("FROGNANO_UNITY_WORKSPACES", "UNITY_EDITOR_PATH"):
        monkeypatch.delenv(name, raising=False)
    configs = REPO / "configs"
    names = ("coin-arena-headless-128k.yaml", "coin-arena-unity-128k.yaml")
    baseline, unity = (load_config(configs / name).unity_grading for name in names)
    assert baseline == unity and baseline.enabled and baseline.baseline is None
    assert baseline.workspace_root.parts[-2:] == ("frognano-unity-workspaces", "eval")
    assert baseline.library_seed == baseline.workspace_root / "_library-seed"
    blocks = []
    for name in names:
        text = (configs / name).read_text(encoding="utf-8")
        start = text.index("# Outer verifier")
        blocks.append(text[start : text.index("\nmodel:", start)])
    assert blocks[0] == blocks[1]


# --- keeping Assets/ out of a Docker container ----------------------------------


def _docker_runtime():
    runtime = DockerTaskRuntime.__new__(DockerTaskRuntime)
    runtime.task = {"instance_id": "t1", "repo_path": "/app"}
    runtime.config = DockerConfig()
    runtime.pod_name = "local-t1-0-1"
    runtime.logger = logging.getLogger("test")
    return runtime


def _fake_docker(container, calls, *, fail=False):
    """`docker cp CONTAINER:SRC DEST` copies from the folder `container`."""

    def run(argv, **kwargs):
        calls.append(list(argv[1:]))
        if argv[1] == "cp":
            if fail:
                Path(argv[3]).mkdir(parents=True)  # a partial copy
                return subprocess.CompletedProcess(argv, 1, stdout=b"no space left")
            source = argv[2].split(":", 1)[1].lstrip("/")
            shutil.copytree(container / source, argv[3])
        return subprocess.CompletedProcess(argv, 0, stdout=b"")

    return run


def _container(tmp_path, text):
    game = tmp_path / "container" / "app" / "Assets" / "Scripts" / "Game.cs"
    game.parent.mkdir(parents=True, exist_ok=True)
    game.write_text(text, encoding="utf-8")
    return tmp_path / "container"


def test_docker_copies_a_folder_out_with_docker_cp(tmp_path, monkeypatch):
    calls = []
    container = _container(tmp_path, "fixed")
    monkeypatch.setattr(docker_module.subprocess, "run", _fake_docker(container, calls))
    runtime = _docker_runtime()
    dest = tmp_path / "out" / "assets"
    runtime.copy_from_container("/app/Assets", dest)
    assert calls == [["cp", "local-t1-0-1:/app/Assets", str(dest.absolute())]]
    assert (dest / "Scripts" / "Game.cs").read_text() == "fixed"
    with pytest.raises(FileExistsError):  # docker cp would nest it
        runtime.copy_from_container("/app/Assets", dest)
    with pytest.raises(ValueError):
        runtime.copy_from_container("app/Assets", tmp_path / "x")
    monkeypatch.setattr(
        docker_module.subprocess, "run", _fake_docker(container, [], fail=True)
    )
    with pytest.raises(RuntimeError, match="no space left"):
        runtime.copy_from_container("/app/Assets", tmp_path / "y")

    def hang(argv, **kwargs):
        raise subprocess.TimeoutExpired(argv, kwargs["timeout"])

    monkeypatch.setattr(docker_module.subprocess, "run", hang)
    with pytest.raises(TimeoutError):
        runtime.copy_from_container("/app/Assets", tmp_path / "z", timeout=1)


def test_keep_final_assets_replaces_the_earlier_copy(tmp_path, monkeypatch):
    calls = []
    container = _container(tmp_path, "first attempt")
    (container / "app" / "Assets" / "Old.cs").write_text("gone later")
    monkeypatch.setattr(docker_module.subprocess, "run", _fake_docker(container, calls))
    runtime, dest = _docker_runtime(), tmp_path / "traj" / "assets_seed-0"
    trajectory = {}
    grading.keep_final_assets(runtime, dest, trajectory)
    assert trajectory == {"final_assets": "assets_seed-0"}
    assert (dest / "Old.cs").is_file()
    (container / "app" / "Assets" / "Old.cs").unlink()
    _container(tmp_path, "second attempt")
    trajectory = {}
    grading.keep_final_assets(runtime, dest, trajectory)
    assert (dest / "Scripts" / "Game.cs").read_text() == "second attempt"
    assert not (dest / "Old.cs").exists()
    assert [p.name for p in dest.parent.iterdir()] == ["assets_seed-0"]


def test_a_failed_copy_is_recorded_and_raises_nothing(tmp_path, monkeypatch):
    container = _container(tmp_path, "x")
    dest = tmp_path / "traj" / "assets_seed-0"
    (dest / "Scripts").mkdir(parents=True)  # from an earlier attempt or run
    monkeypatch.setattr(
        docker_module.subprocess, "run", _fake_docker(container, [], fail=True)
    )
    trajectory = {}
    grading.keep_final_assets(_docker_runtime(), dest, trajectory)
    assert trajectory["final_assets"] is None
    assert "no space left" in trajectory["final_assets_error"]
    assert list(dest.parent.iterdir()) == []  # no stale copy, no partial one
    # A runtime that cannot copy out (Kubernetes): nothing kept, nothing raised.
    trajectory = {}
    grading.keep_final_assets(SimpleNamespace(task={}), dest, trajectory)
    assert trajectory["final_assets"] is None
    assert trajectory["final_assets_error"].startswith("NotImplementedError")


def _run_job_setup(tmp_path, monkeypatch, *, fail=False):
    events = []
    container = _container(tmp_path, "fixed")
    copy = _fake_docker(container, [], fail=fail)

    def docker(argv, **kwargs):
        events.append(argv[1])
        return copy(argv, **kwargs)

    class Runtime(DockerTaskRuntime):
        def __init__(self, task, config, *, run_id):
            self.task, self.config = task, config
            self.pod_name = f"local-{task['instance_id']}-{run_id}"
            self.logger = logging.getLogger("test")

        def compute_reward(self):
            events.append("verify")
            return 1.0, 'GRADE {"reward": 1.0, "clean_success": true}'

        def close(self):
            events.append("close")

    class Agent:
        def __init__(self, config):
            pass

        def run(self, environment, *, instance_id, seed, **kwargs):
            return {"instance_id": instance_id, "seed": seed, "exit_reason": "agent"}

    monkeypatch.setattr(docker_module, "DockerTaskRuntime", Runtime)
    monkeypatch.setattr(docker_module.subprocess, "run", docker)
    monkeypatch.setattr(runner, "LeafEnvironment", lambda runtime: runtime)
    monkeypatch.setattr(runner, "LeafAgent", Agent)
    task = {
        "instance_id": "t1",
        "agent_timeout_sec": 300,
        "repo_path": "/app",
        "source": {},
    }
    return task, events


def test_a_docker_run_keeps_the_final_assets(tmp_path, monkeypatch):
    task, events = _run_job_setup(tmp_path, monkeypatch)
    result = runner._run_job(_config(tmp_path), task, 0, "key")
    assert (result["status"], result["reward"], result["attempt"]) == (
        "completed",
        1.0,
        1,
    )
    assert events == ["verify", "cp", "close"]  # after grading, before closing
    folder = tmp_path / "out" / "trajectories" / "t1"
    assert (folder / "assets_seed-0" / "Scripts" / "Game.cs").read_text() == "fixed"
    trajectory = json.loads((folder / "trajectory_seed-0.json").read_text())
    assert trajectory["final_assets"] == "assets_seed-0"


def test_a_failed_copy_does_not_change_the_result(tmp_path, monkeypatch):
    task, events = _run_job_setup(tmp_path, monkeypatch, fail=True)
    result = runner._run_job(_config(tmp_path), task, 0, "key")
    assert (result["status"], result["reward"], result["attempt"]) == (
        "completed",
        1.0,
        1,
    )
    assert events == ["verify", "cp", "close"]
    trajectory = json.loads(Path(result["trajectory"]).read_text())
    assert "no space left" in trajectory["final_assets_error"]


def test_without_unity_grading_nothing_is_copied(tmp_path, monkeypatch):
    task, events = _run_job_setup(tmp_path, monkeypatch)
    config = _config(tmp_path, unity_grading={})
    result = runner._run_job(config, task, 0, "key")
    assert result["status"] == "completed" and events == ["verify", "close"]
    trajectory = json.loads(Path(result["trajectory"]).read_text())
    assert "final_assets" not in trajectory
    assert not (tmp_path / "out" / "trajectories" / "t1" / "assets_seed-0").exists()


# --- grading after the run ------------------------------------------------------


def _evaluation(tmp_path, monkeypatch, plan, *, from_config=None, **overrides):
    """run_evaluation over tasks t1 (good solution) and t2 (bad solution).

    plan[(task, seed)] = (result status, text of the kept Game.cs or None).
    Returns (summary, fake evaluator, jobs run).
    """
    tasks = tmp_path / "tasks"
    if not tasks.is_dir():
        _task(tasks, "t1")
        _task(tasks, "t2", solution="still broken")
    out = tmp_path / "out"
    evaluator, ran = FakeEvaluator(), []
    monkeypatch.setenv("TEST_MODEL_KEY", "secret")
    monkeypatch.setattr(
        runner,
        "load_dataset",
        lambda *args, **kwargs: [
            {"instance_id": name, "tests_dir": str(tasks / name / "tests")}
            for name in ("t1", "t2")
        ],
    )

    def run_job(config, task, seed, api_key, stop_event):
        name = task["instance_id"]
        ran.append((name, seed))
        status, text = plan[(name, seed)]
        folder = out / "trajectories" / name
        if text is not None:
            game = folder / f"assets_seed-{seed}" / "Scripts" / "Game.cs"
            shutil.rmtree(game.parents[1], ignore_errors=True)
            game.parent.mkdir(parents=True)
            game.write_text(text, encoding="utf-8")
        reward = 1.0 if text == "fixed" else 0.0
        if status == "completed":
            line = json.dumps({"reward": reward, "clean_success": bool(reward)})
            (folder / f"trajectory_seed-{seed}.json").write_text(
                json.dumps({"test_output": f"ok\nGRADE {line}\n"})
            )
        return {"instance_id": name, "seed": seed, "status": status, "reward": reward}

    monkeypatch.setattr(runner, "_run_job", run_job)
    monkeypatch.setattr(
        grading,
        "UnityEvaluator",
        SimpleNamespace(from_config=from_config or (lambda settings: evaluator)),
    )
    config = _config(tmp_path, seeds_per_task=3, **overrides)
    return runner.run_evaluation(config), evaluator, ran


PLAN = {
    ("t1", 0): ("completed", "fixed"),
    ("t1", 1): ("completed", "broken"),
    ("t1", 2): ("completed", None),  # nothing kept
    ("t2", 0): ("completed", "fixed"),
    ("t2", 1): ("failed", "fixed"),  # not graded
    ("t2", 2): ("completed", "fixed"),
}


def _rows(tmp_path):
    lines = (tmp_path / "out" / "unity_grades.jsonl").read_text().splitlines()
    return {(row["task"], row["seed"]): row for row in map(json.loads, lines)}


def test_the_run_is_graded_after_its_last_job(tmp_path, monkeypatch):
    summary, evaluator, _ = _evaluation(tmp_path, monkeypatch, PLAN)
    rows = _rows(tmp_path)
    assert list(rows) == sorted(PLAN)
    assert all(
        set(row) == {"task", "seed", "result_status", "headless", "unity"}
        for row in rows.values()
    )
    good = rows[("t1", 0)]
    assert good["headless"] == {
        "reward": 1.0,
        "clean_success": True,
        "regressions": None,
        "not_evaluated": None,
    }
    assert (good["unity"]["status"], good["unity"]["reward"]) == ("graded", 1.0)
    assert good["unity"]["attempts"] == 1
    assert rows[("t1", 1)]["unity"]["reward"] == 0.0
    assert rows[("t1", 2)]["unity"] == {"status": "error", "notes": [grading.NO_ASSETS]}
    assert rows[("t2", 0)]["unity"]["status"] == "error"
    assert rows[("t2", 0)]["unity"]["notes"][0].startswith(
        "reference solution does not pass every hidden test"
    )
    assert rows[("t2", 1)]["unity"]["status"] == "skipped"
    assert rows[("t2", 1)]["result_status"] == "failed"
    # Each solution graded once; t1's measured outcomes became its baseline.
    assert [c[:2] for c in evaluator.calls] == [
        ("t1", "solution-0"),
        ("t1", "seed0-0"),
        ("t1", "seed1-0"),
        ("t2", "solution-0"),
    ]
    assert all(c[3] == OUTCOMES for c in evaluator.calls[1:3])
    out = tmp_path / "out"
    assert evaluator.calls[1][4] == out / "unity-grade" / "t1" / "seed-0"
    assert json.loads((out / "unity_baseline.json").read_text()) == {"t1": OUTCOMES}
    expected = {
        "unity_graded": 2,
        "unity_errors": 3,
        "unity_no_assets": 1,
        "unity_reward_1": 1,
        "unity_clean_success": 1,
    }
    assert {key: summary[key] for key in expected} == expected
    assert (summary["resolved"], summary["jobs_failed"]) == (3, 1)
    saved = json.loads((out / "summary.json").read_text())
    assert saved["unity_graded"] == 2 and "unity_grading_sec" in saved
    assert not list(out.glob(".*.tmp"))  # every file written in one step


def test_resume_reuses_grades_and_retries_what_failed(tmp_path, monkeypatch):
    _evaluation(tmp_path, monkeypatch, PLAN)
    # Between the runs t2's solution is fixed and its failed episode re-runs.
    solution = tmp_path / "tasks" / "t2" / "solution" / "files" / "Assets"
    (solution / "Scripts" / "Game.cs").write_text("fixed")
    plan = {**PLAN, ("t2", 1): ("completed", "editor-error")}
    summary, evaluator, ran = _evaluation(tmp_path, monkeypatch, plan)
    assert ran == [("t2", 1)]
    # t1: graded rows and the cached baseline are reused; t2 is graded now.
    assert [c[:2] for c in evaluator.calls] == [
        ("t2", "solution-0"),
        ("t2", "seed0-0"),
        ("t2", "seed1-0"),
        ("t2", "seed1-1"),  # an Editor that delivered nothing: once more
        ("t2", "seed2-0"),
    ]
    rows = _rows(tmp_path)
    assert rows[("t2", 1)]["unity"]["attempts"] == 2
    assert rows[("t2", 1)]["unity"]["status"] == "error"
    assert rows[("t1", 0)]["unity"]["reward"] == 1.0
    cache = json.loads((tmp_path / "out" / "unity_baseline.json").read_text())
    assert sorted(cache) == ["t1", "t2"]
    assert (summary["unity_graded"], summary["unity_reward_1"]) == (4, 3)
    assert (summary["unity_errors"], summary["unity_no_assets"]) == (2, 1)


def test_a_baseline_file_replaces_the_solution_grades(tmp_path, monkeypatch):
    baseline = tmp_path / "baseline.json"
    baseline.write_text(json.dumps({"t1": OUTCOMES}))
    _, evaluator, _ = _evaluation(
        tmp_path,
        monkeypatch,
        PLAN,
        unity_grading={
            "enabled": True,
            "workspace_root": str(tmp_path / "ws"),
            "baseline": str(baseline),
        },
    )
    assert not any(tag.startswith("solution") for _, tag, *_ in evaluator.calls)
    rows = _rows(tmp_path)
    assert rows[("t2", 0)]["unity"]["notes"] == ["no baseline for this task"]
    assert rows[("t1", 0)]["unity"]["reward"] == 1.0
    assert not (tmp_path / "out" / "unity_baseline.json").exists()


def test_a_grading_failure_keeps_the_run_results(tmp_path, monkeypatch):
    def no_editor(settings):
        raise RuntimeError("no Unity licence")

    summary, _, _ = _evaluation(tmp_path, monkeypatch, PLAN, from_config=no_editor)
    assert summary["unity_grading_error"] == "RuntimeError: no Unity licence"
    assert (summary["jobs_completed"], summary["resolved"]) == (5, 3)
    saved = json.loads((tmp_path / "out" / "summary.json").read_text())
    assert saved["unity_grading_error"] == summary["unity_grading_error"]
    lines = (tmp_path / "out" / "results.jsonl").read_text().splitlines()
    assert len(lines) == 6


def test_regrade_never_reuses_an_episode_that_ran_again(tmp_path):
    _task(tmp_path / "tasks", "t1")
    run = tmp_path / "run"
    assets = grading.assets_path(run, "t1", 0) / "Scripts"
    assets.mkdir(parents=True)
    (assets / "Game.cs").write_text("broken")
    results = {("t1", 0): {"instance_id": "t1", "seed": 0, "status": "completed"}}
    stale = {
        "task": "t1",
        "seed": 0,
        "result_status": "completed",
        "headless": None,
        "unity": {"status": "graded", "reward": 1.0},
    }
    out = run / "unity_grades.jsonl"
    grading.write_lines(out, [stale])
    arguments = (
        run,
        results,
        {"t1": tmp_path / "tasks" / "t1"},
        grading.Baselines({"t1": OUTCOMES}),
    )
    evaluator = FakeEvaluator()
    assert grading.regrade(evaluator, *arguments)[0] == stale
    assert evaluator.calls == []
    rows = grading.regrade(evaluator, *arguments, fresh={("t1", 0)})
    assert rows[0]["unity"]["reward"] == 0.0 and len(evaluator.calls) == 1
    # A result whose status changed is graded again too.
    grading.write_lines(out, [{**stale, "result_status": "failed"}])
    grading.regrade(evaluator, *arguments)
    assert len(evaluator.calls) == 2


def test_a_stopped_or_disabled_run_is_not_graded(tmp_path, monkeypatch):
    summary, evaluator, _ = _evaluation(tmp_path, monkeypatch, PLAN, unity_grading={})
    assert evaluator.calls == [] and not any(k.startswith("unity") for k in summary)
    assert not (tmp_path / "out" / "unity_grades.jsonl").exists()

    def stop(config, task, seed, api_key, stop_event):
        stop_event.set()
        return {"instance_id": task["instance_id"], "seed": seed, "status": "failed"}

    monkeypatch.setattr(runner, "_run_job", stop)
    summary = runner.run_evaluation(_config(tmp_path, seeds_per_task=3))
    assert not any(k.startswith("unity") for k in summary)


# --- the CLI on top of the shared module ----------------------------------------


def _cli():
    spec = importlib.util.spec_from_file_location(
        "unity_grade_cli", REPO / "scripts" / "unity_grade.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_cli_oracle_and_regrade(tmp_path, monkeypatch, capsys):
    tasks = tmp_path / "tasks"
    _task(tasks, "t1")
    _task(tasks, "t2")
    cli, evaluator, made = _cli(), FakeEvaluator(), []

    def make(**kwargs):
        made.append(kwargs)
        return evaluator

    monkeypatch.setattr(cli, "UnityEvaluator", make)
    common = ["unity_grade.py", "--tasks", str(tasks), "--workspace-root", "/w"]
    monkeypatch.setattr(
        sys, "argv", [*common, "oracle", "--out", str(tmp_path / "o"), "--task", "t1"]
    )
    assert cli.main() == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[-1] == "ORACLE_OK" and len(lines) == 3
    assert json.loads(lines[0])["variant"] == "solution"
    assert json.loads(lines[1])["variant"] == "noop"
    assert json.loads((tmp_path / "o" / "baseline.json").read_text()) == {
        "t1": OUTCOMES
    }
    assert made[0]["library_seed"] == Path("/w") / "_library-seed"
    assert made[0]["timeout_sec"] == 300

    run = tmp_path / "run"
    for seed, text in ((0, "fixed"), (1, "broken")):
        game = grading.assets_path(run, "t1", seed) / "Scripts" / "Game.cs"
        game.parent.mkdir(parents=True)
        game.write_text(text)
    grading.write_lines(
        run / "results.jsonl",
        [
            {"instance_id": "t1", "seed": 0, "status": "completed"},
            {"instance_id": "t1", "seed": 1, "status": "completed"},
            {"instance_id": "t2", "seed": 0, "status": "completed"},
        ],
    )
    regrade = [*common, "regrade", str(run), "--baseline"]
    monkeypatch.setattr(sys, "argv", [*regrade, str(tmp_path / "o" / "baseline.json")])
    assert cli.main() == 1  # t2 has no baseline
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [(line.get("task"), line.get("status")) for line in lines[:3]] == [
        ("t1", "graded"),
        ("t1", "graded"),
        ("t2", "error"),
    ]
    assert lines[3] == {
        "episodes": 3,
        "graded": 2,
        "unity_reward_1": 1,
        "unity_clean": 1,
        "headless_reward_1": 0,
        "headless_clean": 0,
    }
    rows = (run / "unity_grades.jsonl").read_text().splitlines()
    assert [json.loads(row)["seed"] for row in rows] == [0, 1, 0]
    # Graded rows are reused unless --force.
    calls = len(evaluator.calls)
    assert cli.main() == 1 and len(evaluator.calls) == calls
    monkeypatch.setattr(
        sys, "argv", [*regrade, str(tmp_path / "o" / "baseline.json"), "--force"]
    )
    cli.main()
    assert len(evaluator.calls) == calls + 2


def test_cli_oracle_refuses_a_solution_outside_assets(tmp_path, monkeypatch):
    tasks = tmp_path / "tasks"
    task = _task(tasks, "t1")
    (task / "solution" / "files" / "ProjectSettings.asset").write_text("x")
    cli = _cli()
    monkeypatch.setattr(cli, "UnityEvaluator", lambda **kwargs: FakeEvaluator())
    monkeypatch.setattr(
        sys,
        "argv",
        ["unity_grade.py", "--tasks", str(tasks), "oracle", "--out", str(tmp_path)],
    )
    with pytest.raises(SystemExit, match="t1: solution changes files outside Assets/"):
        cli.main()


def test_a_solution_is_graded_once_when_episodes_ask_together(tmp_path, monkeypatch):
    """unity_grading.workers > 1: two episodes of a task need its baseline."""
    import threading
    import time

    calls = []

    class Evaluator:
        def grade(self, task_dir, assets, *, baseline, tag, evidence_dir):
            calls.append(tag)
            time.sleep(0.1)
            return UnityGrade(status="graded", reward=1.0, outcomes={"T.A": "passed"})

    monkeypatch.setattr(grading, "solved_assets", lambda task_dir, scratch: scratch)
    monkeypatch.setattr(grading, "solution_passes", lambda grade, first=None: True)
    baselines = grading.SolutionBaselines(
        Evaluator(),
        {"t1": tmp_path},
        cache=tmp_path / "unity_baseline.json",
        evidence=tmp_path / "evidence",
    )
    got = []
    threads = [
        threading.Thread(target=lambda: got.append(baselines.get("t1")))
        for _ in range(3)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert calls == ["solution-0"] and got == [{"T.A": "passed"}] * 3


def test_a_solution_grade_that_raises_is_tried_once_more(tmp_path, monkeypatch):
    """Exam of 2026-12-13: one FileExistsError on the solution's grade left the
    task without a baseline for the whole run; an episode's grade already got a
    second try."""
    calls = []

    class Evaluator:
        def grade(self, task_dir, assets, *, baseline, tag, evidence_dir):
            calls.append(tag)
            if len(calls) == 1:
                raise FileExistsError("evaluator workspace already exists: x")
            return UnityGrade(status="graded", reward=1.0, outcomes={"T.A": "passed"})

    monkeypatch.setattr(grading, "solved_assets", lambda task_dir, scratch: scratch)
    monkeypatch.setattr(grading, "solution_passes", lambda grade, first=None: True)
    baselines = grading.SolutionBaselines(
        Evaluator(),
        {"t1": tmp_path},
        cache=tmp_path / "unity_baseline.json",
        evidence=tmp_path / "evidence",
    )
    assert baselines.get("t1") == {"T.A": "passed"}
    assert calls == ["solution-0", "solution-1"] and not baselines.unavailable("t1")


def test_grading_workers_are_read_and_checked():
    assert UnityGradingConfig.from_dict({}).workers == 1
    assert UnityGradingConfig.from_dict({"workers": 3}).workers == 3
    with pytest.raises(ValueError, match="workers"):
        UnityGradingConfig.from_dict({"workers": 0})
