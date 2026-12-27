"""Hidden-test grading for a coin-arena Harbor task (headless backend).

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
