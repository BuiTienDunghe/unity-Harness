"""Grade a Unity task with the real Editor in batchmode (the outer evaluator).

The headless verifier of the coin-arena tasks compiles the Unity-independent
part of the game with dotnet and cannot run PlayMode tests. This evaluator runs
every hidden test assembly, EditMode and PlayMode, in a Unity Editor on a
throwaway project:

    Packages/, ProjectSettings/   from the task's workspace/ (materialized from
                                  its base project if it has one)
    Assets/                       the state to grade (an episode's kept Assets/,
                                  rebuilt from the workspace if only the
                                  changes were kept: frognano/unity/kept_assets.py)
    Assets/Tests                  restored from the task's pristine copy
                                  (tests/pristine/Tests, else the workspace's own)
    hidden tests                  added from the task's tests/hidden

It is separate from the Editor an agent works in (frognano/unity/session.py):
it starts its own process for each test assembly, needs no MCP server, and the
project it builds does not contain the MCP package.

Three things are stricter here than in the headless grade.py:
- a target test that did not run is a failure (headless skips PlayMode targets);
- a run that produced no result for a reason that is not the project's own
  compile error (timeout, no result file, a test that vanished) is reported as
  status "error" and is not scored;
- regressions are measured against outcomes recorded on the solved project by
  this same evaluator, so the PlayMode tests count too.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from frognano.config import UnityConfig, UnityGradingConfig
from frognano.datasets.workspace import (
    copy_library_seed,
    library_seed_for,
    task_workspace,
)
from frognano.unity.kept_assets import restore_assets
from frognano.unity.session import find_editor, kill_tree, remove_path, short_name

logger = logging.getLogger(__name__)
_SEED_SAVE_LOCK = threading.Lock()

_SKIP = shutil.ignore_patterns("Assets", "Library", "Temp", "Logs", "obj", ".git")
_OUTCOMES = {
    "Passed": "passed",
    "Failed": "failed",
    "Skipped": "skipped",
    "Inconclusive": "skipped",
}
_COMPILE_ERROR = re.compile(r"^(.*?\.cs\(\d+,\d+\): error CS\d+: .*)$", re.M)


@dataclass(frozen=True)
class HiddenAssembly:
    name: str
    platform: str  # "EditMode" or "PlayMode", as Unity's -testPlatform takes it


@dataclass
class UnityGrade:
    """Result of grading one project state.

    status "graded": reward and clean_success are meaningful.
    status "error": the Editor did not deliver results; nothing is scored.
    """

    status: str
    reward: float | None = None
    clean_success: bool | None = None
    compiled: bool | None = None
    targets: dict[str, str] = field(default_factory=dict)
    regressions: list[str] = field(default_factory=list)
    outcomes: dict[str, str] = field(default_factory=dict)
    compile_errors: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    runs: list[dict[str, Any]] = field(default_factory=list)
    seconds: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def hidden_assemblies(hidden_assets: Path) -> list[HiddenAssembly]:
    """Test assemblies under tests/hidden/Assets, EditMode first.

    An assembly definition restricted to the Editor platform is an EditMode
    test assembly; any other one runs in PlayMode.
    """
    found = []
    for path in sorted(hidden_assets.rglob("*.asmdef")):
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        platforms = list(data.get("includePlatforms") or [])
        mode = "EditMode" if platforms == ["Editor"] else "PlayMode"
        found.append(HiddenAssembly(str(data["name"]), mode))
    return sorted(found, key=lambda item: (item.platform != "EditMode", item.name))


def build_project(
    task_dir: Path, assets: Path, dest: Path, library_seed: Path | None = None
) -> None:
    """Assemble the project to grade. `assets` is copied, never changed.

    `assets` is a full Assets/ folder or a kept diff of one; `library_seed` is
    the seed path for this task (`{project}` already filled in).
    """
    if dest.exists() and not remove_path(dest):
        # Names are unique per task and grade (tag), so a folder there is left
        # from an earlier grade whose clean-up Windows refused (a file still held
        # by the Editor's helpers): the exam of 2026-12-13 lost a reference grade
        # to that. Only one that still cannot be removed stops this grade.
        raise FileExistsError(f"evaluator workspace already exists: {dest}")
    if not assets.is_dir():
        raise FileNotFoundError(f"no Assets folder to grade: {assets}")
    tests = task_dir / "tests"
    workspace = task_workspace(task_dir)
    shutil.copytree(workspace.path, dest, ignore=_SKIP)
    restore_assets(
        assets, dest / "Assets", base=workspace.path / "Assets", key=workspace.key
    )
    # The agent may have edited or deleted the visible tests and their support
    # code; the hidden tests are built against the pristine copy.
    shutil.rmtree(dest / "Assets" / "Tests", ignore_errors=True)
    pristine = tests / "pristine" / "Tests"
    if not pristine.is_dir():  # the task's own, as the agent was given them
        pristine = workspace.path / "Assets" / "Tests"
    if pristine.is_dir():
        shutil.copytree(pristine, dest / "Assets" / "Tests")
    shutil.copytree(tests / "hidden" / "Assets", dest / "Assets", dirs_exist_ok=True)
    if library_seed is not None and library_seed.is_dir():
        copy_library_seed(library_seed, dest / "Library")


def parse_results(xml_path: Path) -> dict[str, str]:
    """Outcome per test method from an NUnit 3 result file."""
    outcomes = {}
    for case in ET.parse(xml_path).getroot().iter("test-case"):
        result = case.get("result", "")
        outcomes[case.get("name", "")] = _OUTCOMES.get(result, "error")
    return outcomes


def compile_errors(log_text: str, project: Path | None = None) -> list[str]:
    """C# compile errors in an Editor log, once each, with project-relative paths."""
    root = "" if project is None else str(project).replace("\\", "/").rstrip("/") + "/"
    seen: list[str] = []
    for match in _COMPILE_ERROR.finditer(log_text):
        line = match.group(1).strip().replace("\\", "/")
        if root and line.startswith(root):
            line = line[len(root) :]
        if line not in seen:
            seen.append(line)
    return seen


ALL_TESTS = "*"


def expand_targets(
    target_tests: list[str], outcomes: dict[str, str], baseline: dict[str, str]
) -> list[str]:
    """The target tests by name. A task whose fault breaks the whole game (an
    exception in every test, rr-test-a1-groundcheck-ref) lists ["*"]: every test
    that passes on the solved project, as the task gate reads it
    (scripts/redrunner_tasks.py, check_task). Grading the solution itself there
    is no baseline yet, and "*" is every test that ran."""
    if list(target_tests) != [ALL_TESTS]:
        return list(target_tests)
    if baseline:
        return sorted(name for name, outcome in baseline.items() if outcome == "passed")
    return sorted(outcomes)


def grade_outcomes(
    target_tests: list[str],
    outcomes: dict[str, str],
    baseline: dict[str, str],
    *,
    compiled: bool,
) -> dict[str, Any]:
    """Reward, regressions and clean_success from test outcomes.

    `baseline` holds this evaluator's outcomes on the solved project. A hidden
    test that passed there and does not pass now is a regression, unless it is
    a target (targets decide the reward instead).
    """
    targets = {
        name: outcomes.get(name, "missing")
        for name in expand_targets(target_tests, outcomes, baseline)
    }
    success = (
        compiled
        and bool(targets)
        and all(outcome == "passed" for outcome in targets.values())
    )
    regressions = sorted(
        name
        for name, before in baseline.items()
        if before == "passed"
        and name not in targets
        and outcomes.get(name, "missing") != "passed"
    )
    if not compiled:
        regressions = ["<compile>"]
    return {
        "reward": 1.0 if success else 0.0,
        "targets": targets,
        "regressions": regressions,
        "clean_success": bool(success) and not regressions,
    }


class UnityEvaluator:
    """Runs hidden tests in batchmode and grades the result."""

    def __init__(
        self,
        *,
        workspace_root: Path,
        library_seed: Path | None = None,
        editor_path: str | None = None,
        timeout_sec: int = 300,
    ) -> None:
        self.workspace_root = workspace_root.expanduser().resolve()
        self.library_seed = (
            None if library_seed is None else library_seed.expanduser().resolve()
        )
        self.editor_path = editor_path
        self.timeout_sec = timeout_sec

    @classmethod
    def from_config(cls, config: UnityGradingConfig) -> "UnityEvaluator":
        return cls(
            workspace_root=config.workspace_root,
            library_seed=config.library_seed,
            editor_path=config.editor_path,
            timeout_sec=config.timeout_sec,
        )

    def grade(
        self,
        task_dir: Path,
        assets: Path,
        *,
        baseline: dict[str, str] | None,
        tag: str,
        evidence_dir: Path | None = None,
    ) -> UnityGrade:
        """Grade `assets` for the task in `task_dir`.

        With `baseline` None nothing is known about the solved project, so no
        regression is reported and clean_success equals the reward; that mode
        is for recording the baseline itself.
        """
        started = time.monotonic()
        expected = json.loads(
            (task_dir / "tests" / "expected.json").read_text(encoding="utf-8")
        )
        assemblies = hidden_assemblies(task_dir / "tests" / "hidden" / "Assets")
        project = self.workspace_root / ("eval-" + short_name(task_dir.name, tag))
        self.workspace_root.mkdir(parents=True, exist_ok=True)
        grade = UnityGrade(status="graded")
        seed = library_seed_for(self.library_seed, task_dir)
        try:
            build_project(task_dir, assets, project, seed)
            for assembly in assemblies:
                self._run_assembly(project, assembly, grade, evidence_dir)
                if grade.compile_errors or grade.status == "error":
                    # The next assembly would stop on the same compile errors;
                    # after an Editor failure nothing will be scored anyway.
                    break
            self._save_library_seed(project, grade, seed)
        finally:
            if not remove_path(project):
                grade.notes.append(f"evaluator workspace not removed: {project}")
        grade.compiled = not grade.compile_errors
        known = baseline or {}
        if grade.compiled and grade.status == "graded":
            missing = sorted(set(known) - set(grade.outcomes))
            if missing:
                grade.status = "error"
                grade.notes.append(f"tests of the baseline did not run: {missing}")
            ran = {run["assembly"] for run in grade.runs if run["tests"]}
            silent = [a.name for a in assemblies if a.name not in ran]
            if silent:
                grade.status = "error"
                grade.notes.append(f"no test ran in: {silent}")
        if grade.status == "graded":
            scored = grade_outcomes(
                list(expected["target_tests"]),
                grade.outcomes,
                known,
                compiled=bool(grade.compiled),
            )
            grade.reward = scored["reward"]
            grade.targets = scored["targets"]
            grade.regressions = scored["regressions"]
            grade.clean_success = scored["clean_success"]
        grade.seconds = round(time.monotonic() - started, 1)
        return grade

    # --- one Editor process per test assembly ---------------------------

    def _run_assembly(
        self,
        project: Path,
        assembly: HiddenAssembly,
        grade: UnityGrade,
        evidence_dir: Path | None,
    ) -> None:
        results = project.parent / f"{project.name}.{assembly.platform}.xml"
        log = project.parent / f"{project.name}.{assembly.platform}.log"
        started = time.monotonic()
        returncode, timed_out = self._run_editor(project, assembly, results, log)
        text = log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
        errors = compile_errors(text, project)
        outcomes: dict[str, str] = {}
        if results.exists():
            try:
                outcomes = parse_results(results)
            except ET.ParseError as exc:
                grade.status = "error"
                grade.notes.append(
                    f"{assembly.platform}: unreadable result file: {exc}"
                )
        if timed_out:
            grade.status = "error"
            grade.notes.append(
                f"{assembly.platform}: no result after {self.timeout_sec}s, Editor killed"
            )
        elif errors:
            grade.compile_errors.extend(
                error for error in errors if error not in grade.compile_errors
            )
        elif not results.exists():
            grade.status = "error"
            grade.notes.append(
                f"{assembly.platform}: Editor exited with code {returncode} and "
                "wrote no result file"
            )
        grade.outcomes.update(outcomes)
        grade.runs.append(
            {
                "assembly": assembly.name,
                "platform": assembly.platform,
                "returncode": returncode,
                "tests": len(outcomes),
                "seconds": round(time.monotonic() - started, 1),
            }
        )
        for path in (results, log):
            if evidence_dir is not None and path.exists():
                evidence_dir.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, evidence_dir / f"{assembly.platform}{path.suffix}")
            remove_path(path, attempts=6)

    def _run_editor(
        self, project: Path, assembly: HiddenAssembly, results: Path, log: Path
    ) -> tuple[int | None, bool]:
        """Run one test assembly; returns (exit code, timed out)."""
        editor = find_editor(UnityConfig(editor_path=self.editor_path))
        command = [
            str(editor),
            "-batchmode",
            "-nographics",
            "-projectPath",
            str(project),
            "-runTests",
            "-testPlatform",
            assembly.platform,
            "-assemblyNames",
            assembly.name,
            "-testResults",
            str(results),
            "-logFile",
            str(log),
        ]
        process = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            return process.wait(timeout=self.timeout_sec), False
        except subprocess.TimeoutExpired:
            # Ends the import workers and the shader compiler too; a plain
            # kill leaves them holding the project folder.
            kill_tree(process)
            return None, True
        except BaseException:
            # Interrupted (Ctrl-C while the runner grades): leave no Editor.
            kill_tree(process)
            raise

    def _save_library_seed(
        self, project: Path, grade: UnityGrade, seed: Path | None = None
    ) -> None:
        """First run: keep the imported Library so later Editors start warm.

        `seed` is this task's seed path; by default the configured one.
        """
        seed = self.library_seed if seed is None else seed
        library = project / "Library"
        if seed is None or seed.exists() or not library.is_dir():
            return
        if grade.status != "graded" or grade.compile_errors:
            return  # do not seed later projects from a failed import
        # Several grades may finish together (unity_grading.workers): one saves
        # the seed, through a temporary folder, so no project copies half of one.
        with _SEED_SAVE_LOCK:
            if seed.exists():
                return
            partial = seed.with_name(f"{seed.name}.partial-{os.getpid()}")
            try:
                shutil.rmtree(partial, ignore_errors=True)
                copy_library_seed(library, partial)
                partial.rename(seed)
            except OSError:
                logger.warning(
                    "Could not save the evaluator Library seed", exc_info=True
                )
                shutil.rmtree(partial, ignore_errors=True)
