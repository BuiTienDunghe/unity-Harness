"""Unity as a task's verifier, without Unity or Docker: the runner's job path
(graded, no grade, retried), the Leaf-Unity order (Editor stopped first) and
no second grade after the run."""

import importlib.util
import json
import logging
import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from frognano import runner
from frognano.config import EvalConfig
from frognano.datasets import workspace as task_workspaces
from frognano.harness.leaf_unity.extension import LeafExtension
from frognano.runtimes import docker as docker_module
from frognano.runtimes.docker import DockerTaskRuntime
from frognano.unity import grading, verifier
from frognano.unity.evaluator import UnityGrade
from frognano.unity.kept_assets import is_diff, restore_task_assets

REPO = Path(__file__).resolve().parents[1]
GRADE_LINE = re.compile(r"GRADE (\{.*\})")


def _write(root, files):
    for relative, text in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


def _task_dir(root, name="u1"):
    """A Unity-verified task with its own full workspace."""
    return _write(
        root / name,
        {
            "task.toml": '[verifier]\nkind = "unity"\n',
            "workspace/Assets/Scripts/Game.cs": "broken",
            "solution/files/Assets/Scripts/Game.cs": "fixed",
            "tests/test.sh": "exit 1\n",
            "tests/expected.json": json.dumps({"target_tests": ["Target"]}),
        },
    )


def _task(task_dir):
    return {
        "instance_id": task_dir.name,
        "agent_timeout_sec": 300,
        "repo_path": "/app",
        "source": {},
        "tests_dir": str(task_dir / "tests"),
        "verifier_kind": "unity",
    }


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
        # Not enabled: the block still gives the Unity verifier its settings.
        "unity_grading": {"workspace_root": str(tmp_path / "ws")},
        # A fresh run: the reference solution must still be graded only once.
        "resume": False,
    }
    value.update(overrides)
    return EvalConfig.from_dict(value)


class FakeEvaluator:
    """Grades by the text of Scripts/Game.cs: "fixed" passes, anything else
    fails. The first `errors` episode grades deliver nothing."""

    def __init__(self, errors=0, events=None):
        self.calls = []
        self.errors = errors
        self.events = events

    def grade(self, task_dir, assets, *, baseline, tag, evidence_dir=None):
        if self.events is not None:
            self.events.append("grade")
        if is_diff(assets):
            full = assets.parent / f".{assets.name}.full" / "Assets"
            shutil.rmtree(full.parent, ignore_errors=True)
            restore_task_assets(assets, task_dir, full)
            assets = full
        text = (assets / "Scripts" / "Game.cs").read_text(encoding="utf-8")
        self.calls.append((task_dir.name, tag, text, baseline))
        if not tag.startswith("solution") and self.errors > 0:
            self.errors -= 1
            return UnityGrade(status="error", notes=["Editor killed"])
        fixed = text == "fixed"
        target = "passed" if fixed else "failed"
        return UnityGrade(
            status="graded",
            reward=1.0 if fixed else 0.0,
            clean_success=fixed,
            compiled=True,
            targets={"Target": target},
            outcomes={"Target": target, "Other": "passed"},
            seconds=1.5,
        )


def _install(monkeypatch, evaluator):
    monkeypatch.setattr(
        grading,
        "UnityEvaluator",
        SimpleNamespace(from_config=lambda settings: evaluator),
    )


def _docker_job(tmp_path, monkeypatch, text="fixed"):
    """Fake container (a host folder), runtime and agent for runner._run_job.
    Returns (events, function that sets the container's Game.cs)."""
    events = []
    container = tmp_path / "container"

    def set_text(value):
        _write(container, {"app/Assets/Scripts/Game.cs": value})

    set_text(text)

    def docker(argv, **kwargs):
        events.append(argv[1])
        if argv[1] == "cp":
            source = argv[2].split(":", 1)[1].lstrip("/")
            shutil.copytree(container / source, argv[3])
        return subprocess.CompletedProcess(argv, 0, stdout=b"")

    class Runtime(DockerTaskRuntime):
        def __init__(self, task, config, *, run_id):
            self.task, self.config = task, config
            self.pod_name = f"local-{task['instance_id']}-{run_id}"
            self.logger = logging.getLogger("test")

        def compute_reward(self):
            events.append("verify")
            return 1.0, 'GRADE {"reward": 1.0}'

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
    return events, set_text


def _trajectory(tmp_path, task, seed):
    path = tmp_path / "out" / "trajectories" / task / f"trajectory_seed-{seed}.json"
    return json.loads(path.read_text())


# --- the job ---------------------------------------------------------------------


def test_a_unity_verified_episode_gets_the_unity_reward(tmp_path, monkeypatch):
    task = _task(_task_dir(tmp_path / "tasks"))
    events, set_text = _docker_job(tmp_path, monkeypatch)
    evaluator = FakeEvaluator()
    _install(monkeypatch, evaluator)
    config = _config(tmp_path)
    fixed = runner._run_job(config, task, 0, "key")
    set_text("still broken")
    broken = runner._run_job(config, task, 1, "key")
    assert {k: fixed[k] for k in ("status", "reward", "attempt", "exit_reason")} == {
        "status": "completed",
        "reward": 1.0,
        "attempt": 1,
        "exit_reason": "agent",
    }
    assert (broken["status"], broken["reward"]) == ("completed", 0.0)
    # Nothing graded in the container; Assets/ copied out before it closed.
    assert events == ["cp", "close", "cp", "close"]
    # The reference solution is graded once per run, then gives the baseline.
    assert [(tag, text) for _, tag, text, _ in evaluator.calls] == [
        ("solution-0", "fixed"),
        ("seed0-0", "fixed"),
        ("seed1-0", "still broken"),
    ]
    assert evaluator.calls[1][3] == {"Target": "passed", "Other": "passed"}
    out = tmp_path / "out"
    assert json.loads((out / "unity_baseline.json").read_text()) == {
        "u1": {"Target": "passed", "Other": "passed"}
    }
    trajectory = _trajectory(tmp_path, "u1", 0)
    assert trajectory["reward"] == 1.0 and trajectory["final_assets"] == "assets_seed-0"
    assert trajectory["unity_grade"]["status"] == "graded"
    assert trajectory["unity_grade"]["attempts"] == 1
    grade = json.loads(GRADE_LINE.findall(trajectory["test_output"])[-1])
    assert grade["verifier"] == "unity"
    assert {key: grade[key] for key in ("reward", "clean_success", "compiled")} == {
        "reward": 1.0,
        "clean_success": True,
        "compiled": True,
    }
    assert (grade["targets"], grade["regressions"]) == ({"Target": "passed"}, [])
    assert trajectory["test_output"].startswith(
        "Unity verifier: reward 1.0, 1/1 targets passed, 0 regressions\n"
    )
    # The analysis scripts read the line as they read the headless one.
    assert grading.headless_grade(trajectory)["clean_success"] is True
    kept = out / "trajectories" / "u1" / "assets_seed-1" / "Scripts" / "Game.cs"
    assert kept.read_text() == "still broken"


def test_no_grade_fails_the_attempt_and_is_never_reward_0(tmp_path, monkeypatch):
    task = _task(_task_dir(tmp_path / "tasks"))
    events, _ = _docker_job(tmp_path, monkeypatch)
    evaluator = FakeEvaluator(errors=99)
    _install(monkeypatch, evaluator)
    result = runner._run_job(_config(tmp_path, max_attempts=2), task, 0, "key")
    assert (result["status"], result["exit_reason"]) == (
        "failed",
        "infrastructure_error",
    )
    errors = result["error"].splitlines()
    assert errors == [
        f"attempt {n}: UnityVerifierError: Unity gave no grade: Editor killed"
        for n in (1, 2)
    ]
    # Each attempt: the Editor tried twice; the solution was graded once.
    assert [tag for _, tag, _, _ in evaluator.calls] == [
        "solution-0",
        "seed0-0",
        "seed0-1",
        "seed0-0",
        "seed0-1",
    ]
    assert events == ["cp", "close", "cp", "close"]
    folder = tmp_path / "out" / "trajectories" / "u1"
    assert not (folder / "trajectory_seed-0.json").exists()


def test_an_attempt_without_a_grade_is_run_again(tmp_path, monkeypatch):
    task = _task(_task_dir(tmp_path / "tasks"))
    _docker_job(tmp_path, monkeypatch)
    evaluator = FakeEvaluator(errors=2)  # both tries of the first attempt
    _install(monkeypatch, evaluator)
    result = runner._run_job(_config(tmp_path), task, 0, "key")
    assert (result["status"], result["attempt"], result["reward"]) == (
        "completed",
        2,
        1.0,
    )
    assert _trajectory(tmp_path, "u1", 0)["attempt"] == 2


def test_no_kept_assets_or_no_baseline_is_no_grade(tmp_path, monkeypatch):
    task_dir = _task_dir(tmp_path / "tasks")
    _install(monkeypatch, FakeEvaluator())
    config = _config(tmp_path)
    # A runtime that cannot copy out of its container (Kubernetes).
    trajectory = {}
    with pytest.raises(verifier.UnityVerifierError, match="cannot copy files out"):
        verifier.unity_reward(
            config, _task(task_dir), 0, SimpleNamespace(task={}), None, trajectory
        )
    assert trajectory["unity_grade"]["status"] == "error"
    # A reference solution that fails its own hidden tests gives no baseline.
    _write(task_dir, {"solution/files/Assets/Scripts/Game.cs": "wrong fix"})
    container = _write(tmp_path / "container", {"Scripts/Game.cs": "fixed"})
    runtime = SimpleNamespace(
        task={"repo_path": "/app"},
        copy_from_container=lambda source, dest: shutil.copytree(container, dest),
    )
    with pytest.raises(verifier.UnityVerifierError, match="reference solution"):
        verifier.unity_reward(_config(tmp_path), _task(task_dir), 0, runtime, None, {})


def test_other_tasks_are_still_graded_in_their_container(tmp_path, monkeypatch):
    task = {**_task(_task_dir(tmp_path / "tasks")), "verifier_kind": "harbor"}
    events, _ = _docker_job(tmp_path, monkeypatch)
    evaluator = FakeEvaluator()
    _install(monkeypatch, evaluator)
    result = runner._run_job(_config(tmp_path), task, 0, "key")
    assert result["reward"] == 1.0 and events == ["verify", "close"]
    assert evaluator.calls == []
    assert "unity_grade" not in _trajectory(tmp_path, "u1", 0)


# --- Leaf-Unity: the Editor stops before the grade --------------------------------


class _Extension:
    """The runner's view of a Leaf-Unity extension, recording the order."""

    def __init__(self, events, assets):
        self.events = events
        self.assets = assets
        self.session = object()  # an Editor session is attached

    def task_overrides(self):
        return {}

    def environment(self, runtime):
        self.events.append("environment")
        return runtime

    def attach(self, agent):
        self.events.append("attach")

    def annotate(self, trajectory):
        self.events.append("annotate")

    def close(self):
        self.events.append("close")
        if not self.assets.exists():  # the session keeps Assets/ as it closes
            _write(self.assets, {"Scripts/Game.cs": "fixed"})


def test_the_runner_stops_the_editor_before_unity_grades(tmp_path, monkeypatch):
    task = _task(_task_dir(tmp_path / "tasks"))
    events = []
    assets = tmp_path / "out" / "trajectories" / "u1" / "assets_seed-0"

    class Runtime:
        def __init__(self, task, config, *, run_id):
            events.append("container")

        def close(self):
            events.append("container closed")

    class Agent:
        def __init__(self, config):
            pass

        def run(self, environment, **kwargs):
            events.append("agent")
            return {"exit_reason": "agent"}

    monkeypatch.setattr(
        runner,
        "LeafExtension",
        SimpleNamespace(open=lambda *a: _Extension(events, assets)),
    )
    monkeypatch.setattr(runner, "KubernetesTaskRuntime", Runtime)
    monkeypatch.setattr(runner, "LeafAgent", Agent)
    _install(monkeypatch, FakeEvaluator(events=events))
    config = _config(tmp_path, runtime="kubernetes", turns_left=True)
    result = runner._run_job(config, task, 0, "key")
    assert (result["status"], result["reward"]) == ("completed", 1.0)
    assert events == [
        "container",
        "environment",
        "attach",
        "agent",
        "annotate",
        "close",  # the Editor stops and Assets/ is kept
        "grade",  # the reference solution
        "grade",  # the episode
        "close",  # the runner's own, a no-op for a real session
        "container closed",
    ]


def test_a_leaf_unity_session_keeps_assets_for_its_unity_grade(tmp_path, monkeypatch):
    """With the real extension and session (Editor stubbed): Assets/ is kept,
    as a diff, even with keep_assets off, and graded after the session closed."""
    monkeypatch.setenv(task_workspaces.CACHE_ENV, str(tmp_path / "cache"))
    repo = tmp_path / "repo"
    _write(
        repo / "games" / "demo",
        {"Assets/Scripts/Game.cs": "base", "Packages/manifest.json": "{}"},
    )
    task_dir = _task_dir(repo / "tasks" / "set")
    shutil.rmtree(task_dir / "workspace")
    _write(task_dir, {"workspace/Assets/Scripts/Game.cs": "broken"})
    (task_dir / "workspace.json").write_text(json.dumps({"base": "games/demo"}))
    config = _config(
        tmp_path,
        unity={
            "enabled": True,
            "workspace_root": str(tmp_path / "ws"),
            "keep_assets": False,
        },
    )
    task = _task(task_dir)
    extension = LeafExtension.open(config, task, "0-1-a")
    monkeypatch.setattr(extension.session.editor, "stop", lambda: None)
    workspace = extension.session.workspace
    (workspace / "Assets" / "Scripts" / "Game.cs").write_text("fixed")
    trajectory = {"instance_id": "u1", "seed": 0}
    extension.annotate(trajectory)
    assert trajectory["leaf_extension"]["final_assets"] == "assets_seed-0"

    class Evaluator(FakeEvaluator):
        def grade(self, task_dir, assets, **kwargs):
            assert not workspace.exists()  # the session has closed
            return super().grade(task_dir, assets, **kwargs)

    _install(monkeypatch, Evaluator())
    reward, output = verifier.unity_reward(config, task, 0, None, extension, trajectory)
    assert reward == 1.0 and "GRADE {" in output
    kept = grading.assets_path(config.output_dir, "u1", 0)
    assert is_diff(kept) and (kept / "Scripts" / "Game.cs").read_text() == "fixed"
    extension.close()  # the runner's `finally`: changes nothing now
    assert is_diff(kept)


# --- after the run ---------------------------------------------------------------


def test_the_post_run_grading_takes_the_verifier_grade(tmp_path, monkeypatch):
    task_dir = _task_dir(tmp_path / "tasks")
    _docker_job(tmp_path, monkeypatch)
    evaluator = FakeEvaluator(errors=2)  # seed 0 needs a second attempt
    _install(monkeypatch, evaluator)
    monkeypatch.setenv("TEST_MODEL_KEY", "secret")
    monkeypatch.setattr(runner, "load_dataset", lambda *a, **k: [_task(task_dir)])
    config = _config(
        tmp_path,
        seeds_per_task=2,
        unity_grading={"enabled": True, "workspace_root": str(tmp_path / "ws")},
    )
    summary = runner.run_evaluation(config)
    # No grade after the last job: one per attempt and the solution's.
    assert [tag for _, tag, _, _ in evaluator.calls] == [
        "solution-0",
        "seed0-0",
        "seed0-1",
        "seed0-0",
        "seed1-0",
    ]
    out = tmp_path / "out"
    results = [
        json.loads(line) for line in (out / "results.jsonl").read_text().splitlines()
    ]
    assert [(r["seed"], r["status"], r["reward"], r["attempt"]) for r in results] == [
        (0, "completed", 1.0, 2),
        (1, "completed", 1.0, 1),
    ]
    rows = [
        json.loads(line)
        for line in (out / "unity_grades.jsonl").read_text().splitlines()
    ]
    for row in rows:
        assert row["headless"] is None
        assert row["unity"] == _trajectory(tmp_path, "u1", row["seed"])["unity_grade"]
    assert (summary["resolved"], summary["unity_graded"]) == (2, 2)
    assert summary["unity_clean_success"] == 2


def test_a_run_whose_unity_grade_failed_reports_a_failed_job(tmp_path, monkeypatch):
    task_dir = _task_dir(tmp_path / "tasks")
    _docker_job(tmp_path, monkeypatch)
    _install(monkeypatch, FakeEvaluator(errors=99))
    monkeypatch.setenv("TEST_MODEL_KEY", "secret")
    monkeypatch.setattr(runner, "load_dataset", lambda *a, **k: [_task(task_dir)])
    summary = runner.run_evaluation(_config(tmp_path))
    (row,) = [
        json.loads(line)
        for line in (tmp_path / "out" / "results.jsonl").read_text().splitlines()
    ]
    assert (row["status"], row["exit_reason"]) == ("failed", "infrastructure_error")
    assert "UnityVerifierError" in row["error"]
    assert (summary["jobs_failed"], summary["resolved"], summary["unresolved"]) == (
        1,
        0,
        0,
    )


def _cli():
    spec = importlib.util.spec_from_file_location(
        "unity_grade_cli_verifier", REPO / "scripts" / "unity_grade.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_regrade_takes_the_verifier_grade_unless_forced(tmp_path, monkeypatch, capsys):
    tasks = tmp_path / "tasks"
    task_dir = _task_dir(tasks)
    run = tmp_path / "run"
    _write(grading.assets_path(run, "u1", 0), {"Scripts/Game.cs": "fixed"})
    verified = {"status": "graded", "reward": 0.0, "clean_success": False}
    folder = run / "trajectories" / "u1"
    (folder / "trajectory_seed-0.json").write_text(
        json.dumps({"unity_grade": verified, "test_output": 'GRADE {"reward": 0.0}'})
    )
    grading.write_lines(
        run / "results.jsonl",
        [{"instance_id": "u1", "seed": 0, "status": "completed"}],
    )
    baseline = tmp_path / "baseline.json"
    baseline.write_text(json.dumps({"u1": {"Target": "passed"}}))
    cli, evaluator = _cli(), FakeEvaluator()
    monkeypatch.setattr(cli, "UnityEvaluator", lambda **kwargs: evaluator)
    argv = ["unity_grade.py", "--tasks", str(tasks), "regrade", str(run)]
    monkeypatch.setattr(sys, "argv", [*argv, "--baseline", str(baseline)])
    assert cli.main() == 0 and evaluator.calls == []
    (row,) = grading.read_grades(run / "unity_grades.jsonl").values()
    assert row["unity"] == verified and row["headless"] is None
    monkeypatch.setattr(sys, "argv", [*argv, "--baseline", str(baseline), "--force"])
    assert cli.main() == 0 and len(evaluator.calls) == 1
    (row,) = grading.read_grades(run / "unity_grades.jsonl").values()
    assert row["unity"]["reward"] == 1.0 and row["headless"] is None
    assert task_dir.is_dir()
