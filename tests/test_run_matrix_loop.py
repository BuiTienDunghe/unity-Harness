"""Loop arms in scripts/run_matrix.py: a G5 replay arm (scripts/replay_states.py
ARMS) run in live episodes. Nothing here reaches a model or Unity."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

from frognano.config import LoopConfig, load_config
from frognano.harness.leaf_unity.loop_control import LoopController

REPO = Path(__file__).resolve().parents[1]
PRESETS = [
    REPO / "configs" / "redrunner-unity-128k.yaml",
    REPO / "configs" / "redrunner-test-128k.yaml",
]


def _script(name: str):
    spec = importlib.util.spec_from_file_location(name, REPO / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    # Registered first: dataclasses look their module up while being created.
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


run_matrix = _script("run_matrix")
replay = run_matrix._replay_states()


def _caps(after_nav: int = 3221, after_test_fail: int = 8726) -> dict:
    """cap_options_by_phase as scripts/loop_baseline.py writes it."""

    def phase(base: int) -> dict:
        quantiles = {"p90": base - 500, "p95": base, "p99": base + 500}
        return {"caps": {q: {"cap_chars": chars} for q, chars in quantiles.items()}}

    return {
        "start": phase(613),
        "after_nav": phase(after_nav),
        "after_edit": phase(3096),
        "after_test_pass": phase(562),
        "after_test_fail": phase(after_test_fail),
    }


def _controller(settings: dict) -> LoopController | None:
    return LoopController.from_config(LoopConfig.from_dict(settings))


@pytest.mark.parametrize("arm", list(replay.ARMS))
def test_every_replay_arm_asks_and_shows_what_the_replay_did(arm):
    spec = replay.ARMS[arm]
    caps = _caps()
    controller = _controller(run_matrix.loop_settings_for_arm(arm, caps))
    policy = controller.policy if controller else None
    view = controller.view if controller else None
    assert policy == spec.policy(caps)
    assert view == spec.view


def test_the_baseline_arm_is_the_p5_loop():
    assert run_matrix.loop_settings_for_arm("baseline", None) == {}
    assert _controller({}) is None


def test_a_cap_arm_needs_the_model_caps():
    with pytest.raises(ValueError, match="--loop-baseline"):
        run_matrix.loop_settings_for_arm("cap_p95", None)
    # A view-only arm needs none.
    assert (
        run_matrix.loop_settings_for_arm("mask_w5_k10_strip", None)["context_view"]
        == "mask"
    )


def test_an_unknown_arm_is_refused():
    with pytest.raises(ValueError, match="unknown loop arm"):
        run_matrix.loop_settings_for_arm("cap_p97", _caps())


@pytest.mark.parametrize("preset", PRESETS, ids=lambda p: p.name)
def test_the_presets_keep_loop_control_off(preset):
    assert load_config(preset).loop == LoopConfig()


def test_a_cell_keeps_the_config_loop_unless_an_arm_is_given(tmp_path):
    base = load_config(PRESETS[0])
    common = dict(
        out_root=tmp_path,
        model_slug="qwen3.5-4b",
        model_tag="qwen3.5-4b-128k-fn",
        tokenizer_id="Qwen/Qwen3.5-4B",
        condition="F2",
    )
    assert run_matrix.build_cell_config(base, **common).loop == base.loop
    arm = LoopConfig.from_dict(run_matrix.loop_settings_for_arm("cap_p95", _caps()))
    assert run_matrix.build_cell_config(base, loop=arm, **common).loop == arm


def _dry_run(monkeypatch, capsys, *argv: str) -> list[dict]:
    monkeypatch.setattr(sys, "argv", ["run_matrix.py", *argv, "--dry-run"])
    run_matrix.main()
    return json.loads(capsys.readouterr().out)["plan"]


def test_caps_are_set_per_model_and_each_arm_has_its_own_directory(
    tmp_path, monkeypatch, capsys
):
    qwen = tmp_path / "baseline-qwen.json"
    spark = tmp_path / "baseline-spark.json"
    qwen.write_text(json.dumps({"cap_options_by_phase": _caps(3221, 8726)}), "utf-8")
    spark.write_text(json.dumps({"cap_options_by_phase": _caps(11126, 14079)}), "utf-8")
    out = tmp_path / "step11"
    plan = _dry_run(
        monkeypatch,
        capsys,
        "--out", str(out),
        "--models", "qwen3.5-4b", "spark-x2.6-4b",
        "--conditions", "F2",
        "--loop-arm", "cap_p95",
        # An alias for one model, the served tag for the other.
        "--loop-baseline", f"qwen3.5-4b={qwen}",
        "--loop-baseline", f"spark-x2.6-4b-xht-q4-128k-fn={spark}",
    )  # fmt: skip
    cells = {entry["model_slug"]: entry for entry in plan}
    assert cells["qwen3.5-4b"]["loop"]["phase_budget_chars"] == {
        "after_nav": 3221,
        "after_test_fail": 8726,
    }
    assert cells["spark-x2.6-4b"]["loop"]["phase_budget_chars"] == {
        "after_nav": 11126,
        "after_test_fail": 14079,
    }
    for slug, entry in cells.items():
        assert entry["loop_arm"] == "cap_p95"
        assert Path(entry["output_dir"]) == out / "cap_p95" / slug / "F2"


def test_a_model_without_caps_stops_a_cap_arm(tmp_path, monkeypatch, capsys):
    qwen = tmp_path / "baseline-qwen.json"
    qwen.write_text(json.dumps({"cap_options_by_phase": _caps()}), "utf-8")
    with pytest.raises(ValueError, match="--loop-baseline"):
        _dry_run(
            monkeypatch,
            capsys,
            "--out", str(tmp_path / "out"),
            "--models", "qwen3.5-4b", "spark-x2.6-4b",
            "--conditions", "F2",
            "--loop-arm", "cap_p95",
            "--loop-baseline", f"qwen3.5-4b={qwen}",
        )  # fmt: skip


def test_loop_baseline_without_an_arm_is_refused(tmp_path, monkeypatch, capsys):
    with pytest.raises(SystemExit):
        _dry_run(
            monkeypatch,
            capsys,
            "--out", str(tmp_path / "out"),
            "--loop-baseline", f"qwen3.5-4b={tmp_path / 'b.json'}",
        )  # fmt: skip


def test_a_directory_holding_a_run_with_other_settings_is_refused(
    tmp_path, monkeypatch, capsys
):
    out = tmp_path / "out"
    args = ["--out", str(out), "--models", "qwen3.5-4b", "--conditions", "F2"]
    plan = _dry_run(monkeypatch, capsys, *args)
    (out).mkdir()
    (out / "matrix_plan.json").write_text(json.dumps(plan), "utf-8")
    # The same settings resume.
    assert _dry_run(monkeypatch, capsys, *args) == plan
    # Other settings in the same cell directory would mix two runs.
    with pytest.raises(SystemExit, match="retry_thinking_cutoff"):
        _dry_run(monkeypatch, capsys, *args, "--retry-thinking-cutoff")
    # Another condition is another cell.
    _dry_run(monkeypatch, capsys, *args[:-1], "F3", "--retry-thinking-cutoff")


def test_a_resume_with_another_time_limit_or_hold_is_refused(
    tmp_path, monkeypatch, capsys
):
    # Both come from env vars, which a resume in a fresh shell can lose.
    out = tmp_path / "out"
    args = ["--out", str(out), "--models", "qwen3.5-4b", "--conditions", "F2"]
    monkeypatch.setenv("FROGNANO_MAX_TOTAL_TIME_SEC", "3000")
    plan = _dry_run(monkeypatch, capsys, *args, "--no-gpu-temp-hold")
    assert plan[0]["max_total_time_sec"] == 3000
    assert plan[0]["gpu_temp_pause_c"] is None
    out.mkdir()
    (out / "matrix_plan.json").write_text(json.dumps(plan), "utf-8")
    with pytest.raises(SystemExit, match="gpu_temp_pause_c"):
        _dry_run(monkeypatch, capsys, *args)
    monkeypatch.delenv("FROGNANO_MAX_TOTAL_TIME_SEC")
    with pytest.raises(SystemExit, match="max_total_time_sec"):
        _dry_run(monkeypatch, capsys, *args, "--no-gpu-temp-hold")


def test_the_same_directory_spelled_otherwise_is_still_checked(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.chdir(tmp_path)
    args = ["--models", "qwen3.5-4b", "--conditions", "F2"]
    plan = _dry_run(monkeypatch, capsys, "--out", "out", *args)
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "matrix_plan.json").write_text(json.dumps(plan), "utf-8")
    absolute = ["--out", str(tmp_path / "out"), *args]
    assert len(_dry_run(monkeypatch, capsys, *absolute)) == 1
    with pytest.raises(SystemExit, match="retry_thinking_cutoff"):
        _dry_run(monkeypatch, capsys, *absolute, "--retry-thinking-cutoff")


def test_settings_an_older_plan_did_not_record_are_not_compared():
    cell = {"output_dir": "x", "model_slug": "qwen3.5-4b", "condition": "F2"}
    old = [{**cell, "tasks": "all"}]
    run_matrix.check_plan_matches(old, [{**cell, "loop_arm": None, "loop": {}}])
    with pytest.raises(SystemExit, match="tasks"):
        run_matrix.check_plan_matches(old, [{**cell, "tasks": 12}])


def test_the_plan_file_keeps_cells_run_before():
    qwen = {"output_dir": "a", "model_slug": "qwen3.5-4b", "condition": "F2", "v": 1}
    spark = {"output_dir": "b", "model_slug": "spark-x2.6-4b", "condition": "F2"}
    again = {**qwen, "output_dir": "/abs/a", "v": 2}
    assert run_matrix.merge_plans([qwen, spark], [again]) == [again, spark]
