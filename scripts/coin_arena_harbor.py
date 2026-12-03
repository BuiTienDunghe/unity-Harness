"""Turn the legacy coin-arena pilot tasks into Harbor tasks that Leaf can run.

PLAN.md step 3, first half (no Unity needed): the 10 pilot tasks become local
Harbor tasks graded by the headless backend (dotnet + NUnit), so upstream Leaf
runs on the game tasks through DockerTaskRuntime with no harness change. This is
the "Leaf without Unity tooling" baseline; F0-F4 feedback and Unity batchmode
grading come later.

    python scripts/coin_arena_harbor.py build-image   # docker image leaf-unity-headless:3
    python scripts/coin_arena_harbor.py export        # tasks/coin-arena-headless/ (needs dotnet 8)

Each task directory holds:
  workspace/   the game with the task's mutation applied; no hidden tests
  tests/       hidden EditMode tests, a pristine copy of Assets/Tests, the
               verifier's own copy of the headless runner, grade.py, expected.json
  solution/    the reference fix (the files the mutation changed, restored)

Grading follows harness/evaluator.py of the pilot: success = the project
compiles and every target hidden test that runs headlessly passes (PlayMode
targets cannot run here and are skipped, as in the headless pilot). Regressions,
skipped targets and corrupted assets are reported in reward.json, not scored.
"""

from __future__ import annotations

import argparse
import filecmp
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PILOT = REPO / "legacy" / "unity-harness-pilot"
IMAGE = "leaf-unity-headless:3"
IMAGE_DIR = REPO / "docker" / "leaf-unity-headless"
DEFAULT_OUT = REPO / "tasks" / "coin-arena-headless"
RUNNER_FILES = (
    "harness/__init__.py",
    "harness/unity_yaml.py",
    "harness/unity_index.py",
    "harness/backends/__init__.py",
    "harness/backends/base.py",
    "harness/backends/headless.py",
    "harness/backends/asset_ops.py",
    "harness/backends/headless_shim/HeadlessTestConfig.cs",
)

TASK_TOML = """version = "1.0"

[agent]
timeout_sec = 1800

[verifier]
timeout_sec = 600

[environment]
docker_image = "{image}"
workdir = "/app"
cpus = 2
memory = "4G"
"""

INSTRUCTION = """{prompt}

The game is a Unity 2022.3 project (coin-arena) in /app. The Unity Editor is not
available, and there is no .csproj or .sln to build. To compile the game code and
run the visible tests, run this shell command from /app, with no arguments:

    run-unity-tests

(`./run-unity-tests` works too.) It compiles the plain C# game code and runs the
visible EditMode tests with dotnet and NUnit; it cannot run PlayMode tests or code
that uses UnityEngine. Prefabs and the scene are Unity YAML files under Assets/.

Fix the project so the game behaves as described. Do not modify anything under
Assets/Tests.
"""

# Used instead of instruction.md when the run has a Unity Editor (unity.enabled).
# Same text except for the paragraph on how to compile and test.
INSTRUCTION_UNITY = """{prompt}

The game is a Unity 2022.3 project (coin-arena) in /app. A Unity Editor has the
project open, with the scene Assets/Scenes/Main.unity loaded. To compile the game
code and run the visible tests, call the run_tests tool (EditMode by default; it
can also run PlayMode tests). The other Unity tools read the Editor console,
inspect and edit prefabs and scene objects through the Editor, and look up C#
types. Prefabs and the scene are Unity YAML files under Assets/.

Fix the project so the game behaves as described. Do not modify anything under
Assets/Tests.
"""

TEST_SH = """#!/bin/bash
mkdir -p /logs/verifier
python3 /tests/grade.py
"""

GRADE_PY = '''"""Hidden-test grading for a coin-arena Harbor task (headless backend).

Runs on a copy of the agent's workspace, with Assets/Tests restored from the
pristine copy and the hidden tests added, using the verifier's own runner copy.
"""
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

TESTS = Path("/tests")
sys.path.insert(0, str(TESTS / "runner"))
from harness.backends.headless import HeadlessBackend  # noqa: E402
from harness.unity_yaml import UnityFile, UnityYamlError  # noqa: E402

expected = json.loads((TESTS / "expected.json").read_text())
workspace = Path(os.environ.get("LEAF_UNITY_WORKSPACE", "/app"))
root = Path(tempfile.mkdtemp(prefix="grade-"))
ws = root / "ws"
shutil.copytree(workspace, ws, ignore=shutil.ignore_patterns("Library", "Temp", "Logs", "obj", ".git"))
shutil.rmtree(ws / "Assets" / "Tests", ignore_errors=True)
shutil.copytree(TESTS / "pristine" / "Tests", ws / "Assets" / "Tests")
shutil.copytree(TESTS / "hidden" / "Assets", ws / "Assets", dirs_exist_ok=True)

corrupted = []
for path in sorted((ws / "Assets").rglob("*")):
    if path.suffix in (".prefab", ".unity"):
        try:
            UnityFile.load(path)
        except (UnityYamlError, UnicodeDecodeError) as error:
            corrupted.append(f"{path.relative_to(ws).as_posix()}: {error}")

run = HeadlessBackend(timeout_s=420).run_tests(ws, ["hidden"])
outcomes = {test.name: test.outcome for test in run.tests}
targets = {name: outcomes.get(name, "missing") for name in expected["target_tests"]}
evaluated = {name: outcome for name, outcome in targets.items() if outcome != "missing"}
success = run.compiled and bool(evaluated) and all(o == "passed" for o in evaluated.values())
baseline = expected["baseline_hidden_outcomes"]
regressions = sorted(
    name
    for name, outcome in outcomes.items()
    if baseline.get(name) == "passed"
    and outcome in ("failed", "error")
    and name not in targets
)
if not run.compiled:
    regressions = ["<compile>"]
report = {
    "reward": 1.0 if success else 0.0,
    "task": expected["task"],
    "kind": expected["kind"],
    "compiled": run.compiled,
    "targets": targets,
    "not_evaluated_headless": sorted(n for n, o in targets.items() if o == "missing"),
    "regressions": regressions,
    "clean_success": bool(success) and not regressions,
    "corrupted_assets": corrupted,
    "compile_errors": [e.__dict__ for e in run.compile_errors[:10]],
}
Path("/logs/verifier").mkdir(parents=True, exist_ok=True)
Path("/logs/verifier/reward.json").write_text(json.dumps(report))
print("GRADE " + json.dumps(report))
shutil.rmtree(root, ignore_errors=True)
'''

SOLVE_SH = """#!/bin/bash
# Reference fix: restore the files the task's mutation changed.
set -e
cp -r /solution/files/. /app/
"""


def _pilot_modules():
    sys.path.insert(0, str(PILOT))
    from harness.backends.headless import HeadlessBackend
    from harness.tasks import IGNORE, install_hidden_tests, load_tasks, materialize

    return HeadlessBackend, IGNORE, install_hidden_tests, load_tasks, materialize


def _write(path: Path, text: str) -> None:
    # LF and UTF-8 on every host: these files run inside Linux containers.
    path.write_text(text, encoding="utf-8", newline="\n")


def copy_runner(dest: Path) -> None:
    for relative in RUNNER_FILES:
        target = dest / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(PILOT / relative, target)


def write_image_context(context: Path) -> None:
    context.mkdir(parents=True, exist_ok=True)
    shutil.copy2(IMAGE_DIR / "Dockerfile", context / "Dockerfile")
    shutil.copy2(IMAGE_DIR / "run-unity-tests", context / "run-unity-tests")
    copy_runner(context / "runner")


def build_image(tag: str, docker: str, context_only: Path | None) -> None:
    if context_only is not None:
        write_image_context(context_only)
        return
    with tempfile.TemporaryDirectory(prefix="leaf-unity-image-") as tmp:
        write_image_context(Path(tmp))
        subprocess.run([docker, "build", "-t", tag, tmp], check=True)


def _differing_files(clean: Path, mutated: Path) -> tuple[list[str], list[str]]:
    changed, added = [], []
    for path in sorted(mutated.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(mutated).as_posix()
        original = clean / relative
        if not original.exists():
            added.append(relative)
        elif not filecmp.cmp(original, path, shallow=False):
            changed.append(relative)
    for path in sorted(clean.rglob("*")):
        relative = path.relative_to(clean).as_posix()
        if path.is_file() and not (mutated / relative).exists():
            changed.append(relative)
    return changed, added


def export(out: Path, image: str, task_ids: list[str] | None) -> list[str]:
    HeadlessBackend, IGNORE, install_hidden_tests, load_tasks, materialize = (
        _pilot_modules()
    )
    tasks = load_tasks(PILOT / "tasks" / "pilot", task_ids)
    backend = HeadlessBackend()
    with tempfile.TemporaryDirectory(prefix="coin-arena-export-") as tmp:
        scratch = Path(tmp)
        clean = scratch / "clean"
        shutil.copytree(tasks[0].game_dir(), clean, ignore=IGNORE)
        baseline_ws = scratch / "baseline"
        shutil.copytree(clean, baseline_ws)
        install_hidden_tests(tasks[0], baseline_ws)
        baseline = {
            test.name: test.outcome
            for test in backend.run_tests(baseline_ws, ["hidden"]).tests
        }
        if not baseline:
            raise RuntimeError("hidden tests did not run on the clean project")
        written = []
        for task in tasks:
            mutated = scratch / task.id
            materialized = materialize(task, mutated)
            changed, added = _differing_files(clean, mutated)
            if added:
                raise RuntimeError(f"{task.id}: mutation added files {added}")
            if not changed:
                raise RuntimeError(f"{task.id}: mutation changed nothing")
            task_dir = out / task.id
            if task_dir.exists():
                shutil.rmtree(task_dir)
            (task_dir / "environment").mkdir(parents=True)
            _write(
                task_dir / "environment" / "Dockerfile",
                f"FROM {image}\nWORKDIR /app\n",
            )
            _write(task_dir / "task.toml", TASK_TOML.format(image=image))
            _write(
                task_dir / "instruction.md",
                INSTRUCTION.format(prompt=task.prompt.strip()),
            )
            _write(
                task_dir / "instruction-unity.md",
                INSTRUCTION_UNITY.format(prompt=task.prompt.strip()),
            )
            shutil.copytree(mutated, task_dir / "workspace")

            tests = task_dir / "tests"
            tests.mkdir()
            _write(tests / "test.sh", TEST_SH)
            _write(tests / "grade.py", GRADE_PY)
            copy_runner(tests / "runner")
            shutil.copytree(task.hidden_dir() / "Assets", tests / "hidden" / "Assets")
            shutil.copytree(clean / "Assets" / "Tests", tests / "pristine" / "Tests")
            _write(
                tests / "expected.json",
                json.dumps(
                    {
                        "task": task.id,
                        "kind": task.kind,
                        "difficulty": task.difficulty,
                        "target_tests": task.target_tests,
                        "fault_locations": materialized.fault_locations,
                        "baseline_hidden_outcomes": baseline,
                    },
                    indent=1,
                    sort_keys=True,
                )
                + "\n",
            )

            solution = task_dir / "solution"
            for relative in changed:
                target = solution / "files" / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(clean / relative, target)
            _write(solution / "solve.sh", SOLVE_SH)
            written.append(task.id)
    return written


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    build = sub.add_parser("build-image", help="build the headless Docker image")
    build.add_argument("--tag", default=IMAGE)
    build.add_argument("--docker", default="docker")
    build.add_argument(
        "--context-only",
        type=Path,
        help="write the build context here instead of building (custom proxy/CA setups)",
    )
    exp = sub.add_parser("export", help="write the Harbor tasks")
    exp.add_argument("--out", type=Path, default=DEFAULT_OUT)
    exp.add_argument("--image", default=IMAGE)
    exp.add_argument("--task", action="append", dest="tasks")
    args = parser.parse_args()
    if args.command == "build-image":
        build_image(args.tag, args.docker, args.context_only)
        return 0
    for task_id in export(args.out, args.image, args.tasks):
        print(task_id)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
