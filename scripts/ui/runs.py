"""Find the saved harness runs and turn each log into the JSON that ui/src/types.ts names.

Layout of a log: <runs root>/<batch>/<game>/trajectories/<task>/trajectory_seed-<n>.json
(or trajectory_seed-<n>.partial.json while a run is still going or when it stopped early).
Nothing here writes a file or starts a model.
"""

from __future__ import annotations

import difflib
import functools
import glob
import json
import os
import re
import threading
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = REPO / "configs" / "v8-multi-place.yaml"
TASK_SETS = ("multi-place-dev", "multi-fault-independent")
NOTE_KINDS = (
    "read_annotations",
    "saved_values",
    "edit_reindent",
    "compile_check",
    "ledger",
    "background",
    "state_block",
)
# a partial log that was not touched for this long is a run that stopped
RUNNING_SEC = 15 * 60
# text that the model was writing longer ago than this belongs to a turn that is over
LIVE_SEC = 60
TOOL_CAP = 4000
THINK_CAP = 20000

_RUN_FILE = re.compile(r"^trajectory_seed-(\d+)(\.partial)?\.json$")
_RESULT = re.compile(r"(\d+)/(\d+) passed, (\d+) failed")
_FAILED = re.compile(r"^- (\w+(?:, \w+)*):[ \t]*$", re.M)
_LOGGED = re.compile(r"^Logged when (\w+) failed:", re.M)
_TEST_NAME = re.compile(r"public (?:IEnumerator|void) (\w+)\(")
_NOTE_LINE = re.compile(r"^\[harness\]", re.M)
_COMPILE = re.compile(r"(?:^|\n)Compile errors \(tests not run\)")
_ERROR_OUT = re.compile(r"^(ERROR\b|\w*(Error|Exception):)")
_ENV = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-(.*?))?\}")
_BACKGROUND = "[harness] Test run after your last edit"
_SAVED = "[harness] Values saved for the fields"
_REINDENT = "only with different indentation"
_REPORT = re.compile(r"^(?:PlayMode|EditMode) tests: \d+/\d+ passed", re.M)
# how the harness versions so far head their account of the earlier rounds
_RECORD = re.compile(
    r"^(?:\[harness\] Previous attempt|Changes tested earlier|Changes in the files)",
    re.M,
)
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_PEERS = "Measured in the project:"

Json = dict[str, Any]


def cap(text: str, limit: int = TOOL_CAP) -> str:
    if len(text) <= limit:
        return text
    return f"{text[:limit]}\n… còn {len(text) - limit} ký tự"


def parse_tests(text: str) -> Json | None:
    """{"p", "t", "f"} from a test report, or None when the text has no result line."""
    found = _RESULT.search(text)
    if not found:
        return None
    rest = text[found.end() :]
    names = [n for line in _FAILED.findall(rest) for n in line.split(", ")]
    # the report describes the first kinds of failure only ("... 2 more kinds of
    # failure"); the lines about the logged state name the other tests
    names += _LOGGED.findall(rest)
    return {"p": int(found[1]), "t": int(found[2]), "f": list(dict.fromkeys(names))}


# --- finding the logs ---------------------------------------------------------------


@dataclass(frozen=True)
class Found:
    key: str
    batch: str
    game: str
    task: str
    path: Path
    partial: bool
    mtime_ns: int
    size: int


def key_parts(key: str) -> tuple[str, str, str, str] | None:
    """(batch, game, task, seed) of a key from the page; None when it is not one."""
    parts = key.split("/")
    bad = any(p in ("", ".", "..") or re.search(r"[\\\x00:]", p) for p in parts)
    if len(parts) != 4 or bad or not parts[3].isdigit():
        return None
    return parts[0], parts[1], parts[2], parts[3]


def scan(roots: list[Path], key: str = "") -> dict[str, list[Found]]:
    """Every log under the roots, by key; with `key` only its own folder is read. Each list
    is best first: a full log beats a partial one for the same seed, and the newer file
    beats the older one."""
    pattern = "*/*/trajectories/*/trajectory_seed-*.json"
    if key:
        parts = key_parts(key)
        if parts is None:
            return {}
        batch, game, task, seed = (glob.escape(p) for p in parts)
        pattern = f"{batch}/{game}/trajectories/{task}/trajectory_seed-{seed}.*json"
    by_key: dict[str, list[Found]] = {}
    for root in roots:
        for path in sorted(root.glob(pattern)):
            name = _RUN_FILE.match(path.name)
            if name is None:
                continue
            try:
                stat = path.stat()
            except OSError:
                continue
            batch, game, _, task, _ = path.relative_to(root).parts
            own = f"{batch}/{game}/{task}/{int(name[1])}"
            found = Found(
                own,
                batch,
                game,
                task,
                path,
                bool(name[2]),
                stat.st_mtime_ns,
                stat.st_size,
            )
            by_key.setdefault(own, []).append(found)
    for found_list in by_key.values():
        found_list.sort(key=lambda f: (not f.partial, f.mtime_ns), reverse=True)
    return by_key


def default_roots(repo: Path = REPO) -> list[Path]:
    return sorted(repo.glob("docs/reports/*/runs"))


def machine_roots() -> list[Path]:
    """The folder where the harness writes its runs on this machine: ~/uw/runs of the
    Windows user, seen from Windows or through WSL."""
    roots = [Path.home() / "uw" / "runs"]
    try:
        roots += sorted(Path("/mnt/c/Users").glob("*/uw/runs"))
    except OSError:
        pass
    return [root for root in roots if root.is_dir()]


@functools.lru_cache(maxsize=256)
def _model_in(path: str, mtime_ns: int) -> str:
    try:
        config = json.loads(Path(path).read_text(encoding="utf-8"))
        return str(config["model"]["name"])
    except (OSError, ValueError, KeyError, TypeError):
        return ""


def model_name(candidates: list[Found]) -> str:
    """The model in the config.json that the harness keeps next to the runs, or ""."""
    for found in candidates:
        config = found.path.parents[2] / "config.json"
        try:
            name = _model_in(str(config), config.stat().st_mtime_ns)
        except OSError:
            continue
        if name:
            return name
    return ""


def report_date(found: Found) -> str:
    """The date in the name of the report folder that keeps this log, or "" for a log that is
    still where the harness wrote it."""
    dated = _DATE.search(found.path.parents[5].name)
    return dated[0] if dated else ""


def run_date(candidates: list[Found]) -> str:
    """YYYY-MM-DD. A git checkout changes the time of a file, so a date in the name of
    the report folder counts more than the time of the file."""
    for found in candidates:
        dated = report_date(found)
        if dated:
            return dated
    newest = max(found.mtime_ns for found in candidates)
    return time.strftime("%Y-%m-%d", time.localtime(newest / 1e9))


# --- one tool result ----------------------------------------------------------------


@dataclass
class Result:
    out: str
    ok: bool
    notes: list[tuple[str, str]]
    test: Json | None  # the test result of a run_tests call
    newest: Json | None  # the newest test result in this message


def read_result(tool: str, text: str) -> Result:
    """Split a tool result into what the tool said and what the harness added to it."""
    notes: list[tuple[str, str]] = []
    whole = text
    if tool != "run_tests":
        # after_edits() appends the compile errors to the tool result; a background
        # note, which may hold the same block, comes after them
        end = text.find(_BACKGROUND)
        end = len(text) if end < 0 else end
        found = _COMPILE.search(text, 0, end)
        if found:
            notes.append(("compile_check", cap(text[found.start() : end].strip("\n"))))
            text = text[: found.start()] + "\n" + text[end:]
    starts = [m.start() for m in _NOTE_LINE.finditer(text)]
    head = text[: starts[0]] if starts else text
    kept: list[str] = []
    ledger: list[str] = []
    background_test = None
    for i, start in enumerate(starts):
        part = text[start : starts[i + 1] if i + 1 < len(starts) else len(text)]
        part = part.rstrip()
        if part.startswith(_BACKGROUND):
            # its report holds [harness] lines of its own: it runs to the end
            part = text[start:].rstrip()
            notes.append(("background", cap(part)))
            background_test = parse_tests(part)
            break
        if part.startswith(_SAVED):
            notes.append(("saved_values", cap(part)))
        elif part.startswith("[harness] Compile:"):
            notes.append(("compile_check", cap(part)))
        elif tool == "run_tests":
            ledger.append(part)
        else:
            kept.append(part)
    if ledger:
        notes.append(("ledger", cap("\n".join(ledger))))
    test = parse_tests(head) if tool == "run_tests" else None
    if tool == "Read":
        marked = [ln.strip() for ln in head.split("\n") if "[harness]" in ln]
        if marked:
            notes.append(("read_annotations", cap("\n".join(marked))))
    ok = not _ERROR_OUT.match(whole.lstrip())
    if tool == "Edit":
        ok = whole.lstrip().startswith("Edited")
        if ok and _REINDENT in head:
            lines = head.split("\n")
            said = [ln for ln in lines if _REINDENT in ln]
            notes.append(("edit_reindent", said[0].strip()))
            head = "\n".join(ln for ln in lines if _REINDENT not in ln)
    elif tool == "run_tests":
        ok = test is not None
    out = "\n".join([head.rstrip(), *kept]) if kept else head.rstrip()
    return Result(cap(out), ok, notes, test, background_test or test)


# --- one log ------------------------------------------------------------------------


@dataclass
class Run:
    partial: bool
    reward: float | None
    exit: str
    summary: Json  # the fields of RunSummary that the log itself gives
    extra: Json  # the fields RunDetail adds
    counts: Counter[str]


def _arguments(call: Json) -> Json:
    raw = (call.get("function") or {}).get("arguments")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return {}
    return raw if isinstance(raw, dict) else {}


def _line_counts(old: str, new: str) -> tuple[int, int]:
    added = removed = 0
    a, b = old.splitlines(), new.splitlines()
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b).get_opcodes():
        if tag != "equal":
            removed += i2 - i1
            added += j2 - j1
    return added, removed


def _split_think(content: str) -> tuple[str, str]:
    if "</think>" in content:
        think, _, say = content.replace("<think>", "").partition("</think>")
    elif "<think>" in content:
        think, say = content.replace("<think>", ""), ""
    else:
        think, say = "", content
    return think.strip(), say.strip()


def _new_call(call: Json) -> tuple[Json, Json]:
    args = _arguments(call)
    name = str((call.get("function") or {}).get("name") or "")
    path = args.get("file_path") or args.get("path") or ""
    item: Json = {
        "tool": name,
        "file": str(path).removeprefix("/app/"),
        "query": str(args.get("query") or ""),
        "out": "",
        "ok": None,
    }
    if name == "Edit":
        old, new = str(args.get("old_string") or ""), str(args.get("new_string") or "")
        added, removed = _line_counts(old, new)
        item["edit"] = {"old": old, "new": new, "add": added, "del": removed}
    if name == "run_tests":
        item["test"] = None
    return item, args


@functools.lru_cache(maxsize=32)
def _names_in(path: str, mtime_ns: int) -> tuple[str, ...]:
    text = Path(path).read_text(encoding="utf-8-sig", errors="replace")
    return tuple(_TEST_NAME.findall(text))


def visible_test_names(repo: Path, game: str, first: Json | None) -> list[str]:
    """Names of the visible tests in source order. [] when no source file agrees with the
    first report (same total, and every failing name is among them)."""
    if first is None:
        return []
    candidates = [
        repo / "games" / game / "Assets/Tests/Visible/VisibleKeypointTests.cs"
    ]
    pattern = f"{glob.escape(game)}-headless/*/workspace/Assets/Tests/Visible/EditMode"
    candidates += sorted((repo / "tasks").glob(f"{pattern}/VisibleKeypointTests.cs"))
    for path in candidates:
        try:
            names = list(_names_in(str(path), path.stat().st_mtime_ns))
        except OSError:
            continue
        if len(names) == first["t"] and set(first["f"]) <= set(names):
            return names
    return []


def _first_message(text: str) -> tuple[str, str, str, str, str]:
    """(bug report, prompt, record, pretest, peers) from the first user message. The
    record is what the harness tells about the rounds before this one."""
    shown = _REPORT.search(text)
    # the line above the result is its heading, and the wording of it has changed
    start = text.rfind("\n", 0, max(0, shown.start() - 1)) + 1 if shown else len(text)
    peers_at = text.find(_PEERS, start)
    end = peers_at if peers_at >= 0 else len(text)
    pretest, peers = text[start:end].strip(), text[end:].strip()
    record_at = _RECORD.search(text, 0, start)
    cut = record_at.start() if record_at else start
    prompt = text[:cut].rstrip("-\n ")
    record = text[cut:start].strip("-\n ")
    report = re.sub(r"^Bug report:\s*", "", prompt.split("\n\nThe project is in")[0])
    return report.strip(), prompt, record, pretest, peers


def _rounds(data: Json, record: str) -> Json:
    """How many rounds (chats) the run had. The log keeps the messages of the last one."""
    fresh = data.get("fresh_attempt")
    records = fresh.get("records") if isinstance(fresh, dict) else None
    known = [r for r in records or [] if isinstance(r, dict)]
    if len(known) < 2:
        return {"of": 2 if record else 1, "turns": None, "elapsed": None}
    return {
        "of": len(known),
        "turns": sum(int(r.get("n_steps") or 0) for r in known),
        "elapsed": round(sum(float(r.get("elapsed_sec") or 0) for r in known), 1),
    }


def parse_run(path: Path, game: str, repo: Path = REPO) -> Run:
    """Read one log. Raises ValueError or OSError when the file is not a readable log."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("not a trajectory")
    messages = [m for m in data.get("messages") or [] if isinstance(m, dict)]
    system = next(
        (str(m.get("content") or "") for m in messages if m.get("role") == "system"), ""
    )
    first_text = next(
        (str(m.get("content") or "") for m in messages if m.get("role") == "user"), ""
    )
    report, prompt, record, pretest, peers = _first_message(first_text)
    first = parse_tests(pretest) if pretest else None

    extension = data.get("leaf_extension") or {}
    v8 = extension.get("v8") or {}
    partial = bool(data.get("partial")) or ".partial." in path.name
    timing: dict[int, list[float]] = {}
    for request in extension.get("model_requests") or []:
        turn = request.get("turn")
        if isinstance(turn, int):
            slot = timing.setdefault(turn, [0.0, 0.0])
            slot[0] += float(request.get("sec") or 0)
            slot[1] = max(slot[1], float(request.get("prompt_tokens") or 0))

    turns: list[Json] = []
    pending: list[list[tuple[Json, str]]] = []  # per turn: calls and their ids
    for message in messages:
        role = message.get("role")
        if role == "assistant":
            think, say = _split_think(str(message.get("content") or ""))
            # Ollama gives the thinking in a field of its own (LFM3)
            apart = message.get("reasoning_content") or message.get("reasoning") or ""
            think = think or str(apart).strip()
            n = len(turns) + 1
            sec, ctx = (timing.get(n) or [0.0, 0.0]) if not partial else (0.0, 0.0)
            turn: Json = {
                "n": n,
                "sec": round(sec, 1) if sec else None,
                "ctx": int(ctx) if ctx else None,
                "think": cap(think, THINK_CAP),
                "say": say,
                "calls": [],
                "notes": [],
                "test": None,
            }
            ids = []
            for raw in message.get("tool_calls") or []:
                if isinstance(raw, dict):
                    item, _ = _new_call(raw)
                    turn["calls"].append(item)
                    ids.append((item, str(raw.get("id") or "")))
            turns.append(turn)
            pending.append(ids)
        elif role == "tool" and turns:
            _answer(turns[-1], pending[-1], message)
    # state_block: the harness block the model saw before turn `step`
    for entry in v8.get("state_log") or []:
        step = entry.get("step") if isinstance(entry, dict) else None
        if isinstance(step, int) and 1 <= step <= len(turns) and entry.get("text"):
            turns[step - 1]["notes"].insert(0, ("state_block", cap(str(entry["text"]))))
    _mark_clean_compiles(turns, v8)
    for turn in turns:
        turn["notes"] = [{"kind": k, "text": t} for k, t in turn["notes"]]
    steps = turns
    counts = Counter(note["kind"] for turn in steps for note in turn["notes"])

    last = next((t["test"] for t in reversed(steps) if t["test"]), None) or first
    grade = data.get("unity_grade")
    outcomes = grade.get("outcomes") if isinstance(grade, dict) else None
    hidden = None
    if isinstance(outcomes, dict) and outcomes:
        passed = sum(1 for v in outcomes.values() if v == "passed")
        hidden = {"p": passed, "t": len(outcomes)}
    reward = data.get("reward")
    exit_reason = str(data.get("exit_reason") or "")
    return Run(
        partial=partial,
        reward=float(reward) if isinstance(reward, (int, float)) else None,
        exit=exit_reason,
        summary={
            "exit": exit_reason,
            "turns": len(steps),
            "elapsed": round(float(data.get("elapsed_sec") or 0), 1),
            "first": first,
            "last": last,
            "rounds": _rounds(data, record),
        },
        extra={
            "system": system,
            "report": report,
            "prompt": prompt,
            "record": record,
            "pretest": pretest,
            "peers": peers,
            "names": visible_test_names(repo, game, first),
            "hidden": hidden,
            "steps": steps,
        },
        counts=counts,
    )


def _answer(turn: Json, calls: list[tuple[Json, str]], message: Json) -> None:
    """Attach a tool message to its call: by id, else the first call without a result."""
    wanted = str(message.get("tool_call_id") or "")
    item = next(
        (c for c, cid in calls if cid and cid == wanted and c["ok"] is None), None
    )
    if item is None:
        item = next((c for c, _ in calls if c["ok"] is None), None)
    if item is None:
        return
    result = read_result(item["tool"], str(message.get("content") or ""))
    item["out"], item["ok"] = result.out, result.ok
    if item["tool"] == "run_tests":
        item["test"] = result.test
    turn["test"] = result.newest or turn["test"]
    turn["notes"].extend(result.notes)


def _mark_clean_compiles(turns: list[Json], v8: Json) -> None:
    """A compile check that found no error leaves no text in the log. The harness counts
    one for each turn that changed a script, so when the count agrees with the turns,
    every such turn gets an empty compile_check note."""
    checks = v8.get("compile_checks")
    if not isinstance(checks, int):
        return
    edited = [
        t
        for t in turns
        if any(
            c["tool"] == "Edit" and c["ok"] and c["file"].lower().endswith(".cs")
            for c in t["calls"]
        )
    ]
    if len(edited) != checks:
        return
    for turn in edited:
        if not any(kind == "compile_check" for kind, _ in turn["notes"]):
            turn["notes"].append(("compile_check", ""))


# --- tasks and harness config -------------------------------------------------------


def load_tasks(repo: Path = REPO) -> list[Json]:
    tasks = []
    for task_set in TASK_SETS:
        for path in sorted((repo / "tasks" / task_set).glob("*/tests/expected.json")):
            try:
                expected = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(expected, dict):
                continue
            locations = expected.get("fault_locations")
            tasks.append(
                {
                    "id": path.parent.parent.name,
                    "set": task_set,
                    "report": str(expected.get("report") or ""),
                    "faults": len(locations) if isinstance(locations, list) else 0,
                }
            )
    return tasks


class ConfigError(Exception):
    """The harness config cannot be read."""


def _expand(value: Any) -> Any:
    if isinstance(value, str):
        return _ENV.sub(lambda m: os.environ.get(m[1], m[2] or ""), value)
    if isinstance(value, list):
        return [_expand(v) for v in value]
    if isinstance(value, dict):
        return {k: _expand(v) for k, v in value.items()}
    return value


def _number(value: Any) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return 0


def load_harness(path: Path, repo: Path = REPO) -> Json:
    """The parts of the harness config that the page shows (without `counts`)."""
    try:
        import yaml  # not needed by the runs, so a missing module only hits this page
    except ImportError as exc:
        raise ConfigError("Thiếu gói PyYAML, nên không đọc được cấu hình.") from exc

    try:
        config = _expand(yaml.safe_load(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, yaml.YAMLError) as exc:
        raise ConfigError(f"Cannot read {path}: {exc}") from exc
    if not isinstance(config, dict):
        raise ConfigError(f"{path} is not a mapping")
    unity = config.get("unity") if isinstance(config.get("unity"), dict) else {}
    model = config.get("model") if isinstance(config.get("model"), dict) else {}
    off = unity.get("v8_off")
    try:
        shown = path.resolve().relative_to(repo.resolve()).as_posix()
    except ValueError:
        shown = str(path)
    return {
        "file": shown,
        "limits": {
            "steps": _number(config.get("max_steps")),
            "seconds": _number(config.get("max_total_time_sec")),
            "context": _number(config.get("max_context_tokens")),
            "output": _number(model.get("max_tokens_per_turn")),
        },
        "flags": {k: v for k, v in unity.items() if isinstance(v, bool)},
        "off": [str(x) for x in off] if isinstance(off, list) else [],
    }


# --- the store the server uses ------------------------------------------------------


def _job_part(job: Json | None, stage: str) -> Json:
    """The fields of RunSummary that only a run started from the page has."""
    if job is None:
        return {"ask": "", "after": "", "graded": True, "job": None}
    return {
        "ask": job.get("ask") or "",
        "after": job.get("after") or "",
        "graded": bool(job.get("graded", True)),
        "job": {
            "alive": job["alive"],
            "stopping": job["stopping"],
            "stage": stage,
            "error": job["error"],
        },
    }


Pair = tuple[Found, Run, list[Found]]  # the log, its parse, every file of its key


class RunStore:
    """Scans the roots and keeps the last good parse of every log."""

    def __init__(
        self,
        roots: list[Path],
        *,
        repo: Path = REPO,
        config: Path | None = None,
        jobs: Any = None,
    ) -> None:
        self.roots = [Path(r) for r in roots]
        self.repo = repo
        self.config = config or DEFAULT_CONFIG
        self.jobs = jobs  # scripts/ui/jobs.py: the runs started from the page, or None
        self._cache: dict[Path, tuple[int, int, Run]] = {}
        self._lock = threading.Lock()

    def _load(self, found: Found) -> Run | None:
        with self._lock:
            hit = self._cache.get(found.path)
        if hit and hit[0] == found.mtime_ns and hit[1] == found.size:
            return hit[2]
        try:
            run = parse_run(found.path, found.game, self.repo)
        except (OSError, ValueError):
            # a log that is being written may not be valid JSON for a moment
            return hit[2] if hit else None
        with self._lock:
            self._cache[found.path] = (found.mtime_ns, found.size, run)
        return run

    def _best(self, candidates: list[Found]) -> Pair | None:
        for found in candidates:
            run = self._load(found)
            if run is not None:
                return found, run, candidates
        return None

    def runs(self) -> list[Pair]:
        """Every run that can be read now, in key order."""
        best = (self._best(c) for _, c in sorted(scan(self.roots).items()))
        return [pair for pair in best if pair is not None]

    @staticmethod
    def summary(
        found: Found, run: Run, candidates: list[Found], now: float, job: Json | None = None
    ) -> Json:
        mtime = found.mtime_ns / 1e9
        if not run.partial:
            status = (
                "ungraded"
                if run.reward is None
                else "passed" if run.reward == 1.0 else "failed"
            )
        elif run.exit == "running":
            # a git checkout makes the files of a report new, but nothing runs there
            fresh = now - mtime < RUNNING_SEC and not report_date(found)
            status = "running" if fresh else "stopped"
        else:
            status = "stopped" if run.exit == "cancelled" else "ungraded"
        if job and job["alive"] and run.partial:
            status = "running"
        elif job and status == "running":
            status = "stopped"
        elif job and not job["graded"] and not run.partial:
            status = "ungraded"
        return {
            "key": found.key,
            "batch": found.batch,
            "game": found.game,
            "task": found.task,
            "model": model_name(candidates),
            "date": run_date(candidates),
            "status": status,
            **run.summary,
            "mtime": mtime,
            **_job_part(job, "model" if run.exit == "running" else "grade"),
        }

    @staticmethod
    def _without_log(job: Json) -> Json:
        """A run started from the page whose first log is not there yet, or never came."""
        batch, game, task, _ = job["key"].split("/")
        return {
            "key": job["key"],
            "batch": batch,
            "game": game,
            "task": task,
            "model": job["model"],
            "date": time.strftime("%Y-%m-%d", time.localtime(job["started"])),
            "status": "running" if job["alive"] else "stopped",
            "exit": "",
            "turns": 0,
            "elapsed": 0.0,
            "first": None,
            "last": None,
            "rounds": {"of": 1, "turns": None, "elapsed": None},
            "mtime": job["started"],
            **_job_part(job, "setup"),
        }

    def _started(self) -> dict[str, Json]:
        jobs = self.jobs.all().values() if self.jobs else ()
        return {job["key"]: job for job in jobs}

    def index(self, now: float | None = None) -> Json:
        now = time.time() if now is None else now
        jobs = self._started()
        pairs = self.runs()
        logged = {found.key for found, _, _ in pairs}
        return {
            "runs": [
                *(self.summary(*pair, now, jobs.get(pair[0].key)) for pair in pairs),
                *(self._without_log(j) for k, j in jobs.items() if k not in logged),
            ],
            "tasks": load_tasks(self.repo),
        }

    def find(self, key: str) -> Json | None:
        """Where an earlier run is, for a run that goes on from it."""
        pair = self._best(scan(self.roots, key).get(key, []))
        if pair is None:
            return None
        found, run, candidates = pair
        return {
            "task": found.task,
            "game": found.game,
            "seed": int(key.rsplit("/", 1)[1]),
            "report": run.extra["report"],
            "folders": [c.path.parent for c in candidates],
        }

    def live(self, key: str, now: float | None = None) -> Json | None:
        """What the model is writing at this moment (frognano/harness/leaf/live_text.py)."""
        now = time.time() if now is None else now
        parts = key_parts(key)
        if parts is None:
            return None
        batch, game, task, seed = parts
        for root in self.roots:
            path = root / batch / game / "trajectories" / task / f"trajectory_seed-{seed}.live.json"
            try:
                if now - path.stat().st_mtime > LIVE_SEC:
                    continue
                value = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(value, dict):
                return {k: value.get(k) or d for k, d in (("turn", 0), ("think", ""), ("say", ""), ("tool", ""), ("chars", 0))}
        return None

    def detail(self, key: str, now: float | None = None) -> Json | None:
        now = time.time() if now is None else now
        job = self._started().get(key)
        pair = self._best(scan(self.roots, key).get(key, []))
        if pair is not None:
            # the files the run left: with them a next run can go on from here
            name = f"assets_seed-{key.rsplit('/', 1)[1]}"
            kept = any((c.path.parent / name).is_dir() for c in pair[2])
            return {**self.summary(*pair, now, job), **pair[1].extra, "kept": kept}
        if job is None:
            return None
        nothing = dict.fromkeys(("system", "report", "prompt", "record", "pretest", "peers"), "")
        nothing["report"] = (job.get("said") or [""])[0]
        return {**self._without_log(job), **nothing, "names": [], "hidden": None, "steps": [], "kept": False}

    def harness(self) -> Json:
        info = load_harness(self.config, self.repo)
        counts = {kind: 0 for kind in NOTE_KINDS}
        counts.update(pretest=0, consistency=0)
        for _, run, _ in self.runs():
            for kind, number in run.counts.items():
                counts[kind] = counts.get(kind, 0) + number
            counts["pretest"] += run.summary["first"] is not None
            counts["consistency"] += bool(run.extra["peers"])
        return {**info, "counts": counts}
