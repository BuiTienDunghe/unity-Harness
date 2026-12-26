"""unity.fresh_attempt: a second attempt when the first ends with failing visible tests."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from frognano import runner
from frognano.config import EvalConfig, UnityConfig
from frognano.harness.leaf_unity import fresh_attempt
from frognano.harness.leaf_unity.fresh_attempt import Rounds


class Ext:
    def __init__(self, failing):
        self.failing = failing
        self.asked = 0

    def visible_failures(self, stop_at=None):
        self.asked += 1
        if isinstance(self.failing, Exception):
            raise self.failing
        return self.failing


def traj(elapsed=600.0, steps=50, reason="max_turns"):
    return {"elapsed_sec": elapsed, "n_steps": steps, "exit_reason": reason}


def clock(step=40.0):
    now = [0.0]

    def tick():
        now[0] += step
        return now[0]

    return tick


def test_flag_is_off_by_default_and_read_from_the_config():
    assert UnityConfig().fresh_attempt is False
    assert UnityConfig.from_dict({"fresh_attempt": True}).fresh_attempt is True
    off = SimpleNamespace(unity=SimpleNamespace(enabled=True, fresh_attempt=False))
    no_unity = SimpleNamespace(unity=SimpleNamespace(enabled=False, fresh_attempt=True))
    assert not Rounds.for_config(off).enabled
    assert not Rounds.for_config(no_unity).enabled


def test_off_changes_nothing():
    rounds, ext = Rounds(False), Ext(3)
    assert rounds.wants_another(ext, traj(), 1800) is False
    assert ext.asked == 0 and rounds.records == []
    assert rounds.time_left(1800) == 1800 and rounds.seed_shift() == 0
    kept = {"n_steps": 5}
    rounds.annotate(kept)
    assert kept == {"n_steps": 5}


def test_failing_tests_start_one_second_attempt_on_the_time_that_is_left():
    rounds, ext = Rounds(True), Ext(2)
    assert rounds.wants_another(ext, traj(600.0), 1800, clock(40.0)) is True
    assert rounds.started == 1 and rounds.seed_shift() == fresh_attempt.SEED_STEP
    assert rounds.time_left(1800) == 1800 - 600 - 40
    record = rounds.records[0]
    assert record["decision"] == fresh_attempt.SECOND and record["failing"] == 2
    # the second attempt is final, whatever its tests say: no third one, no check
    assert rounds.wants_another(ext, traj(300.0), 1800, clock()) is False
    assert ext.asked == 1 and len(rounds.records) == 1
    final = traj(300.0, steps=12, reason="agent")
    rounds.annotate(final)
    assert final["fresh_attempt"]["second_attempts"] == 1
    assert final["fresh_attempt"]["steps_all_attempts"] == 62


@pytest.mark.parametrize(
    ("failing", "decision"),
    [
        (0, fresh_attempt.KEPT_GREEN),
        (None, fresh_attempt.KEPT_UNKNOWN),
        (RuntimeError("editor gone"), fresh_attempt.KEPT_UNKNOWN),
    ],
)
def test_green_or_unmeasured_attempt_is_kept(failing, decision):
    rounds, ext = Rounds(True), Ext(failing)
    assert rounds.wants_another(ext, traj(), 1800, clock()) is False
    assert rounds.started == 0 and rounds.records[0]["decision"] == decision
    assert rounds.time_left(1800) == 1800 and rounds.seed_shift() == 0


def test_no_second_attempt_without_time_for_it():
    rounds, ext = Rounds(True), Ext(4)
    # 1600 of 1800 s used: the tests are not even run
    assert rounds.wants_another(ext, traj(1600.0), 1800, clock()) is False
    assert ext.asked == 0 and rounds.records[0]["decision"] == fresh_attempt.KEPT_NO_TIME
    # enough before the check, too little after it
    rounds, ext = Rounds(True), Ext(4)
    assert rounds.wants_another(ext, traj(1450.0), 1800, clock(100.0)) is False
    assert ext.asked == 1 and rounds.records[0]["decision"] == fresh_attempt.KEPT_NO_TIME
    assert rounds.started == 0


# --- the runner -------------------------------------------------------------


class FakeExtension:
    made: list["FakeExtension"] = []

    def __init__(self, failing):
        self.failing = failing
        self.closed = 0
        self.session = None
        FakeExtension.made.append(self)

    def task_overrides(self):
        return {}

    def environment(self, runtime):
        return SimpleNamespace(compute_reward=lambda: (float(self.failing == 0), "out"))

    def attach(self, agent):
        pass

    def annotate(self, trajectory):
        trajectory["leaf_extension"] = {}

    def visible_failures(self, stop_at=None):
        return self.failing

    def close(self):
        self.closed += 1


class FakeAgent:
    made: list["FakeAgent"] = []

    def __init__(self, leaf_config):
        self.leaf_config = leaf_config
        self.seed = None
        self.client = SimpleNamespace(set_sampling_seed=self._seed)
        FakeAgent.made.append(self)

    def _seed(self, value):
        self.seed = value

    def run(self, environment, *, instance_id, seed, checkpoint_callback, stop_event):
        return {
            "instance_id": instance_id,
            "seed": seed,
            "exit_reason": "max_turns",
            "n_steps": 50,
            "elapsed_sec": 500.0,
            "output_patch": "",
        }


def run_job(tmp_path, monkeypatch, failing_per_attempt, flag=True, verifier_kind=None):
    FakeExtension.made, FakeAgent.made = [], []
    config = EvalConfig.from_dict(
        {
            "dataset": "x",
            "runtime": "docker",
            "output_dir": str(tmp_path),
            "seed": 42,
            "max_total_time_sec": 1800,
            "model": {"name": "m", "base_url": "http://h/v1", "send_seed": True},
            "unity": {"enabled": True, "fresh_attempt": flag},
        }
    )
    outcomes = iter(failing_per_attempt)
    monkeypatch.setattr(
        runner.LeafExtension, "open", staticmethod(lambda c, t, r: FakeExtension(next(outcomes)))
    )
    closed = []
    monkeypatch.setattr(
        runner, "_create_runtime", lambda task, c, run_id: SimpleNamespace(close=lambda: closed.append(run_id))
    )
    monkeypatch.setattr(runner, "_create_agent", lambda c, leaf: FakeAgent(leaf))
    task = {"instance_id": "t1", "source": "local", "agent_timeout_sec": 1800}
    if verifier_kind:
        task["verifier_kind"] = verifier_kind
    result = runner._run_job(config, task, 0, "key")
    return result, closed


def test_runner_restarts_once_with_another_seed_and_the_time_left(tmp_path, monkeypatch):
    result, closed = run_job(tmp_path, monkeypatch, [3, 0])
    assert result["status"] == "completed" and result["second_attempts"] == 1
    assert result["reward"] == 1.0  # the second attempt's state is what is graded
    first, second = FakeAgent.made
    assert first.seed == 42 and second.seed == 42 + fresh_attempt.SEED_STEP
    assert first.leaf_config.max_total_time_sec == 1800
    assert 1200 <= second.leaf_config.max_total_time_sec <= 1300
    assert len(closed) == 2 and all(ext.closed >= 1 for ext in FakeExtension.made)
    folder = tmp_path / "trajectories" / "t1"
    given_up = json.loads((folder / "trajectory_seed-0.attempt1.json").read_text("utf-8"))
    assert given_up["fresh_attempt"]["given_up"] is True
    assert "reward" not in given_up  # only a Unity-verified task is graded for the record
    kept = json.loads((folder / "trajectory_seed-0.json").read_text("utf-8"))
    assert kept["fresh_attempt"]["second_attempts"] == 1
    assert kept["fresh_attempt"]["steps_all_attempts"] == 100
    assert kept["fresh_attempt"]["records"][0]["decision"] == fresh_attempt.SECOND


def test_unity_verified_first_attempt_is_graded_for_the_record_only(tmp_path, monkeypatch):
    from frognano.unity import verifier

    graded = []

    def fake_reward(config, task, seed, runtime, extension, trajectory):
        extension.close()
        folder = tmp_path / "trajectories" / "t1" / "assets_seed-0"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "mark.txt").write_text(str(len(graded)), "utf-8")
        graded.append(extension.failing)
        return float(extension.failing == 0), "GRADE"

    monkeypatch.setattr(verifier, "unity_reward", fake_reward)
    result, _ = run_job(tmp_path, monkeypatch, [3, 0], verifier_kind="unity")
    assert graded == [3, 0] and result["reward"] == 1.0
    folder = tmp_path / "trajectories" / "t1"
    assert (folder / "assets_seed-0.attempt1" / "mark.txt").read_text("utf-8") == "0"
    assert (folder / "assets_seed-0" / "mark.txt").read_text("utf-8") == "1"
    given_up = json.loads((folder / "trajectory_seed-0.attempt1.json").read_text("utf-8"))
    assert given_up["reward"] == 0.0
    kept = json.loads((folder / "trajectory_seed-0.json").read_text("utf-8"))
    assert kept["fresh_attempt"]["records"][0]["reward"] == 0.0


def test_a_lost_record_grade_does_not_stop_the_second_attempt(tmp_path, monkeypatch):
    from frognano.unity import verifier

    calls = []

    def fake_reward(config, task, seed, runtime, extension, trajectory):
        calls.append(extension.failing)
        if len(calls) == 1:
            raise verifier.UnityVerifierError("Unity gave no grade")
        return 1.0, "GRADE"

    monkeypatch.setattr(verifier, "unity_reward", fake_reward)
    result, _ = run_job(tmp_path, monkeypatch, [3, 0], verifier_kind="unity")
    assert result["status"] == "completed" and result["reward"] == 1.0
    assert result["second_attempts"] == 1 and result["attempt"] == 2


def test_runner_keeps_a_green_first_attempt(tmp_path, monkeypatch):
    result, closed = run_job(tmp_path, monkeypatch, [0])
    assert result["second_attempts"] == 0 and result["reward"] == 1.0
    assert len(FakeAgent.made) == 1 and len(closed) == 1
    kept = json.loads(
        (tmp_path / "trajectories" / "t1" / "trajectory_seed-0.json").read_text("utf-8")
    )
    assert kept["fresh_attempt"]["records"][0]["decision"] == fresh_attempt.KEPT_GREEN
    assert not (tmp_path / "trajectories" / "t1" / "trajectory_seed-0.attempt1.json").exists()


def test_runner_is_unchanged_with_the_flag_off(tmp_path, monkeypatch):
    result, closed = run_job(tmp_path, monkeypatch, [3], flag=False)
    assert result["second_attempts"] == 0 and result["reward"] == 0.0
    assert len(FakeAgent.made) == 1 and FakeAgent.made[0].seed == 42
    kept = json.loads(
        (tmp_path / "trajectories" / "t1" / "trajectory_seed-0.json").read_text("utf-8")
    )
    assert "fresh_attempt" not in kept
