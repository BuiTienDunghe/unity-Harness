"""Free requests: ask the agent for any change to RedRunner, run it, and read what it did.

    python scripts/free_tasks.py new ID --request TEXT [--level A|B]
    python scripts/free_tasks.py list
    python scripts/free_tasks.py build [ID ...]
    python scripts/free_tasks.py check ID [ID ...] [--repeat 2]
    python scripts/free_tasks.py smoke ID
    python scripts/free_tasks.py run ID [--models qwen3.5-4b frognano-4b] [--dry-run]
    python scripts/free_tasks.py show ID [--run DIR]

A request is a folder tasks/free-requests/<ID>/ (docs/free-requests.md):

    request.json      what to ask and how to grade it (below)
    visible/*.cs      optional: tests the agent sees, added to Assets/Tests/Visible
    hidden/*.cs       optional: tests only the grader runs, added to the hidden PlayMode suite
    solution/Assets/  optional: whole files of the sample solution (new scripts, for example)

request.json:

    id        "free-..." (the folder name)
    level     "A": nothing decides whether the request was met; the grade says only whether
                   every existing hidden test still passes (target "*"), and the report shows the
                   agent's diff for a person to judge. An agent that changes nothing also passes.
              "B": the request comes with criteria: hidden tests that fail on the game as it is
                   and pass on the sample solution (`targets`), checked by `check` before a run.
    request   the request the agent gets, one paragraph (it becomes the instruction's first
              paragraph, which the harness reads as the task's report)
    spec      optional: new design values, {"JumpRiseMax": "7.2f"}: `public const float` fields
              of Assets/Tests/TestKit/Spec.cs, which the visible and hidden tests check against
    relax     optional: test methods the request makes wrong, removed from the visible and the
              hidden suite of this task (for example Jump_OnlyFromGround for a double jump)
    targets   level B: the hidden tests that decide the grade (bare method names, as in
              tests/expected.json of the other task sets)
    solution  level B: text edits of the sample solution, [{"path", "old", "new"}]; each `old`
              must occur exactly once in the game file
    note      optional: anything a reader of the task should know

`build` writes one Harbor task per request to tasks/free/<ID>/, in the layout of
scripts/redrunner_tasks.py: the base project games/redrunner plus an overlay that holds only the
test changes (Spec values, relaxed or added visible tests), the hidden tests, the sample solution
and tests/expected.json. Nothing of the game itself is changed: the agent starts from the
original game.

`check` grades a task with the Unity evaluator, without a model (CPU only):
  - the game as it is: level A passes every hidden test; level B fails exactly the targets and
    passes every other hidden test, by test outcome and not by a compile error;
  - the sample solution (level B): every hidden test passes and the visible suite passes;
  - every grade is repeated `--repeat` times and must come out the same.
It writes tasks/free/<ID>/CHECK.json; `run` refuses a level-B task whose check did not pass for
the current build.

`smoke` runs one episode with a scripted client instead of a model: the agent's Docker
container and Unity Editor with the A2 flags, the visible tests, the sample solution written with
Edit, the visible tests again, then the Unity grade (no GPU). It shows a task works end to end
before a run spends GPU time on it.

`run` runs the agent (needs the model server: it uses the GPU) with configs/free-a2.yaml, the
flags of the A2 arm of the exams, in its own folders and Unity bridge ports, then writes the
report. `show` writes the report of a finished run: ket-qua.md beside the run.

The V5 flags are not offered: they are written for bug reports (peer consistency, "finish when
the visible tests pass") and would push an agent back towards the original game.
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import redrunner_tasks as rt  # noqa: E402

from frognano.datasets.workspace import task_workspace  # noqa: E402

REPO = rt.REPO
BASE = rt.BASE
HIDDEN = rt.HIDDEN
SOURCES = REPO / "tasks" / "free-requests"
TASKS = REPO / "tasks" / "free"
RUNS = REPO.parent / "phase0" / "runs" / "free"
CONFIG = REPO / "configs" / "free-a2.yaml"

SPEC_FILE = "Assets/Tests/TestKit/Spec.cs"
VISIBLE_FILE = "Assets/Tests/Visible/VisibleKeypointTests.cs"
VISIBLE_DIR = "Assets/Tests/Visible"
HIDDEN_FILE = (
    "Tests/Hidden/PlayMode/HiddenKeypointTests.cs"  # under tests/hidden/Assets
)
HIDDEN_DIR = "Tests/Hidden/PlayMode"
CHECK_FILE = "CHECK.json"
DIFF_FILE = ".frognano-assets-diff.json"

# Bump when the built layout changes, so `run` sees older builds as stale.
BUILDER_VERSION = 1
ID_RE = re.compile(r"^free-[a-z0-9][a-z0-9-]{1,30}$")
VALUE_RE = re.compile(r"^-?\d+(\.\d+)?f$")
LEVELS = ("A", "B")
KEYS = {"id", "level", "request", "spec", "relax", "targets", "solution", "note"}

# The bridge ports of free runs: the demo's Live runner and the exams use the default 6410-6499.
FREE_PORTS = "6500-6549"
MODELS = ("qwen3.5-4b", "frognano-4b")

INSTRUCTION_UNITY = """Request: {request}

The game is a Unity 2022.3 project (RedRunner, a 2D endless runner) in /app. A Unity Editor has
the project open, with the scene Assets/Scenes/Play.unity loaded. To compile the game code and
run the visible tests, call the run_tests tool; the visible tests are PlayMode tests. The other
Unity tools read the Editor console, inspect and edit prefabs and scene objects through the
Editor, and look up C# types. Prefabs, scenes and other assets are Unity YAML files under Assets/.

Change the project so the game does what the request asks, and keep the rest of the game as it
is. {tests_note} Do not modify anything under Assets/Tests.
"""

INSTRUCTION = """Request: {request}

The game is a Unity 2022.3 project (RedRunner, a 2D endless runner) in /app. The Unity Editor is
not available here, so the game cannot be compiled or played, and the visible tests (PlayMode
tests under Assets/Tests) cannot be run. Prefabs, scenes and other assets are Unity YAML files
under Assets/.

Change the project so the game does what the request asks, and keep the rest of the game as it
is. {tests_note} Do not modify anything under Assets/Tests.
"""

NOTE_A = (
    "The visible tests check the original design of the game. A visible test that fails only "
    "because of the requested change is expected: name it in your final message."
)
NOTE_B = "The visible tests check the design of the game, already updated for this request{spec}."


class RequestError(ValueError):
    """A request folder is malformed, or its edits do not apply to the game."""


@dataclass
class Request:
    id: str
    level: str
    request: str
    folder: Path
    spec: dict[str, str] = field(default_factory=dict)
    relax: list[str] = field(default_factory=list)
    targets: list[str] = field(default_factory=list)
    solution: list[dict[str, str]] = field(default_factory=list)
    note: str = ""

    @property
    def visible_files(self) -> list[Path]:
        return sorted((self.folder / "visible").glob("*.cs"))

    @property
    def hidden_files(self) -> list[Path]:
        return sorted((self.folder / "hidden").glob("*.cs"))

    @property
    def solution_files(self) -> list[Path]:
        root = self.folder / "solution"
        return (
            sorted(p for p in root.rglob("*") if p.is_file()) if root.is_dir() else []
        )


# --- reading a request ----------------------------------------------------------------------------


def one_paragraph(text: str) -> str:
    """The request as one paragraph: the harness takes the instruction up to its first blank line
    as the task's report (frognano/harness/leaf_unity/extension.py)."""
    return " ".join(str(text).split())


def load_request(folder: Path) -> Request:
    path = folder / "request.json"
    if not path.is_file():
        raise RequestError(f"{folder}: no request.json")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise RequestError(f"{path}: {exc}") from exc
    if not isinstance(data, dict):
        raise RequestError(f"{path}: expected a JSON object")
    unknown = sorted(set(data) - KEYS)
    if unknown:
        raise RequestError(f"{path}: unknown keys {unknown}; known: {sorted(KEYS)}")
    rid = str(data.get("id") or "")
    if rid != folder.name:
        raise RequestError(f"{path}: id {rid!r} is not the folder name {folder.name!r}")
    if not ID_RE.match(rid):
        raise RequestError(f"{path}: id must match {ID_RE.pattern}")
    level = str(data.get("level") or "").upper()
    if level not in LEVELS:
        raise RequestError(f"{path}: level must be A or B")
    text = one_paragraph(data.get("request") or "")
    if len(text) < 10:
        raise RequestError(f"{path}: the request is empty or too short")
    spec = data.get("spec") or {}
    if not isinstance(spec, dict) or not all(
        isinstance(k, str) and isinstance(v, str) and VALUE_RE.match(v)
        for k, v in spec.items()
    ):
        raise RequestError(
            f'{path}: spec must map names to float literals such as "7.2f"'
        )
    relax = data.get("relax") or []
    targets = data.get("targets") or []
    solution = data.get("solution") or []
    for name, value in (("relax", relax), ("targets", targets)):
        if not isinstance(value, list) or not all(
            isinstance(v, str) and v for v in value
        ):
            raise RequestError(f"{path}: {name} must be a list of test names")
    if not isinstance(solution, list) or not all(
        isinstance(e, dict)
        and set(e) == {"path", "old", "new"}
        and all(isinstance(e[k], str) for k in e)
        and e["old"]
        for e in solution
    ):
        raise RequestError(
            f'{path}: solution must be a list of {{"path", "old", "new"}}'
        )
    req = Request(
        id=rid,
        level=level,
        request=text,
        folder=folder,
        spec=dict(spec),
        relax=list(relax),
        targets=list(targets),
        solution=list(solution),
        note=str(data.get("note") or ""),
    )
    if level == "A":
        if req.targets or req.solution or req.solution_files or req.hidden_files:
            raise RequestError(
                f"{path}: level A has no criteria: no targets, solution or hidden tests"
            )
    else:
        if not req.targets:
            raise RequestError(
                f"{path}: level B needs the target tests that decide the grade"
            )
        if not (req.solution or req.solution_files):
            raise RequestError(f"{path}: level B needs a sample solution")
        if "*" in req.targets:
            raise RequestError(f'{path}: "*" is level A; name the target tests')
    for edit in req.solution:
        _check_game_path(edit["path"], path)
    for file in req.solution_files:
        rel = file.relative_to(folder / "solution").as_posix()
        _check_game_path(rel, path)
    for file in [*req.visible_files, *req.hidden_files]:
        if not re.match(r"^[A-Za-z0-9_]+\.cs$", file.name):
            raise RequestError(
                f"{file}: test file names are letters, digits and _ only"
            )
    return req


def _check_game_path(rel: str, where: Path) -> None:
    parts = Path(rel).parts
    if not rel.startswith("Assets/") or ".." in parts or "\\" in rel:
        raise RequestError(f"{where}: {rel!r} is not a path under Assets/")
    if rel.startswith("Assets/Tests"):
        raise RequestError(f"{where}: the solution may not change Assets/Tests ({rel})")


def request_folders(ids: list[str] | None = None) -> list[Path]:
    folders = (
        sorted(p for p in SOURCES.iterdir() if (p / "request.json").is_file())
        if SOURCES.is_dir()
        else []
    )
    if ids:
        known = {p.name: p for p in folders}
        missing = [i for i in ids if i not in known]
        if missing:
            raise RequestError(f"no request folder for {missing} in {SOURCES}")
        folders = [known[i] for i in ids]
    return folders


# --- text edits -----------------------------------------------------------------------------------


def read_text(path: Path) -> str:
    # newline="" keeps the file's own line endings; a BOM stays as the first character.
    with open(path, encoding="utf-8", newline="") as f:
        return f.read()


def edit_text(text: str, edit, *, what: str) -> str:
    """Apply `edit` (str -> str) to `text` with LF line endings, then restore CRLF if it had them."""
    crlf = "\r\n" in text
    work = text.replace("\r\n", "\n")
    work = edit(work)
    return work.replace("\n", "\r\n") if crlf else work


def replace_once(text: str, old: str, new: str, *, what: str) -> str:
    def edit(work: str) -> str:
        o, n = old.replace("\r\n", "\n"), new.replace("\r\n", "\n")
        count = work.count(o)
        if count != 1:
            raise RequestError(
                f"{what}: the text to replace occurs {count} times, not once: {o[:80]!r}"
            )
        return work.replace(o, n, 1)

    return edit_text(text, edit, what=what)


def override_spec(text: str, values: dict[str, str]) -> str:
    """Spec.cs with new `public const float` values."""

    def edit(work: str) -> str:
        for name, value in values.items():
            pattern = re.compile(
                rf"(public const float {re.escape(name)}\s*=\s*)(-?[0-9.]+f)(\s*;)"
            )
            found = pattern.findall(work)
            if len(found) != 1:
                raise RequestError(f"Spec.cs: no single `public const float {name}`")
            work = pattern.sub(lambda m: m.group(1) + value + m.group(3), work, count=1)
        return work

    return edit_text(text, edit, what="Spec.cs")


def test_names(text: str) -> list[str]:
    return re.findall(r"\bIEnumerator\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(", text)


def remove_tests(text: str, names: list[str], *, what: str) -> str:
    """The test file without the [UnityTest] methods `names` (one line, or attribute plus body)."""

    def edit(work: str) -> str:
        for name in names:
            lines = work.split("\n")
            hits = [
                i
                for i, line in enumerate(lines)
                if re.search(rf"\bIEnumerator\s+{re.escape(name)}\s*\(", line)
            ]
            if len(hits) != 1:
                raise RequestError(f"{what}: {len(hits)} test methods named {name}")
            i = hits[0]
            line = lines[i].strip()
            if line.startswith("[UnityTest]") and line.endswith("}"):
                start, end = i, i
            else:
                start = i
                if i > 0 and lines[i - 1].strip() == "[UnityTest]":
                    start = i - 1
                depth, seen, end = 0, False, i
                for j in range(i, len(lines)):
                    depth += lines[j].count("{") - lines[j].count("}")
                    seen = seen or "{" in lines[j]
                    if seen and depth <= 0:
                        end = j
                        break
                else:
                    raise RequestError(f"{what}: the body of {name} does not close")
                if end + 1 < len(lines) and not lines[end + 1].strip():
                    end += 1
            work = "\n".join(lines[:start] + lines[end + 1 :])
        return work

    return edit_text(text, edit, what=what)


def script_meta(rel: str) -> str:
    """A .cs.meta with a GUID fixed by the path, so a rebuild writes the same bytes and the
    Editor has nothing to generate in Assets/Tests (the harness watches that folder)."""
    guid = hashlib.md5(("frognano-free:" + rel).encode()).hexdigest()
    return (
        "fileFormatVersion: 2\n"
        f"guid: {guid}\n"
        "MonoImporter:\n"
        "  externalObjects: {}\n"
        "  serializedVersion: 2\n"
        "  defaultReferences: []\n"
        "  executionOrder: 0\n"
        "  icon: {instanceID: 0}\n"
        "  userData: \n"
        "  assetBundleName: \n"
        "  assetBundleVariant: \n"
    )


# --- building -------------------------------------------------------------------------------------


def source_hash(req: Request) -> str:
    """Everything a build reads: the request folder, the game files it changes, the hidden suite."""
    h = hashlib.sha256(f"builder {BUILDER_VERSION}\n".encode())
    for p in sorted(req.folder.rglob("*")):
        if p.is_file():
            h.update(b"src:" + p.relative_to(req.folder).as_posix().encode() + b"\n")
            h.update(p.read_bytes())
    for rel in sorted({SPEC_FILE, VISIBLE_FILE, *(e["path"] for e in req.solution)}):
        h.update(b"base:" + rel.encode() + b"\n")
        if (BASE / rel).is_file():
            h.update((BASE / rel).read_bytes())
    h.update(b"hidden:" + rt.tree_hash(HIDDEN).encode())
    return h.hexdigest()


def build_request(req: Request, out: Path) -> dict[str, Any]:
    dest = out / req.id
    if dest.exists():
        shutil.rmtree(dest)
    overlay: dict[str, str] = {}

    # What the agent's project differs in from the game: only its tests.
    if req.spec:
        overlay[SPEC_FILE] = override_spec(read_text(BASE / SPEC_FILE), req.spec)
    visible_text = read_text(BASE / VISIBLE_FILE)
    hidden_text = read_text(HIDDEN / HIDDEN_FILE)
    visible_names, hidden_names = set(test_names(visible_text)), set(
        test_names(hidden_text)
    )
    unknown = [n for n in req.relax if n not in visible_names | hidden_names]
    if unknown:
        raise RequestError(f"{req.id}: relax names tests that do not exist: {unknown}")
    drop_visible = [n for n in req.relax if n in visible_names]
    drop_hidden = [n for n in req.relax if n in hidden_names]
    if drop_visible:
        overlay[VISIBLE_FILE] = remove_tests(
            visible_text, drop_visible, what=VISIBLE_FILE
        )
    for file in req.visible_files:
        rel = f"{VISIBLE_DIR}/{file.name}"
        if (BASE / rel).exists():
            raise RequestError(f"{req.id}: {rel} exists in the game already")
        overlay[rel] = read_text(file)
        overlay[rel + ".meta"] = script_meta(rel)
    for rel, body in overlay.items():
        rt.write(dest / "workspace" / rel, body)

    # The sample solution: the files it changes, whole, relative to the agent's project.
    solution: dict[str, str] = {}
    for edit in req.solution:
        rel = edit["path"]
        if rel not in solution:
            if not (BASE / rel).is_file():
                raise RequestError(
                    f"{req.id}: the solution edits {rel}, which the game does not have"
                )
            solution[rel] = read_text(BASE / rel)
        solution[rel] = replace_once(
            solution[rel], edit["old"], edit["new"], what=f"{req.id}: {rel}"
        )
    for rel, body in solution.items():
        rt.write(dest / "solution" / "files" / rel, body)
    for file in req.solution_files:
        rel = file.relative_to(req.folder / "solution").as_posix()
        target = dest / "solution" / "files" / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(file, target)

    # The hidden suite: the game's own, without the relaxed tests, plus the request's criteria.
    hidden = dest / "tests" / "hidden" / "Assets"
    shutil.copytree(HIDDEN, hidden)
    if drop_hidden:
        rt.write(
            hidden / HIDDEN_FILE,
            remove_tests(hidden_text, drop_hidden, what=HIDDEN_FILE),
        )
    for file in req.hidden_files:
        rel = f"{HIDDEN_DIR}/{file.name}"
        if (hidden / rel).exists():
            raise RequestError(f"{req.id}: hidden test file {file.name} exists already")
        rt.write(hidden / rel, read_text(file))
        rt.write(hidden / (rel + ".meta"), script_meta("hidden/" + rel))

    if req.level == "A":
        note = NOTE_A
    else:
        note = NOTE_B.format(
            spec=(
                " (its design values are in Assets/Tests/TestKit/Spec.cs)"
                if req.spec
                else ""
            )
        )
    rt.write(
        dest / "workspace.json",
        json.dumps({"base": "games/redrunner", "project": "redrunner"}, indent=1)
        + "\n",
    )
    rt.write(dest / "task.toml", rt.TASK_TOML)
    rt.write(
        dest / "environment" / "Dockerfile",
        "FROM leaf-unity-headless:3\nWORKDIR /app\n",
    )
    rt.write(
        dest / "instruction.md",
        INSTRUCTION.format(request=req.request, tests_note=note),
    )
    rt.write(
        dest / "instruction-unity.md",
        INSTRUCTION_UNITY.format(request=req.request, tests_note=note),
    )
    rt.write(
        dest / "solution" / "solve.sh",
        "#!/bin/bash\n# Sample solution: copy the files it changes.\nset -e\n"
        "if [ -d /solution/files ]; then cp -r /solution/files/. /app/; fi\n",
    )
    rt.write(
        dest / "tests" / "test.sh",
        "#!/bin/bash\n# Graded by the Unity evaluator on the host ([verifier] kind = \"unity\").\necho 'not used'\nexit 1\n",
    )
    gold = "".join(
        rt.unified(rel, read_text(BASE / rel), body)
        for rel, body in sorted(solution.items())
    )
    rt.write(dest / "tests" / "gold.patch", gold)
    rt.write(dest / "tests" / "request.json", read_text(req.folder / "request.json"))
    expected = {
        # The keys of scripts/redrunner_tasks.py build_task, so the run report reads these tasks.
        "task": req.id,
        "split": "free",
        "family": f"FREE-{req.level}",
        "kind": "free",
        "difficulty": "unknown",
        "target_tests": ["*"] if req.level == "A" else list(req.targets),
        "target_keypoints": [],
        "fault_locations": [],
        "also_acceptable_locations": [],
        "alternative_fix": None,
        "alternative_note": "a free request has no single fix",
        "near_misses": [],
        "near_miss_note": "a free request has no near-miss fix",
        "pair": None,
        "report": req.request,
        "free": {
            "level": req.level,
            "spec": req.spec,
            "relax": req.relax,
            "visible_tests_added": [f.name for f in req.visible_files],
            "hidden_tests_added": [f.name for f in req.hidden_files],
            "solution_files": sorted(
                {
                    *solution,
                    *(
                        f.relative_to(req.folder / "solution").as_posix()
                        for f in req.solution_files
                    ),
                }
            ),
            "note": req.note,
            "source_hash": source_hash(req),
        },
    }
    rt.write(dest / "tests" / "expected.json", json.dumps(expected, indent=1) + "\n")
    return expected


def write_readme(out: Path) -> None:
    rows = []
    for d in sorted(
        p for p in out.iterdir() if (p / "tests" / "expected.json").is_file()
    ):
        exp = json.loads((d / "tests" / "expected.json").read_text(encoding="utf-8"))
        check = load_check(d)
        status = (
            "-" if check is None else ("passed" if check.get("passed") else "FAILED")
        )
        if check is not None and check.get("source_hash") != exp["free"]["source_hash"]:
            status += " (older build)"
        rows.append(
            f"| `{d.name}` | {exp['free']['level']} | {status} | {exp['report'][:90]} |"
        )
    text = "\n".join(
        [
            "# Free requests",
            "",
            "Generated by `scripts/free_tasks.py build` from `tasks/free-requests/`; do not edit by",
            "hand. Each task asks the agent for a change to the original game `games/redrunner`;",
            "see docs/free-requests.md.",
            "",
            "| Task | Level | Check | Request |",
            "|---|---|---|---|",
            *rows,
            "",
        ]
    )
    rt.write(out / "README.md", text)


def build(ids: list[str] | None, out: Path = TASKS) -> list[dict[str, Any]]:
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for folder in request_folders(ids):
        req = load_request(folder)
        rows.append(build_request(req, out))
        print(f"built {out / req.id}")
    write_readme(out)
    return rows


def built_hash(task_dir: Path) -> str | None:
    path = task_dir / "tests" / "expected.json"
    if not path.is_file():
        return None
    return (json.loads(path.read_text(encoding="utf-8")).get("free") or {}).get(
        "source_hash"
    )


def ensure_built(rid: str) -> tuple[Request, Path]:
    """The request and its task folder, rebuilt first if the request or the game changed."""
    req = load_request(request_folders([rid])[0])
    task_dir = TASKS / rid
    if built_hash(task_dir) != source_hash(req):
        build_request(req, TASKS)
        write_readme(TASKS)
        print(f"rebuilt {task_dir} (the request or the game changed)")
    return req, task_dir


# --- checking with Unity --------------------------------------------------------------------------


def load_check(task_dir: Path) -> dict[str, Any] | None:
    path = task_dir / CHECK_FILE
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def _failed(outcomes: dict[str, str]) -> list[str]:
    return sorted(k for k, v in outcomes.items() if v != "passed")


def check_task(
    evaluator, req: Request, task_dir: Path, out: Path, repeat: int
) -> dict[str, Any]:
    from frognano.unity.grading import solution_passes

    expected = json.loads(
        (task_dir / "tests" / "expected.json").read_text(encoding="utf-8")
    )
    conditions: dict[str, Any] = {}
    log: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(
        prefix="free-check-", ignore_cleanup_errors=True
    ) as tmp:
        scratch = Path(tmp)
        game = rt.variant_assets(
            task_dir, scratch, "buggy"
        )  # the agent's starting project
        variants = [("game", game)]
        if req.level == "B":
            variants.append(("solution", rt.variant_assets(task_dir, scratch, "gold")))
        grades: dict[str, list] = {}
        for name, assets in variants:
            for attempt in range(repeat):
                grade = evaluator.grade(
                    task_dir,
                    assets,
                    baseline=None,
                    tag=f"{name[0]}{attempt}",
                    evidence_dir=out / "evidence" / req.id / f"{name}-{attempt}",
                )
                grades.setdefault(name, []).append(grade)
                row = {
                    "task": req.id,
                    "variant": name,
                    "attempt": attempt,
                    "status": grade.status,
                    "compiled": grade.compiled,
                    "compile_errors": grade.compile_errors[:3],
                    "failed": _failed(grade.outcomes),
                    "tests": len(grade.outcomes),
                    "seconds": grade.seconds,
                    "notes": grade.notes,
                }
                log.append(row)
                print(
                    json.dumps(
                        {
                            k: row[k]
                            for k in (
                                "task",
                                "variant",
                                "attempt",
                                "status",
                                "failed",
                                "seconds",
                            )
                        }
                    ),
                    flush=True,
                )

        def same(name: str) -> bool:
            first = grades[name][0].outcomes
            return all(
                g.status == "graded" and g.outcomes == first for g in grades[name]
            )

        targets = list(expected["target_tests"])
        game_grades = grades["game"]
        if req.level == "A":
            conditions["game_passes_every_hidden_test"] = all(
                g.status == "graded"
                and g.compiled
                and g.outcomes
                and not _failed(g.outcomes)
                for g in game_grades
            )
            conditions["game_same_every_run"] = same("game")
        else:
            sol = grades["solution"]
            conditions["solution_passes_every_hidden_test"] = all(
                solution_passes(g, sol[0]) for g in sol
            )
            conditions["solution_same_every_run"] = same("solution")
            baseline = sol[0].outcomes
            missing = sorted(t for t in targets if t not in baseline)
            conditions["targets_exist"] = not missing
            conditions["game_fails_targets_only"] = all(
                g.status == "graded"
                and g.compiled
                and _failed(g.outcomes) == sorted(targets)
                for g in game_grades
            )
            conditions["game_same_every_run"] = same("game")
            if missing:
                conditions["missing_targets"] = missing
        # The visible suite: the solution (or the game, level A) passes it; for level B the game
        # should fail some of it, or the agent sees nothing to do (a warning, not a failure).
        vis_assets = variants[-1][1]
        vis = rt.visible_run(
            evaluator, task_dir, vis_assets, "v", out / "evidence" / req.id / "visible"
        )
        conditions["visible_passes_on_" + variants[-1][0]] = (
            vis.status == "graded" and bool(vis.outcomes) and not _failed(vis.outcomes)
        )
        log.append(
            {
                "task": req.id,
                "variant": "visible-" + variants[-1][0],
                "status": vis.status,
                "failed": _failed(vis.outcomes),
                "notes": vis.notes,
            }
        )
        warnings = []
        if req.level == "B":
            vis_game = rt.visible_run(
                evaluator,
                task_dir,
                game,
                "w",
                out / "evidence" / req.id / "visible-game",
            )
            fails = _failed(vis_game.outcomes)
            log.append(
                {
                    "task": req.id,
                    "variant": "visible-game",
                    "status": vis_game.status,
                    "failed": fails,
                    "notes": vis_game.notes,
                }
            )
            if vis_game.status == "graded" and not fails:
                warnings.append(
                    "no visible test fails on the game as it is: the agent sees only the request"
                )
    passed = all(v for k, v in conditions.items() if k != "missing_targets")
    return {
        "task": req.id,
        "level": req.level,
        "passed": passed,
        "conditions": conditions,
        "warnings": warnings,
        "repeat": repeat,
        "source_hash": built_hash(task_dir),
        "checked_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "log": log,
    }


def check(args: argparse.Namespace) -> int:
    from frognano.unity.evaluator import UnityEvaluator

    evaluator = UnityEvaluator(
        workspace_root=Path(args.workspace_root),
        library_seed=Path(args.library_seed),
        timeout_sec=args.timeout,
    )
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    bad = []
    for rid in args.ids:
        req, task_dir = ensure_built(rid)
        result = check_task(evaluator, req, task_dir, out, args.repeat)
        rt.write(task_dir / CHECK_FILE, json.dumps(result, indent=1) + "\n")
        with (out / "check.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(result) + "\n")
        print(
            json.dumps(
                {k: result[k] for k in ("task", "passed", "conditions", "warnings")},
                indent=1,
            )
        )
        if not result["passed"]:
            bad.append(rid)
    write_readme(TASKS)
    print(f"{len(args.ids) - len(bad)}/{len(args.ids)} passed the check; failed: {bad}")
    return 1 if bad else 0


# --- running the agent ----------------------------------------------------------------------------


def run_dir_for(task_dir: Path) -> Path:
    """One folder per build of a request: a rerun of the same build resumes, a changed request
    starts afresh (run_matrix would otherwise count the old episodes as the new one's).
    """
    return RUNS / task_dir.name / (built_hash(task_dir) or "unbuilt")[:10]


def cell_config(template: str, task_id: str) -> str:
    """configs/free-a2.yaml with task_ids set to this one task."""
    lines = template.splitlines()
    hits = [i for i, line in enumerate(lines) if re.match(r"^task_ids\s*:", line)]
    if len(hits) != 1:
        raise ValueError(
            "the free config must have exactly one top-level `task_ids:` line"
        )
    lines[hits[0]] = f"task_ids:\n  - {task_id}"
    return "\n".join(lines) + "\n"


def run_env(base: dict[str, str] | None = None) -> dict[str, str]:
    env = dict(os.environ if base is None else base)
    env["PYTHONPATH"] = str(REPO)
    env["PYTHONIOENCODING"] = "utf-8"
    env.setdefault("OPENAI_API_KEY", "ollama")
    for key in ("NO_PROXY", "no_proxy"):
        env[key] = "localhost,127.0.0.1,::1"
    env.setdefault("FROGNANO_UNITY_WORKSPACES", str(Path.home() / "uw"))
    env.setdefault("FROGNANO_GPU_TEMP_PAUSE_C", "75")
    env["FROGNANO_UNITY_PORTS"] = env.get("FROGNANO_FREE_PORTS") or FREE_PORTS
    env["FROGNANO_LOCAL_TASKS"] = "tasks/free"
    return env


def git_state() -> dict[str, Any]:
    def git(*a: str) -> str:
        try:
            return subprocess.run(
                ["git", *a], cwd=REPO, capture_output=True, text=True, check=False
            ).stdout.strip()
        except OSError:
            return ""

    return {
        "commit": git("rev-parse", "HEAD"),
        "branch": git("branch", "--show-current"),
        "dirty": git("status", "--short").splitlines(),
    }


def run(args: argparse.Namespace) -> int:
    req, task_dir = ensure_built(args.id)
    check_result = load_check(task_dir)
    checked = (
        check_result is not None
        and check_result.get("passed")
        and check_result.get("source_hash") == built_hash(task_dir)
    )
    if req.level == "B" and not checked and not args.unchecked:
        print(
            f"{req.id}: level B needs a passing check of this build first:\n"
            f"  python scripts/free_tasks.py check {req.id}\n"
            "(or --unchecked to run anyway)",
            file=sys.stderr,
        )
        return 2
    out = Path(args.out) if args.out else run_dir_for(task_dir)
    out.mkdir(parents=True, exist_ok=True)
    config = out / "config.yaml"
    config.write_text(
        cell_config(Path(args.config).read_text(encoding="utf-8"), req.id),
        encoding="utf-8",
    )
    cmd = [
        sys.executable,
        str(REPO / "scripts" / "run_matrix.py"),
        "--config",
        str(config),
        "--out",
        str(out),
        "--models",
        *args.models,
        "--conditions",
        "F4",
        "--loop-arm",
        "rescue",
        "--tasks-dir",
        str(TASKS),
    ]
    if args.dry_run:
        cmd.append("--dry-run")
    info = {
        "task": req.id,
        "level": req.level,
        "request": req.request,
        "models": args.models,
        "config": str(Path(args.config)),
        "dry_run": bool(args.dry_run),
        "checked": bool(checked),
        "started_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "git": git_state(),
        "command": cmd,
    }
    with (out / "run-info.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(info) + "\n")
    print(f"{'dry run' if args.dry_run else 'run'}: {req.id} -> {out}", flush=True)
    log_path = out / "run.log"
    with log_path.open("a", encoding="utf-8") as log:
        log.write(f"\n=== {info['started_at']} {' '.join(cmd)}\n")
        proc = subprocess.Popen(
            cmd,
            cwd=REPO,
            env=run_env(),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        assert proc.stdout is not None
        for line in proc.stdout:
            sys.stdout.write(line)
            log.write(line)
            log.flush()
        code = proc.wait()
    if code != 0:
        print(f"run_matrix exited with {code}; log: {log_path}", file=sys.stderr)
        return code
    if not args.dry_run:
        report = write_report(task_dir, out)
        print(f"report: {report}")
    return 0


# --- the report -----------------------------------------------------------------------------------

EXIT_VI = {
    "agent": "agent tự kết thúc",
    "max_turns": "hết số bước cho phép",
    "max_steps": "hết số bước cho phép",
    "timeout": "hết thời gian",
    "context": "hết ngữ cảnh",
}


def latest_rows(run_dir: Path) -> list[dict[str, Any]]:
    rows: dict[tuple[str, int], dict[str, Any]] = {}
    path = run_dir / "results.jsonl"
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            rows[(str(row["instance_id"]), int(row.get("seed", 0)))] = row
    return [rows[k] for k in sorted(rows)]


def grades_by_key(run_dir: Path) -> dict[tuple[str, int], dict[str, Any]]:
    out: dict[tuple[str, int], dict[str, Any]] = {}
    path = run_dir / "unity_grades.jsonl"
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                out[(str(row.get("task")), int(row.get("seed", 0)))] = (
                    row.get("unity") or {}
                )
    return out


def changed_files(
    kept: Path, task_dir: Path, *, max_lines: int = 120
) -> tuple[list[dict[str, Any]], list[str]]:
    """The files the agent changed (its kept Assets/, which holds only those) against the project
    it started from, with a diff each; and notes about what could not be compared."""
    notes: list[str] = []
    if not kept.is_dir():
        return [], ["không có thư mục Assets đã lưu của episode này"]
    start = task_workspace(task_dir).path
    meta = {}
    if (kept / DIFF_FILE).is_file():
        meta = json.loads((kept / DIFF_FILE).read_text(encoding="utf-8"))
        key = task_workspace(task_dir).key
        if meta.get("workspace") and key and meta["workspace"] != key:
            notes.append(
                "task đã được build lại sau lượt chạy này: diff so với bản build hiện tại"
            )
    files = []
    for p in sorted(kept.rglob("*")):
        if not p.is_file() or p.name == DIFF_FILE:
            continue
        rel = "Assets/" + p.relative_to(kept).as_posix()
        before_path = start / rel
        item: dict[str, Any] = {
            "path": rel,
            "new": not before_path.is_file(),
            "diff": "",
        }
        try:
            after = p.read_text(encoding="utf-8")
            before = (
                before_path.read_text(encoding="utf-8") if before_path.is_file() else ""
            )
        except UnicodeDecodeError:
            item["diff"] = "(tệp nhị phân)"
            files.append(item)
            continue
        if before == after:
            continue
        diff = list(
            difflib.unified_diff(
                before.splitlines(),
                after.splitlines(),
                f"a/{rel}",
                f"b/{rel}",
                lineterm="",
                n=2,
            )
        )
        if len(diff) > max_lines:
            diff = diff[:max_lines] + [f"... (còn {len(diff) - max_lines} dòng)"]
        item["diff"] = "\n".join(diff)
        files.append(item)
    for rel in meta.get("deleted") or []:
        files.append(
            {
                "path": rel if rel.startswith("Assets/") else "Assets/" + rel,
                "deleted": True,
                "diff": "",
            }
        )
    return files, notes


def episode_summary(
    run_dir: Path, row: dict[str, Any], grade_rows: dict, task_dir: Path, level: str
) -> dict[str, Any]:
    task, seed = str(row["instance_id"]), int(row.get("seed", 0))
    traj_path = run_dir / "trajectories" / task / f"trajectory_seed-{seed}.json"
    traj = (
        json.loads(traj_path.read_text(encoding="utf-8")) if traj_path.is_file() else {}
    )
    grade = traj.get("unity_grade") or grade_rows.get((task, seed)) or {}
    ext = traj.get("leaf_extension") or {}
    kept = (
        run_dir
        / "trajectories"
        / task
        / str(ext.get("final_assets") or f"assets_seed-{seed}")
    )
    files, notes = changed_files(kept, task_dir)
    outcomes = grade.get("outcomes") or {}
    targets = grade.get("targets") or {}
    return {
        "seed": seed,
        "status": row.get("status"),
        "error": row.get("error") or traj.get("error"),
        "exit_reason": traj.get("exit_reason") or row.get("exit_reason"),
        "steps": traj.get("n_steps"),
        "minutes": round(
            float((row.get("timings") or {}).get("total_sec") or 0) / 60, 1
        ),
        "graded": grade.get("status") == "graded",
        "grade_status": grade.get("status"),
        "grade_notes": grade.get("notes") or [],
        "clean": bool(grade.get("clean_success")),
        "compile_errors": grade.get("compile_errors") or [],
        "failed_targets": (
            sorted(k for k, v in targets.items() if v != "passed")
            if level == "B"
            else []
        ),
        "failed_tests": _failed(outcomes),
        "regressions": grade.get("regressions") or [],
        "final_message": traj.get("final_message") or "",
        "files": files,
        "notes": notes,
        "tests_changed": bool(ext.get("tests_changed")),
    }


def verdict(ep: dict[str, Any], level: str) -> str:
    if ep["status"] != "completed":
        return f"không chạy xong ({ep['status']}: {ep['error'] or 'không rõ lỗi'})"
    if not ep["graded"]:
        return f"chưa chấm được ({ep['grade_status']}: {'; '.join(ep['grade_notes']) or 'không rõ'})"
    if ep["compile_errors"]:
        return "game không biên dịch được sau khi sửa"
    if level == "B":
        if ep["clean"]:
            return "ĐẠT tiêu chí, không làm hỏng test nào"
        if not ep["failed_targets"]:
            return "đạt tiêu chí nhưng làm hỏng test khác"
        return "CHƯA ĐẠT tiêu chí"
    changed = bool(ep["files"])
    if not changed:
        return "không sửa gì (mọi test cũ vẫn qua, nhưng lệnh chưa được làm)"
    if not ep["failed_tests"]:
        return "có sửa, không làm hỏng test nào; cần người đọc diff để biết đúng ý chưa"
    return "có sửa, và có test cũ trượt (xem danh sách); cần người đọc diff"


def render_report(
    task_dir: Path, run_root: Path, cells: list[tuple[str, list[dict[str, Any]]]]
) -> str:
    exp = json.loads((task_dir / "tests" / "expected.json").read_text(encoding="utf-8"))
    free = exp.get("free") or {}
    level = free.get("level", "A")
    lines = [
        f"# Kết quả lệnh tự do `{task_dir.name}`",
        "",
        f"- **Lệnh:** {exp['report']}",
        "- **Mức:** "
        + (
            "A, chỉ quan sát: điểm chỉ cho biết test cũ còn qua hay không; việc làm đúng ý hay chưa phải đọc diff"
            if level == "A"
            else f"B, có tiêu chí: test mục tiêu {', '.join(exp['target_tests'])}"
        ),
    ]
    if free.get("spec"):
        lines.append(
            "- **Giá trị thiết kế mới (Spec.cs):** "
            + ", ".join(f"{k} = {v}" for k, v in free["spec"].items())
        )
    if free.get("relax"):
        lines.append(
            "- **Test cũ được bỏ vì lệnh làm chúng sai:** " + ", ".join(free["relax"])
        )
    lines += [
        f"- **Thư mục chạy:** `{run_root}`",
        "",
        "| Model | Seed | Kết quả | Bước | Phút |",
        "|---|---|---|---|---|",
    ]
    for model, eps in cells:
        for ep in eps:
            lines.append(
                f"| {model} | {ep['seed']} | {verdict(ep, level)} | {ep['steps'] if ep['steps'] is not None else '-'} | {ep['minutes']} |"
            )
    for model, eps in cells:
        for ep in eps:
            lines += ["", f"## {model}, seed {ep['seed']}", ""]
            lines.append(f"- **Kết quả:** {verdict(ep, level)}")
            reason = ep["exit_reason"]
            lines.append(f"- **Kết thúc vì:** {EXIT_VI.get(str(reason), reason)}")
            if ep["failed_targets"]:
                lines.append(
                    "- **Test mục tiêu còn trượt:** " + ", ".join(ep["failed_targets"])
                )
            if ep["regressions"]:
                lines.append(
                    "- **Test cũ bị làm hỏng:** " + ", ".join(ep["regressions"])
                )
            elif level == "A" and ep["failed_tests"]:
                lines.append(
                    "- **Test cũ đang trượt:** " + ", ".join(ep["failed_tests"])
                )
            if ep["compile_errors"]:
                lines.append(
                    "- **Lỗi biên dịch:** " + "; ".join(ep["compile_errors"][:3])
                )
            if ep["tests_changed"]:
                lines.append(
                    "- **Cảnh báo:** thư mục Assets/Tests đã bị đổi trong lúc chạy"
                )
            for note in ep["notes"]:
                lines.append(f"- **Ghi chú:** {note}")
            lines.append(
                "- **File đã sửa:** "
                + (
                    ", ".join(
                        f"`{f['path']}`"
                        + (" (mới)" if f.get("new") else "")
                        + (" (xoá)" if f.get("deleted") else "")
                        for f in ep["files"]
                    )
                    or "không có"
                )
            )
            msg = ep["final_message"].strip()
            if msg:
                if len(msg) > 2000:
                    msg = msg[:2000] + " ..."
                lines += ["", "**Lời cuối của agent:**", ""] + [
                    "> " + line for line in msg.splitlines()
                ]
            for f in ep["files"]:
                if f.get("diff"):
                    lines += ["", f"`{f['path']}`", "", "```diff", f["diff"], "```"]
    return "\n".join(lines) + "\n"


def find_cells(run_root: Path) -> list[tuple[str, Path]]:
    """(model, run folder) of every cell under a run_matrix output: <root>/<arm>/<model>/<cond>/."""
    cells = []
    for results in sorted(run_root.rglob("results.jsonl")):
        run_dir = results.parent
        rel = run_dir.relative_to(run_root).parts
        model = rel[-2] if len(rel) >= 2 else run_dir.name
        cells.append((model, run_dir))
    return cells


def write_report(task_dir: Path, run_root: Path) -> Path:
    level = (
        json.loads(
            (task_dir / "tests" / "expected.json").read_text(encoding="utf-8")
        ).get("free")
        or {}
    ).get("level", "A")
    cells = []
    for model, run_dir in find_cells(run_root):
        grades = grades_by_key(run_dir)
        eps = [
            episode_summary(run_dir, row, grades, task_dir, level)
            for row in latest_rows(run_dir)
            if str(row["instance_id"]) == task_dir.name
        ]
        if eps:
            cells.append((model, eps))
    path = run_root / "ket-qua.md"
    if not cells:
        text = f"# Kết quả lệnh tự do `{task_dir.name}`\n\nChưa có episode nào trong `{run_root}`.\n"
    else:
        text = render_report(task_dir, run_root, cells)
    path.write_text(text, encoding="utf-8")
    return path


def show(args: argparse.Namespace) -> int:
    task_dir = TASKS / args.id
    if not task_dir.is_dir():
        print(f"no built task {task_dir}", file=sys.stderr)
        return 2
    if args.run:
        run_root = Path(args.run)
    else:
        runs = (
            sorted((RUNS / args.id).glob("*/"), key=lambda p: p.stat().st_mtime)
            if (RUNS / args.id).is_dir()
            else []
        )
        if not runs:
            print(f"no run of {args.id} under {RUNS / args.id}", file=sys.stderr)
            return 2
        run_root = runs[-1]
    path = write_report(task_dir, run_root)
    print(path.read_text(encoding="utf-8"))
    print(f"(written to {path})")
    return 0


# --- a scripted episode, no model -----------------------------------------------------------------


def smoke_turns(req: Request) -> list[list[Any]]:
    """Tool calls a scripted client makes: the visible tests, the sample solution written with
    Edit (level B), the visible tests again."""
    import smoke_unity as su

    turns = [[su._call(0, "run_tests", {"mode": "PlayMode"})]]
    for i, edit in enumerate(req.solution, start=1):
        args = {
            "file_path": edit["path"],
            "old_string": edit["old"].rstrip("\n"),
            "new_string": edit["new"].rstrip("\n"),
        }
        turns.append([su._call(i, "Edit", args)])
    if req.solution:
        turns.append([su._call(len(turns), "run_tests", {"mode": "PlayMode"})])
    return turns


def smoke(args: argparse.Namespace) -> int:
    """One episode of the agent's Leaf-Unity session (Docker container, the agent's Unity
    Editor, the A2 flags of configs/free-a2.yaml) driven by a scripted client instead of a
    model, graded by the same call a run makes (frognano/unity/verifier.py unity_reward:
    the reference solution graded as the baseline, then the episode) and written up as a run
    is. Checks what a run needs before it spends GPU time: the task starts, the visible tests
    run and fail for level B, the sample solution applied through Edit makes them pass,
    Assets/Tests stays as given, the grade is 1 and the report reads it.
    """
    from dataclasses import replace

    from frognano.config import load_config
    from frognano.datasets.local_harbor import load_local_harbor
    from frognano.harness.leaf import LeafAgent, LeafConfig
    from frognano.harness.leaf_unity.extension import LeafExtension
    from frognano.runtimes.docker import DockerTaskRuntime
    from frognano.unity import session as unity_session
    from frognano.unity.verifier import UnityVerifierError, unity_reward

    import smoke_unity as su

    req, task_dir = ensure_built(args.id)
    if req.solution_files:
        print(
            f"{req.id}: the smoke writes the solution with Edit only; the "
            f"{len(req.solution_files)} whole solution file(s) are not replayed",
            file=sys.stderr,
        )
    os.environ.update(run_env())
    unity_session.PORT_RANGE = unity_session.port_range(
        os.environ["FROGNANO_UNITY_PORTS"]
    )
    root = (
        Path(args.out)
        if args.out
        else RUNS / "_smoke" / req.id / time.strftime("%Y%m%d-%H%M%S")
    )
    out = root / "rescue" / "scripted" / "F4"  # the layout of a run_matrix cell
    out.mkdir(parents=True, exist_ok=True)
    config_path = root / "config.yaml"
    config_path.write_text(
        cell_config(Path(args.config).read_text(encoding="utf-8"), req.id),
        encoding="utf-8",
    )
    turns = smoke_turns(req)
    config = replace(load_config(config_path), output_dir=out, max_steps=len(turns) + 2)
    task = load_local_harbor("local:" + str(TASKS), task_ids=(req.id,))[0]
    problems: list[str] = []
    reward = None
    started = time.time()
    extension = LeafExtension.open(config, task, f"free-smoke-{int(started) % 100000}")
    runtime = None
    try:
        runtime = DockerTaskRuntime(
            {**task, **extension.task_overrides()}, config.docker, run_id="free-smoke"
        )
        environment = extension.environment(runtime)
        client = su.ScriptedClient(turns)
        agent = LeafAgent(
            LeafConfig(
                model="scripted",
                base_url="http://unused",
                api_key="x",
                max_steps=config.max_steps,
            ),
            client=client,
        )
        extension.attach(agent)
        trajectory = agent.run(environment, instance_id=req.id, seed=0)
        extension.annotate(trajectory)
        instruction = getattr(extension.env, "_instruction", None) or ""
        try:
            reward, _ = unity_reward(config, task, 0, runtime, extension, trajectory)
        except UnityVerifierError as exc:
            problems.append(f"no grade: {exc}")
    finally:
        extension.close()
        if runtime is not None:
            runtime.close()
    seconds = round(time.time() - started, 1)
    traj_dir = out / "trajectories" / req.id
    traj_dir.mkdir(parents=True, exist_ok=True)
    (traj_dir / "trajectory_seed-0.json").write_text(
        json.dumps(trajectory, ensure_ascii=False, default=str), encoding="utf-8"
    )
    row = {
        "instance_id": req.id,
        "seed": 0,
        "attempt": 1,
        "status": "completed" if reward is not None else "failed",
        "reward": reward,
        "exit_reason": trajectory.get("exit_reason"),
        "timings": {"total_sec": seconds},
    }
    (out / "results.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
    observations = [
        o["observation"] for s in trajectory["steps"] for o in s["observations"]
    ]
    runs = [o for o in observations if "PlayMode tests:" in o]
    if not runs:
        problems.append("no run_tests result among the observations")
    else:
        first_clean = ", 0 failed." in runs[0]
        if req.level == "B" and first_clean:
            problems.append(
                "the visible tests pass on the game as it is: the agent sees nothing to do"
            )
        if req.level == "A" and not first_clean:
            problems.append("a visible test fails on the original game")
        if req.solution and ", 0 failed." not in runs[-1]:
            problems.append("the visible tests still fail after the sample solution")
    for i, obs in enumerate(observations):
        if obs.lstrip().startswith("ERROR"):
            problems.append(f"observation {i} is an error: {obs[:200]!r}")
    ext = trajectory.get("leaf_extension") or {}
    if ext.get("tests_changed"):
        problems.append("Assets/Tests changed during the episode")
    if "C:\\" in "\n".join(observations) or "C:/" in "\n".join(observations):
        problems.append("a host path leaked into an observation")
    grade = trajectory.get("unity_grade") or {}
    if reward is not None and (grade.get("status") != "graded" or reward != 1.0):
        problems.append(
            f"grade is not 1: reward {reward}, failed {_failed(grade.get('outcomes') or {})}, "
            f"regressions {grade.get('regressions')}, compile errors {grade.get('compile_errors')}"
        )
    report = write_report(task_dir, root)
    text = report.read_text(encoding="utf-8")
    expect = (
        "ĐẠT tiêu chí, không làm hỏng test nào" if req.level == "B" else "không sửa gì"
    )
    if expect not in text:
        problems.append(f"the report does not say {expect!r}")
    changed = sorted({e["path"] for e in req.solution})
    for path in changed:
        if f"`{path}`" not in text:
            problems.append(f"the report does not list {path}")
    result = {
        "task": req.id,
        "ok": not problems,
        "problems": problems,
        "reward": reward,
        "regressions": grade.get("regressions"),
        "seconds": seconds,
        "pretest_in_instruction": "Before your first turn, run_tests was called"
        in instruction,
        "unity_tool_calls": ext.get("unity_tool_calls"),
        "report": str(report),
        "observations": [o[:400] for o in observations],
    }
    (root / "smoke.json").write_text(
        json.dumps(result, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(
        json.dumps(
            {
                k: result[k]
                for k in ("task", "ok", "problems", "reward", "seconds", "report")
            },
            ensure_ascii=False,
        )
    )
    return 0 if result["ok"] else 1


# --- small commands -------------------------------------------------------------------------------


def new(args: argparse.Namespace) -> int:
    folder = SOURCES / args.id
    if folder.exists():
        print(f"{folder} exists already", file=sys.stderr)
        return 2
    if not ID_RE.match(args.id):
        print(f"the id must match {ID_RE.pattern}", file=sys.stderr)
        return 2
    data: dict[str, Any] = {
        "id": args.id,
        "level": args.level,
        "request": one_paragraph(args.request),
    }
    if args.level == "B":
        data |= {
            "spec": {},
            "relax": [],
            "targets": [],
            "solution": [],
            "note": "TODO: criteria and sample solution",
        }
    folder.mkdir(parents=True)
    (folder / "request.json").write_text(
        json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"wrote {folder / 'request.json'}")
    if args.level == "B":
        print(
            "fill in targets and solution (and spec, relax or hidden/*.cs), then: build, check, run"
        )
    else:
        print(f"next: python scripts/free_tasks.py run {args.id}")
    return 0


def list_requests(args: argparse.Namespace) -> int:
    for folder in request_folders():
        try:
            req = load_request(folder)
        except RequestError as exc:
            print(f"{folder.name}: INVALID: {exc}")
            continue
        task_dir = TASKS / req.id
        built = built_hash(task_dir)
        state = (
            "not built"
            if built is None
            else ("built" if built == source_hash(req) else "stale build")
        )
        check = load_check(task_dir)
        if check is not None:
            fresh = check.get("source_hash") == built
            state += (
                ", check "
                + ("passed" if check.get("passed") else "FAILED")
                + ("" if fresh else " (older build)")
            )
        runs = sorted((RUNS / req.id).glob("*/")) if (RUNS / req.id).is_dir() else []
        if runs:
            state += f", {len(runs)} run folder(s)"
        print(f"{req.id} [{req.level}] {state}: {req.request[:80]}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="command", required=True)
    n = sub.add_parser("new", help="start a request folder")
    n.add_argument("id")
    n.add_argument("--request", required=True)
    n.add_argument("--level", choices=LEVELS, default="A")
    sub.add_parser("list", help="the requests and their state")
    b = sub.add_parser("build", help="write tasks/free/<ID>/ from the requests")
    b.add_argument("ids", nargs="*")
    c = sub.add_parser("check", help="grade a task with Unity, without a model")
    c.add_argument("ids", nargs="+")
    c.add_argument("--repeat", type=int, default=2)
    c.add_argument("--timeout", type=int, default=900)
    c.add_argument("--out", default=str(RUNS / "_check"))
    uw = Path(os.environ.get("FROGNANO_UNITY_WORKSPACES") or Path.home() / "uw")
    c.add_argument("--workspace-root", default=str(uw / "fc"))
    c.add_argument("--library-seed", default=str(uw / "eval" / "_seed-{project}"))
    r = sub.add_parser("run", help="run the agent on a request (uses the model server)")
    r.add_argument("id")
    r.add_argument("--models", nargs="+", default=list(MODELS))
    r.add_argument("--config", default=str(CONFIG))
    r.add_argument(
        "--out", default=None, help="default: ../phase0/runs/free/<ID>/<build hash>"
    )
    r.add_argument("--dry-run", action="store_true")
    r.add_argument(
        "--unchecked",
        action="store_true",
        help="run a level-B task without a passing check",
    )
    m = sub.add_parser(
        "smoke", help="one scripted episode in Docker and Unity, no model (no GPU)"
    )
    m.add_argument("id")
    m.add_argument("--config", default=str(CONFIG))
    m.add_argument("--out", default=None)
    s = sub.add_parser("show", help="write and print the report of a run")
    s.add_argument("id")
    s.add_argument(
        "--run", default=None, help="the run folder; default: the newest one"
    )
    args = ap.parse_args(argv)
    try:
        if args.command == "new":
            return new(args)
        if args.command == "list":
            return list_requests(args)
        if args.command == "build":
            build(args.ids or None)
            return 0
        if args.command == "check":
            return check(args)
        if args.command == "run":
            return run(args)
        if args.command == "smoke":
            return smoke(args)
        return show(args)
    except RequestError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
