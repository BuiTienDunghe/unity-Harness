"""Faults that need a fix at more than one place (docs/harness-v8-plan.md, section 4).

Every fault set before this one changes one place, or two places that each have their own test. Here
one bug sits at two or three places, and the task says how a half fix looks from outside:

closed       every partial fix leaves the visible tests saying exactly what they said before
cascade      one fix changes what the tests say, another one alone does not
inverse      one correct fix alone makes more visible tests fail
independent  every fix alone turns its own tests green (the control group)

    python scripts/multi_place_tasks.py build --split dev            # tasks/multi-place-dev
    python scripts/multi_place_tasks.py check --split dev            # Coin Arena, in the headless image
    python scripts/multi_place_tasks.py gate --split dev --out DIR   # all of them, real Unity Editor
    python scripts/multi_place_tasks.py hash --split exam

A task passes when, for every subset of its places that is repaired:
- all repaired: every visible and hidden test passes;
- fewer: at least one visible and one hidden test fail, without a compile error;
- the visible results fit the declared shape;
- the faulty project fails the same way in every repeat.
`check` and `gate` write the hidden tests that fail on the faulty project to
scripts/multi_place_targets.json; `build` puts them into expected.json.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib
import itertools
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import redrunner_tasks as rt  # noqa: E402

from frognano.harness.leaf_unity.refuted_edits import signature  # noqa: E402
from frognano.unity import yaml_edits as ye  # noqa: E402

REPO = rt.REPO
TARGETS = Path(__file__).with_name("multi_place_targets.json")
COIN_ARENA = REPO / "tasks" / "coin-arena-headless" / "c1-collision-inverted"
SHAPES = ("closed", "cascade", "inverse", "independent")
SPECS = {"dev": "multi_place_dev", "exam": "multi_place_exam"}
OUT = {split: REPO / "tasks" / f"multi-place-{split}" for split in SPECS}
IMAGE = "leaf-unity-headless:3"

# subset of repaired places -> what the tests say there
Failures = list[tuple[str, str]]


@dataclass
class MultiTask:
    id: str
    game: str  # redrunner | coin-arena
    shape: str
    report: str  # what a player sees; no file, object or number of places
    places: list[list[rt.FileEdit]]  # one entry per place: the edits that break it

    def __post_init__(self) -> None:
        if self.shape not in SHAPES or self.game not in ("redrunner", "coin-arena"):
            raise ValueError(f"{self.id}: unknown shape or game")
        if len(self.places) < 2:
            raise ValueError(f"{self.id}: fewer than two places")


def tasks(split: str) -> list[MultiTask]:
    found = importlib.import_module(SPECS[split]).TASKS
    ids = [t.id for t in found]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate task ids")
    return found


def subsets(n: int) -> list[tuple[int, ...]]:
    """Every subset of repaired places, the faulty project first and the solution last."""
    return [s for k in range(n + 1) for s in itertools.combinations(range(n), k)]


def tag(repaired: tuple[int, ...]) -> str:
    return "fixed-" + "-".join(str(i + 1) for i in repaired) if repaired else "buggy"


# --- files ------------------------------------------------------------------------------------


def _read(path: Path) -> str:
    with open(path, encoding="utf-8", newline="") as f:
        return f.read()


def clean_file(game: str, rel: str) -> str:
    if game == "redrunner":
        return rt.read_base(rel)
    fixed = COIN_ARENA / "solution" / "files" / rel
    return _read(fixed if fixed.is_file() else COIN_ARENA / "workspace" / rel)


def state(task: MultiTask, repaired: tuple[int, ...]) -> tuple[dict[str, str], list[list[ye.Location]]]:
    """The touched files with the given places repaired, and the location of each place still broken."""
    files = {rel: clean_file(task.game, rel) for place in task.places for rel, _ in place}
    locations = []
    for i, place in enumerate(task.places):
        if i not in repaired:
            locations.append(rt.apply_edits(files, place))
    return files, locations


# --- build ------------------------------------------------------------------------------------


def known_targets() -> dict[str, list[str]]:
    return json.loads(TARGETS.read_text("utf-8")) if TARGETS.is_file() else {}


def record_targets(found: dict[str, list[str]]) -> None:
    data = {**known_targets(), **found}
    TARGETS.write_text(json.dumps(dict(sorted(data.items())), indent=1) + "\n", encoding="utf-8")


def build_task(task: MultiTask, out: Path, targets: list[str]) -> dict:
    faulty, locations = state(task, ())
    dest = out / task.id
    if task.game == "redrunner":
        plain = rt.Task(
            task.id, "multi-place", task.shape, "drawn", task.report,
            [edit for place in task.places for edit in place], targets, [],
            alt_note="multi-place fault", near_note="near misses are the partial fixes",
        )
        expected = rt.build_task(plain, out)
    else:
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(COIN_ARENA, dest, ignore=shutil.ignore_patterns("solution"))
        for rel in (p.relative_to(COIN_ARENA / "solution" / "files").as_posix()
                    for p in (COIN_ARENA / "solution" / "files").rglob("*") if p.is_file()):
            rt.write(dest / "workspace" / rel, clean_file(task.game, rel))
        for rel, body in faulty.items():
            rt.write(dest / "workspace" / rel, body)
            rt.write(dest / "solution" / "files" / rel, clean_file(task.game, rel))
        rt.write(dest / "solution" / "solve.sh", (COIN_ARENA / "solution" / "solve.sh").read_bytes())
        for name in ("instruction.md", "instruction-unity.md"):
            rest = _read(COIN_ARENA / name).split("\n\n", 1)[1]
            rt.write(dest / name, f"Bug report: {task.report}\n\n{rest}")
        kinds = {loc.kind for place in locations for loc in place}
        expected = {
            "task": task.id,
            "kind": kinds.pop() if len(kinds) == 1 else "mixed",
            "difficulty": "drawn",
            "target_tests": targets,
            "fault_locations": [loc.to_dict() for place in locations for loc in place],
            "baseline_hidden_outcomes": json.loads((COIN_ARENA / "tests" / "expected.json").read_text("utf-8"))[
                "baseline_hidden_outcomes"
            ],
        }
    expected["shape"] = task.shape
    expected["report"] = task.report
    expected["places"] = [[loc.to_dict() for loc in place] for place in locations]
    rt.write(dest / "tests" / "expected.json", json.dumps(expected, indent=1) + "\n")
    # The partial fixes, as whole files: what the gate grades, and what an analysis compares with.
    for repaired in subsets(len(task.places))[1:-1]:
        for rel, body in state(task, repaired)[0].items():
            rt.write(dest / "tests" / "variants" / tag(repaired) / "files" / rel, body)
    return expected


def build(split: str, out: Path) -> None:
    targets = known_targets()
    rows = [(t, build_task(t, out, targets.get(t.id, []))) for t in tasks(split)]
    lines = [
        f"# Multi-place faults: {split}", "",
        "Generated by `scripts/multi_place_tasks.py build`; do not edit by hand. One bug, two or three places;",
        "see `docs/harness-v8-plan.md`, section 4. An agent under test never sees this table, `tests/` or `solution/`.", "",
        "| Task | Game | Shape | Places | Files | Kind | Hidden tests failing |", "|---|---|---|---:|---:|---|---:|",
    ]
    for t, e in rows:
        files = {rel for place in t.places for rel, _ in place}
        lines.append(f"| `{t.id}` | {t.game} | {t.shape} | {len(t.places)} | {len(files)} | {e['kind']} | "
                     f"{len(e['target_tests']) or 'not measured'} |")
    rt.write(out / "README.md", "\n".join(lines) + "\n")
    print(f"{len(rows)} tasks in {out}")


# --- what the results must look like ----------------------------------------------------------


def shape_of(visible: dict[tuple[int, ...], Failures]) -> str:
    said = {s: signature(f) for s, f in visible.items()}
    names = {s: {n for n, _ in f} for s, f in visible.items()}
    n = max(len(s) for s in visible)
    partial = [s for s in visible if len(s) < n]
    single = [(i,) for i in range(n)]
    if all(said[s] == said[()] for s in partial):
        return "closed"
    if any(len(names[s]) > len(names[()]) for s in single):
        return "inverse"
    if all(names[s] < names[()] for s in single):
        return "independent"
    changed = [s for s in single if said[s] != said[()]]
    return "cascade" if changed and len(changed) < n else "mixed"


def verdict(task: MultiTask, visible: dict[tuple[int, ...], Failures], hidden: dict[tuple[int, ...], Failures],
            compiled: dict[tuple[int, ...], bool]) -> list[str]:
    """What is wrong with the task; empty when it passes."""
    full = tuple(range(len(task.places)))
    wrong = [f"{tag(s)}: does not compile" for s, ok in compiled.items() if not ok]
    if visible[full] or hidden[full]:
        wrong.append(f"all places repaired, still failing: {sorted({n for n, _ in visible[full] + hidden[full]})}")
    for s in visible:
        if s != full:
            wrong += [f"{tag(s)}: no {kind} test fails" for kind, f in (("visible", visible), ("hidden", hidden)) if not f[s]]
    found = shape_of(visible)
    if found != task.shape:
        wrong.append(f"declared {task.shape}, looks {found}")
    return wrong


def summary(task: MultiTask, visible: dict[tuple[int, ...], Failures], hidden: dict[tuple[int, ...], Failures], wrong: list[str]) -> dict:
    return {
        "task": task.id, "shape": task.shape, "passed": not wrong, "wrong": wrong,
        "states": {tag(s): {"visible": sorted(n for n, _ in visible[s]), "hidden": sorted(n for n, _ in hidden[s]),
                            "says_the_same_as_buggy": signature(visible[s]) == signature(visible[()])} for s in visible},
    }


def report(rows: list[dict], out: Path | None) -> int:
    for r in rows:
        print(("ok   " if r["passed"] else "FAIL ") + f"{r['task']} ({r['shape']}) " + "; ".join(r["wrong"]))
        for name, s in r["states"].items():
            print(f"       {name:14} visible {s['visible']}{' (same)' if s['says_the_same_as_buggy'] and name != 'buggy' else ''}"
                  f" | hidden {len(s['hidden'])}")
    if out is not None:
        out.mkdir(parents=True, exist_ok=True)
        path = out / "summary.json"
        old = json.loads(path.read_text("utf-8")) if path.is_file() else {}
        path.write_text(json.dumps({**old, **{r["task"]: r for r in rows}}, indent=1), encoding="utf-8")
    bad = [r["task"] for r in rows if not r["passed"]]
    print(f"{len(rows) - len(bad)}/{len(rows)} passed" + (f"; failed: {bad}" if bad else ""))
    return 1 if bad else 0


# --- check: Coin Arena without Unity ----------------------------------------------------------

_IN_CONTAINER = r'''
import json, shutil, sys
from pathlib import Path
sys.path.insert(0, "/t/tests/runner")
from harness.backends.headless import HeadlessBackend
root = Path("/t")
for name in json.loads((root / "states.json").read_text()):
    ws = Path("/w") / name
    shutil.copytree(root / "workspace", ws)
    shutil.copytree(root / "states" / name, ws, dirs_exist_ok=True)
    shutil.copytree(root / "tests/hidden/Assets", ws / "Assets", dirs_exist_ok=True)
    row = {"state": name}
    for suite in ("visible", "hidden"):
        run = HeadlessBackend(timeout_s=200).run_tests(ws, [suite])
        row["compiled"] = run.compiled
        row[suite] = [[t.name, t.message or ""] for t in run.tests if t.outcome != "passed"]
        row[suite + "_ran"] = len(run.tests)
    print("ROW " + json.dumps(row), flush=True)
'''


def check_one(task: MultiTask, docker: str, repeat: int) -> dict:
    states = subsets(len(task.places))
    with tempfile.TemporaryDirectory(prefix="mp-") as tmp:
        root = Path(tmp)
        build_task(task, root / "b", [])
        shutil.copytree(root / "b" / task.id / "workspace", root / "t" / "workspace")
        shutil.copytree(root / "b" / task.id / "tests", root / "t" / "tests", ignore=shutil.ignore_patterns("variants"))
        names = {}
        for s in states:
            for k in range(repeat if not s else 1):
                name = tag(s) + (f"-r{k}" if k else "")
                names[name] = s
                for rel, body in state(task, s)[0].items():
                    rt.write(root / "t" / "states" / name / rel, body)
        rt.write(root / "t" / "states.json", json.dumps(list(names)))
        rt.write(root / "t" / "run.py", _IN_CONTAINER)
        packed = subprocess.run(["tar", "c", "-C", str(root), "t"], capture_output=True, check=True).stdout
    done = subprocess.run([docker, "run", "-i", "--rm", IMAGE, "sh", "-c", "tar x -C / && mkdir /w && python3 /t/run.py"],
                          input=packed, capture_output=True, timeout=600)
    rows = [json.loads(line[4:]) for line in done.stdout.decode("utf-8", "replace").splitlines() if line.startswith("ROW ")]
    if len(rows) != len(names):
        raise RuntimeError(f"{task.id}: {len(rows)} of {len(names)} states ran\n{done.stderr.decode('utf-8', 'replace')[-1500:]}")
    visible, hidden, compiled, wrong = {}, {}, {}, []
    for row in rows:
        s = names[row["state"]]
        v, h = [tuple(x) for x in row["visible"]], [tuple(x) for x in row["hidden"]]
        if not row["visible_ran"] or not row["hidden_ran"]:
            row["compiled"] = False
        if s in visible and (signature(v), signature(h)) != (signature(visible[s]), signature(hidden[s])):
            wrong.append(f"{row['state']}: another result than the first run")
        visible.setdefault(s, v)
        hidden.setdefault(s, h)
        compiled[s] = compiled.get(s, True) and row["compiled"]
    return summary(task, visible, hidden, wrong + verdict(task, visible, hidden, compiled))


def check(args: argparse.Namespace) -> int:
    chosen = [t for t in tasks(args.split) if t.game == "coin-arena" and (not args.task or t.id in args.task)]
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        rows = list(pool.map(lambda t: check_one(t, args.docker, args.repeat), chosen))
    record_targets({r["task"]: r["states"]["buggy"]["hidden"] for r in rows if r["passed"]})
    return report(rows, Path(args.out) if args.out else None)


# --- gate: the real Editor --------------------------------------------------------------------


def _failures(xml: Path) -> Failures:
    found = []
    for case in ET.parse(xml).getroot().iter("test-case"):
        if case.get("result") != "Passed":
            message = case.find("./failure/message")
            found.append((case.get("name", ""), (message.text or "") if message is not None else ""))
    return sorted(found)


def gate(args: argparse.Namespace) -> int:
    from frognano.datasets.workspace import apply_overlay, library_seed_for, task_workspace
    from frognano.unity.evaluator import HiddenAssembly, UnityEvaluator, UnityGrade, build_project
    from frognano.unity.session import remove_path, short_name

    out = Path(args.out)
    built = Path(args.tasks) if args.tasks else OUT[args.split]
    evaluator = UnityEvaluator(workspace_root=Path(args.workspace_root), library_seed=Path(args.library_seed),
                               timeout_sec=args.timeout)
    suites = {"redrunner": HiddenAssembly("RedRunner.Tests.Visible", "PlayMode"),
              "coin-arena": HiddenAssembly("CoinArena.Tests.Visible", "EditMode")}

    def run_state(task: MultiTask, s: tuple[int, ...], attempt: int) -> tuple[Failures, Failures, bool]:
        """(visible, hidden, compiled) of one state; kept on disk, so an interrupted gate goes on where it stopped."""
        folder = out / "evidence" / task.id / f"{tag(s)}-{attempt}"
        files = state(task, s)[0]
        digest = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()
        kept = folder / "result.json"
        if kept.is_file():
            row = json.loads(kept.read_text("utf-8"))
            if row["digest"] == digest:
                return [tuple(x) for x in row["visible"]], [tuple(x) for x in row["hidden"]], row["compiled"]
        task_dir = built / task.id
        started = time.time()
        with tempfile.TemporaryDirectory(prefix="mp-gate-", ignore_cleanup_errors=True) as tmp:
            overlay, assets = Path(tmp) / "o", Path(tmp) / "Assets"
            shutil.copytree(task_workspace(task_dir).path / "Assets", assets)
            for rel, body in files.items():
                rt.write(overlay / rel, body)
            apply_overlay(assets, overlay / "Assets")
            short = hashlib.sha1(f"{task.id}{s}{attempt}".encode()).hexdigest()[:5]
            hidden_grade = evaluator.grade(task_dir, assets, baseline=None, tag=short, evidence_dir=folder / "hidden")
            grade = UnityGrade(status="graded")
            project = evaluator.workspace_root / ("vis-" + short_name(task.id, short))
            try:
                build_project(task_dir, assets, project, library_seed_for(evaluator.library_seed, task_dir))
                evaluator._run_assembly(project, suites[task.game], grade, folder / "visible")
            finally:
                remove_path(project)
        for g in (hidden_grade, grade):
            if g.status != "graded":
                raise RuntimeError(f"{task.id} {tag(s)}: the Editor gave no result: {g.notes}")
        compiled = not hidden_grade.compile_errors and not grade.compile_errors
        hidden = [f for xml in sorted((folder / "hidden").glob("*.xml")) for f in _failures(xml)]
        visible = [f for xml in sorted((folder / "visible").glob("*.xml")) for f in _failures(xml)]
        rt.write(kept, json.dumps({"digest": digest, "visible": visible, "hidden": hidden, "compiled": compiled,
                                   "seconds": round(time.time() - started, 1)}, indent=1))
        print(f"  {task.id} {tag(s)} #{attempt}: visible {len(visible)}, hidden {len(hidden)}, {time.time() - started:.0f} s", flush=True)
        return visible, hidden, compiled

    def one(task: MultiTask) -> dict:
        visible, hidden, compiled, wrong = {}, {}, {}, []
        for s in subsets(len(task.places)):
            for attempt in range(args.repeat if not s else 1):
                v, h, ok = run_state(task, s, attempt)
                if s in visible and (signature(v), signature(h)) != (signature(visible[s]), signature(hidden[s])):
                    wrong.append(f"{tag(s)} #{attempt}: another result than the first run")
                visible.setdefault(s, v)
                hidden.setdefault(s, h)
                compiled[s] = compiled.get(s, True) and ok
        return summary(task, visible, hidden, wrong + verdict(task, visible, hidden, compiled))

    chosen = [t for t in tasks(args.split) if not args.task or t.id in args.task]
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        rows = list(pool.map(one, chosen))
    record_targets({r["task"]: r["states"]["buggy"]["hidden"] for r in rows if r["passed"]})
    return report(rows, out)


# --- hash -------------------------------------------------------------------------------------


def hashes(out: Path) -> str:
    rows = {d.name: rt.tree_hash(d) for d in sorted(out.iterdir()) if (d / "task.toml").is_file()}
    rows["_all"] = hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()
    (out / "HASHES.json").write_text(json.dumps(rows, indent=1) + "\n", encoding="utf-8")
    return rows["_all"]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("command", choices=("build", "check", "gate", "hash"))
    ap.add_argument("--split", choices=sorted(SPECS), required=True)
    ap.add_argument("--task", action="append")
    ap.add_argument("--out", help="build: the task folder; check and gate: where the evidence goes")
    ap.add_argument("--tasks", help="gate: the built tasks (default: the folder of the split)")
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--repeat", type=int, default=5)
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument("--docker", default="docker.exe" if shutil.which("docker.exe") else "docker")
    root = Path(os.environ.get("FROGNANO_UNITY_WORKSPACES", str(Path.home() / "uw"))) / "eval"
    ap.add_argument("--workspace-root", default=str(root))
    ap.add_argument("--library-seed", default=str(root / "_seed-{project}"))
    args = ap.parse_args()
    if args.command == "build":
        build(args.split, Path(args.out) if args.out else OUT[args.split])
        return 0
    if args.command == "hash":
        print(hashes(Path(args.out) if args.out else OUT[args.split]))
        return 0
    if args.command == "gate" and not args.out:
        ap.error("gate needs --out")
    return check(args) if args.command == "check" else gate(args)


if __name__ == "__main__":
    raise SystemExit(main())
