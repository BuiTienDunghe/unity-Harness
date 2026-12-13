"""The Unity batchmode evaluator without a Unity Editor: project, parsing, grading."""

import json
from pathlib import Path

import pytest

from frognano.unity import evaluator as unity_evaluator
from frognano.unity.evaluator import (
    HiddenAssembly,
    UnityEvaluator,
    build_project,
    compile_errors,
    expand_targets,
    grade_outcomes,
    hidden_assemblies,
    parse_results,
)

TASKS = Path(__file__).resolve().parents[1] / "tasks" / "coin-arena-headless"
EDIT = HiddenAssembly("Game.Tests.Hidden", "EditMode")
PLAY = HiddenAssembly("Game.Tests.HiddenPlayMode", "PlayMode")
BASELINE = {"Target": "passed", "Other": "passed", "Scene": "passed"}


def _task(tmp_path, targets=("Target", "Scene")):
    """A task folder shaped like the coin-arena ones, with two hidden assemblies."""
    task = tmp_path / "t1-demo"
    files = {
        "workspace/Assets/Scripts/Game.cs": "task version",
        "workspace/Assets/Tests/Visible/Visible.cs": "pristine visible test",
        "workspace/Packages/manifest.json": "{}",
        "workspace/ProjectSettings/ProjectVersion.txt": "m_EditorVersion: 2022.3",
        "workspace/Library/stale.txt": "must not be copied",
        "tests/pristine/Tests/Visible/Visible.cs": "pristine visible test",
        "tests/hidden/Assets/Tests/Hidden/EditMode/Hidden.cs": "hidden edit test",
        "tests/hidden/Assets/Tests/Hidden/EditMode/E.asmdef": json.dumps(
            {"name": EDIT.name, "includePlatforms": ["Editor"]}
        ),
        "tests/hidden/Assets/Tests/Hidden/PlayMode/P.asmdef": json.dumps(
            {"name": PLAY.name, "includePlatforms": []}
        ),
        "tests/expected.json": json.dumps({"target_tests": list(targets)}),
    }
    for relative, text in files.items():
        path = task / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return task


def _kept_assets(tmp_path):
    """What an episode left behind: a fix, an edited visible test, a new file."""
    assets = tmp_path / "assets_seed-0"
    for relative, text in {
        "Scripts/Game.cs": "fixed by the agent",
        "Tests/Visible/Visible.cs": "weakened by the agent",
        "Tests/Visible/Extra.cs": "added by the agent",
    }.items():
        path = assets / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return assets


def _xml(path, **results):
    cases = "".join(
        f'<test-case name="{name}" fullname="A.B.{name}" result="{result}"/>'
        for name, result in results.items()
    )
    path.write_text(f"<test-run><test-suite>{cases}</test-suite></test-run>")


def _evaluator(tmp_path, monkeypatch, editor):
    """An evaluator whose Editor is the function `editor(project, assembly, xml, log)`."""
    evaluator = UnityEvaluator(
        workspace_root=tmp_path / "ws", library_seed=tmp_path / "seed"
    )
    monkeypatch.setattr(evaluator, "_run_editor", editor)
    monkeypatch.setattr(unity_evaluator.time, "sleep", lambda seconds: None)
    return evaluator


def _passing_editor(project, assembly, results, log):
    (project / "Library").mkdir(exist_ok=True)
    log.write_text("Test run completed.")
    if assembly.platform == "EditMode":
        _xml(results, Target="Passed", Other="Passed")
    else:
        _xml(results, Scene="Passed")
    return 0, False


# --- project and parsing -----------------------------------------------------


def test_hidden_assemblies_of_the_coin_arena_tasks():
    hidden = TASKS / "a1-player-missing-health" / "tests" / "hidden" / "Assets"
    assert hidden_assemblies(hidden) == [
        HiddenAssembly("CoinArena.Tests.Hidden", "EditMode"),
        HiddenAssembly("CoinArena.Tests.HiddenPlayMode", "PlayMode"),
    ]


def test_project_takes_the_kept_assets_but_the_pristine_and_hidden_tests(tmp_path):
    task, assets = _task(tmp_path), _kept_assets(tmp_path)
    seed = tmp_path / "seed"
    (seed / "PackageCache").mkdir(parents=True)
    dest = tmp_path / "ws" / "eval"
    dest.parent.mkdir()
    build_project(task, assets, dest, seed)
    assert (dest / "Assets" / "Scripts" / "Game.cs").read_text() == "fixed by the agent"
    visible = dest / "Assets" / "Tests" / "Visible"
    assert (visible / "Visible.cs").read_text() == "pristine visible test"
    assert not (visible / "Extra.cs").exists()
    assert (dest / "Assets" / "Tests" / "Hidden" / "EditMode" / "Hidden.cs").is_file()
    assert (dest / "Packages" / "manifest.json").is_file()
    assert (dest / "ProjectSettings" / "ProjectVersion.txt").is_file()
    assert (dest / "Library" / "PackageCache").is_dir()
    assert not (dest / "Library" / "stale.txt").exists()
    # The kept Assets are evidence of the episode: graded from a copy.
    assert (assets / "Tests" / "Visible" / "Visible.cs").read_text().startswith("weak")
    with pytest.raises(FileNotFoundError):
        build_project(task, tmp_path / "missing", tmp_path / "ws" / "other", seed)


def test_a_workspace_left_by_an_earlier_grade_is_replaced(tmp_path, monkeypatch):
    """Exam of 2026-12-13: Windows kept a grade's folder, and the next grade of
    that task under the same name failed instead of building afresh."""
    task, assets = _task(tmp_path), _kept_assets(tmp_path)
    seed = tmp_path / "seed"
    (seed / "PackageCache").mkdir(parents=True)
    dest = tmp_path / "ws" / "eval"
    (dest / "Assets").mkdir(parents=True)
    (dest / "Assets" / "left-over.txt").write_text("from the earlier grade")
    build_project(task, assets, dest, seed)
    assert not (dest / "Assets" / "left-over.txt").exists()
    assert (dest / "Assets" / "Scripts" / "Game.cs").read_text() == "fixed by the agent"
    # One that still cannot be removed stops the grade, as before.
    monkeypatch.setattr(unity_evaluator, "remove_path", lambda path, **kw: False)
    with pytest.raises(FileExistsError):
        build_project(task, assets, dest, seed)


def test_results_and_compile_errors_are_read_from_editor_output(tmp_path):
    xml = tmp_path / "r.xml"
    _xml(xml, A="Passed", B="Failed", C="Skipped", D="Inconclusive", E="Weird")
    assert parse_results(xml) == {
        "A": "passed",
        "B": "failed",
        "C": "skipped",
        "D": "skipped",
        "E": "error",
    }
    log = (
        "C:\\ws\\eval\\Assets\\Scripts\\Game.cs(12,5): error CS0103: The name 'x'\n"
        "Assets/Scripts/Game.cs(12,5): error CS0103: The name 'x'\n"
        "Assets/Scripts/Other.cs(3,1): error CS1002: ; expected\n"
        "warning CS0168: unused\n"
    )
    assert compile_errors(log, Path("C:\\ws\\eval")) == [
        "Assets/Scripts/Game.cs(12,5): error CS0103: The name 'x'",
        "Assets/Scripts/Other.cs(3,1): error CS1002: ; expected",
    ]


# --- grading rules -----------------------------------------------------------


def test_a_target_that_did_not_run_is_not_a_pass():
    # The headless grade.py skips such targets (it cannot run PlayMode).
    outcomes = {"Target": "passed", "Other": "passed"}
    graded = grade_outcomes(["Target", "Scene"], outcomes, BASELINE, compiled=True)
    assert graded["reward"] == 0.0 and graded["targets"]["Scene"] == "missing"
    assert graded["clean_success"] is False


def test_regressions_count_every_test_of_the_solved_project():
    outcomes = {"Target": "passed", "Other": "failed", "Scene": "passed"}
    graded = grade_outcomes(["Target"], outcomes, BASELINE, compiled=True)
    assert (graded["reward"], graded["clean_success"]) == (1.0, False)
    assert graded["regressions"] == ["Other"]
    # A PlayMode test that is no target of this task still counts.
    outcomes = {"Target": "passed", "Other": "passed", "Scene": "failed"}
    graded = grade_outcomes(["Target"], outcomes, BASELINE, compiled=True)
    assert graded["regressions"] == ["Scene"] and graded["reward"] == 1.0
    clean = {"Target": "passed", "Other": "passed", "Scene": "passed"}
    graded = grade_outcomes(["Target", "Scene"], clean, BASELINE, compiled=True)
    assert (graded["reward"], graded["clean_success"]) == (1.0, True)
    broken = grade_outcomes(["Target"], {}, BASELINE, compiled=False)
    assert broken == {
        "reward": 0.0,
        "targets": {"Target": "missing"},
        "regressions": ["<compile>"],
        "clean_success": False,
    }


# --- the evaluator around a faked Editor -------------------------------------


def test_grade_runs_each_assembly_and_keeps_the_evidence(tmp_path, monkeypatch):
    task, assets = _task(tmp_path), _kept_assets(tmp_path)
    calls = []

    def editor(project, assembly, results, log):
        calls.append(
            (assembly, (project / "Assets" / "Scripts" / "Game.cs").read_text())
        )
        return _passing_editor(project, assembly, results, log)

    evaluator = _evaluator(tmp_path, monkeypatch, editor)
    grade = evaluator.grade(
        task, assets, baseline=BASELINE, tag="seed0", evidence_dir=tmp_path / "ev"
    )
    assert calls == [(EDIT, "fixed by the agent"), (PLAY, "fixed by the agent")]
    assert (grade.status, grade.reward, grade.clean_success) == ("graded", 1.0, True)
    assert grade.outcomes == BASELINE and grade.compiled is True
    assert [run["tests"] for run in grade.runs] == [2, 1]
    assert sorted(p.name for p in (tmp_path / "ev").iterdir()) == [
        "EditMode.log",
        "EditMode.xml",
        "PlayMode.log",
        "PlayMode.xml",
    ]
    # Nothing of the throwaway project is left; the first Library became the seed.
    assert [p.name for p in (tmp_path / "ws").iterdir()] == []
    assert (tmp_path / "seed").is_dir()


def test_a_timeout_is_an_error_not_a_score(tmp_path, monkeypatch):
    task, assets = _task(tmp_path), _kept_assets(tmp_path)

    def editor(project, assembly, results, log):
        if assembly.platform == "PlayMode":
            return None, True  # killed after the timeout
        return _passing_editor(project, assembly, results, log)

    grade = _evaluator(tmp_path, monkeypatch, editor).grade(
        task, assets, baseline=BASELINE, tag="x"
    )
    assert grade.status == "error" and grade.reward is None
    assert grade.clean_success is None and "Editor killed" in grade.notes[0]
    assert not (tmp_path / "seed").exists()


def test_an_editor_that_writes_no_results_is_an_error(tmp_path, monkeypatch):
    task, assets = _task(tmp_path), _kept_assets(tmp_path)

    def editor(project, assembly, results, log):
        log.write_text("No valid Unity Editor license found.")
        return 1, False

    grade = _evaluator(tmp_path, monkeypatch, editor).grade(
        task, assets, baseline=BASELINE, tag="x"
    )
    assert grade.status == "error" and grade.reward is None
    assert "exited with code 1" in grade.notes[0]


def test_a_project_that_does_not_compile_is_graded_zero(tmp_path, monkeypatch):
    task, assets = _task(tmp_path), _kept_assets(tmp_path)
    seen = []

    def editor(project, assembly, results, log):
        seen.append(assembly.platform)
        log.write_text(
            f"{project}\\Assets\\Scripts\\Game.cs(4,9): error CS1002: ; expected\n"
        )
        return 1, False

    grade = _evaluator(tmp_path, monkeypatch, editor).grade(
        task, assets, baseline=BASELINE, tag="x"
    )
    assert seen == ["EditMode"]  # the second assembly would fail the same way
    assert (grade.status, grade.reward, grade.compiled) == ("graded", 0.0, False)
    assert grade.compile_errors == [
        "Assets/Scripts/Game.cs(4,9): error CS1002: ; expected"
    ]
    assert grade.regressions == ["<compile>"] and grade.clean_success is False


def test_tests_that_vanish_are_an_error_not_a_pass(tmp_path, monkeypatch):
    # Only the EditMode target is a target here; without the check below the
    # missing PlayMode run would go unnoticed.
    task, assets = _task(tmp_path, targets=("Target",)), _kept_assets(tmp_path)

    def editor(project, assembly, results, log):
        log.write_text("done")
        if assembly.platform == "EditMode":
            _xml(results, Target="Passed", Other="Passed")
        else:
            _xml(results)  # a result file with no test in it
        return 0, False

    grade = _evaluator(tmp_path, monkeypatch, editor).grade(
        task, assets, baseline=BASELINE, tag="x"
    )
    assert grade.status == "error" and grade.reward is None
    assert any("did not run: ['Scene']" in note for note in grade.notes)
    # Recording a baseline (none given yet) still needs every assembly to run.
    grade = _evaluator(tmp_path, monkeypatch, editor).grade(
        task, assets, baseline=None, tag="y"
    )
    assert grade.status == "error" and any("no test ran" in n for n in grade.notes)


def test_a_timed_out_editor_is_killed_with_its_helpers(tmp_path, monkeypatch):
    killed = []

    class Hung:
        pid = 4242

        def wait(self, timeout=None):
            raise unity_evaluator.subprocess.TimeoutExpired("Unity", timeout)

    monkeypatch.setattr(
        unity_evaluator, "find_editor", lambda config: Path("Unity.exe")
    )
    monkeypatch.setattr(unity_evaluator.subprocess, "Popen", lambda *a, **k: Hung())
    monkeypatch.setattr(unity_evaluator, "kill_tree", killed.append)
    evaluator = UnityEvaluator(workspace_root=tmp_path, timeout_sec=1)
    assert evaluator._run_editor(
        tmp_path / "p", PLAY, tmp_path / "r", tmp_path / "l"
    ) == (
        None,
        True,
    )
    assert [process.pid for process in killed] == [4242]


def test_an_interrupted_grade_leaves_no_editor(tmp_path, monkeypatch):
    # Ctrl-C while the runner grades a run after its last job.
    killed = []

    class Running:
        pid = 4343

        def wait(self, timeout=None):
            raise KeyboardInterrupt

    monkeypatch.setattr(
        unity_evaluator, "find_editor", lambda config: Path("Unity.exe")
    )
    monkeypatch.setattr(unity_evaluator.subprocess, "Popen", lambda *a, **k: Running())
    monkeypatch.setattr(unity_evaluator, "kill_tree", killed.append)
    evaluator = UnityEvaluator(workspace_root=tmp_path)
    with pytest.raises(KeyboardInterrupt):
        evaluator._run_editor(tmp_path / "p", EDIT, tmp_path / "r", tmp_path / "l")
    assert [process.pid for process in killed] == [4343]


def test_evaluator_from_the_run_config(tmp_path):
    from frognano.config import UnityGradingConfig

    evaluator = UnityEvaluator.from_config(
        UnityGradingConfig(
            enabled=True,
            workspace_root=tmp_path / "eval",
            library_seed=tmp_path / "eval" / "_library-seed",
            editor_path="Unity.exe",
            timeout_sec=42,
        )
    )
    assert evaluator.workspace_root == (tmp_path / "eval").resolve()
    assert evaluator.library_seed == (tmp_path / "eval" / "_library-seed").resolve()
    assert (evaluator.editor_path, evaluator.timeout_sec) == ("Unity.exe", 42)
    assert UnityEvaluator.from_config(UnityGradingConfig()).library_seed is None


def test_project_folder_names_stay_short_and_unique():
    from frognano.unity.session import short_name

    assert short_name("a1-noop", "seed-0") == "a1-noop-seed-0"
    long_a = short_name("rr-test-a1-coin-extra-collider", "near-wrong-coin-0")
    long_b = short_name("rr-test-a1-coin-extra-collider", "near-wrong-coin-1")
    assert len(long_a) == len(long_b) == 40 and long_a != long_b
    assert long_a.startswith("rr-test-a1-coin-extra-col")


def test_the_all_tests_target_is_every_test_that_passes_when_solved():
    """rr-test-a1-groundcheck-ref lists ["*"]; the exam evaluator looked for a
    test named "*" and could not grade the task (2026-12-13)."""
    assert expand_targets(["Target"], {}, BASELINE) == ["Target"]
    baseline = {"Target": "passed", "Other": "passed", "Flaky": "skipped"}
    assert expand_targets(["*"], {}, baseline) == ["Other", "Target"]
    # The solution itself, before there is a baseline: every test that ran.
    ran = {"A": "passed", "B": "passed"}
    assert expand_targets(["*"], ran, {}) == ["A", "B"]
    solved = grade_outcomes(["*"], ran, {}, compiled=True)
    assert (solved["reward"], solved["targets"]) == (1.0, ran)
    broken = grade_outcomes(["*"], {"A": "passed", "B": "failed"}, ran, compiled=True)
    assert broken["reward"] == 0.0 and broken["targets"]["B"] == "failed"
    assert grade_outcomes(["*"], ran, ran, compiled=True)["clean_success"] is True
    assert grade_outcomes(["*"], {}, {}, compiled=True)["reward"] == 0.0
