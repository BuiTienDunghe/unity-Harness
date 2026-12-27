"""Start and stop harness runs from the viewer, and tell how the runs it started are going.

Every run has a folder of its own, <runs of this machine>/ui-<time>/:

    job.json     what to play (written here, once)
    state.json   how it goes (written by launch.py about once a second)
    stop         made here to end the run
    launch.log   what the harness printed
    task/        the task, when it is not one of the repository
    <game>/      the logs of the harness, as in every other run

So the viewer can be closed and opened again while a run goes on. One run at a time: the machine
has one GPU and one Unity Editor. Nothing here starts a model, Docker or Colab.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from scripts.ui import runs

Json = dict[str, Any]
REPO = runs.REPO
# The model servers of this machine: part of the model's name -> its address and its tokenizer.
SERVERS = (
    ("lfm3", "http://127.0.0.1:11555/v1", Path.home() / "lfm3-probe" / "tok"),
    ("nanbeige", "http://127.0.0.1:11556/v1", Path.home() / "lfm3-probe" / "tok-nanbeige"),
)
GAMES = ("redrunner", "coin-arena")
# A task whose files, with its solution on top, are the game without a fault.
PLAIN = {"redrunner": "mp-dev-02", "coin-arena": "mp-dev-07"}
FREE_TASK = "free-ui"
TASK_FOLDER = "task"
MIN_TEXT, MAX_TEXT = 8, 1500
SILENT_SEC = 25  # launch.py writes once a second; after this long without a change it is gone
READY_SEC = 4
UNGRADED = "#!/bin/bash\n# Typed by a person: nothing grades it.\nmkdir -p /logs/verifier\necho 0 > /logs/verifier/reward.txt\n"


class JobError(Exception):
    """The run cannot be started or stopped; the text is for the page."""


def windows_path(path: Path) -> str:
    """The path as a Windows program names it. The harness runs on Windows, the viewer in WSL."""
    text = str(path)
    if os.name == "nt":
        return text
    drive = re.match(r"^/mnt/([a-z])/(.*)$", text)
    if drive:
        return f"{drive[1].upper()}:\\" + drive[2].replace("/", "\\")
    return rf"\\wsl.localhost\{os.environ.get('WSL_DISTRO_NAME', 'Ubuntu')}" + text.replace("/", "\\")


def one_paragraph(text: Any) -> str:
    """The harness takes the first paragraph of the instruction as the bug report."""
    said = " ".join(text.split()) if isinstance(text, str) else ""
    if len(said) < MIN_TEXT:
        raise JobError(f"Hãy viết rõ hơn, ít nhất {MIN_TEXT} ký tự.")
    if len(said) > MAX_TEXT:
        raise JobError(f"Mô tả dài {len(said)} ký tự, tối đa {MAX_TEXT}.")
    return said


# --- the task folders the viewer makes -------------------------------------------------------


def _write_report(task: Path, report: str) -> None:
    for name in ("instruction.md", "instruction-unity.md"):
        path = task / name
        rest = path.read_text(encoding="utf-8").strip().split("\n\n", 1)[1]
        path.write_text(f"Bug report: {report}\n\n{rest}\n", encoding="utf-8")


def _point_at_base(task: Path, repo: Path, deleted: list[str] | None = None) -> None:
    """The base project by its full path: the folder made here is outside the repository."""
    path = task / "workspace.json"
    if not path.is_file():
        return
    spec = json.loads(path.read_text(encoding="utf-8"))
    if not Path(spec["base"]).is_absolute() and "\\" not in spec["base"]:
        spec["base"] = windows_path(repo / spec["base"])
    if deleted:
        spec["deleted"] = sorted({*spec.get("deleted", []), *deleted})
    path.write_text(json.dumps(spec, indent=1) + "\n", encoding="utf-8")


def free_task(repo: Path, game: str, report: str, dest: Path) -> None:
    """The game without a fault, and the person's own words as the report."""
    source = repo / "tasks" / "multi-place-dev" / PLAIN[game]
    skip = shutil.ignore_patterns("variants", "*.patch", "expected.json", "hidden")
    shutil.copytree(source, dest, ignore=skip)
    if (dest / "workspace.json").is_file():
        shutil.rmtree(dest / "workspace")  # the base project is the game without a fault
    else:
        shutil.copytree(source / "solution" / "files", dest / "workspace", dirs_exist_ok=True)
    shutil.rmtree(dest / "solution" / "files", ignore_errors=True)
    (dest / "tests" / "test.sh").write_text(UNGRADED, encoding="utf-8")
    toml = dest / "task.toml"
    kept = [ln for ln in toml.read_text(encoding="utf-8").splitlines() if not ln.startswith("kind")]
    toml.write_text("\n".join(kept) + "\n", encoding="utf-8")
    _point_at_base(dest, repo)
    _write_report(dest, report)


MARKER = ".frognano-assets-diff.json"


def next_task(repo: Path, source: Path, kept: Path, report: str, dest: Path) -> None:
    """The task `source` again, on the files that the earlier run left in `kept`
    (frognano/unity/kept_assets.py: a whole Assets folder, or only what differs)."""
    shutil.copytree(source, dest)
    assets = dest / "workspace" / "Assets"
    gone: list[str] = []
    if (kept / MARKER).is_file():
        marker = json.loads((kept / MARKER).read_text(encoding="utf-8"))
        shutil.copytree(kept, assets, dirs_exist_ok=True, ignore=shutil.ignore_patterns(MARKER))
        base = json.loads((dest / "workspace.json").read_text(encoding="utf-8"))["base"]
        for rel in marker.get("deleted") or []:
            target = (assets / rel).resolve()
            if not target.is_relative_to(assets.resolve()):
                raise JobError("Log của run trước có đường dẫn lạ, nên không chạy tiếp được.")
            if target.is_dir():
                shutil.rmtree(target)
            else:
                target.unlink(missing_ok=True)
            if (_local(repo, base) / "Assets" / rel).exists():
                gone.append(f"Assets/{rel}")
    else:
        shutil.rmtree(assets, ignore_errors=True)
        shutil.copytree(kept, assets)
    _point_at_base(dest, repo, gone)
    _write_report(dest, report)


def _local(repo: Path, base: str) -> Path:
    """The base project of a workspace.json, seen from here."""
    found = re.match(r"^\\\\wsl\.localhost\\[^\\]+(\\.*)$", base)
    if found and os.name != "nt":
        return Path(found[1].replace("\\", "/"))
    path = Path(base)
    return path if path.is_absolute() else repo / path


# --- the machine -------------------------------------------------------------------------------


def _models_at(url: str) -> list[str]:
    try:
        with urllib.request.urlopen(f"{url}/models", timeout=2) as reply:
            data = json.loads(reply.read())
        return [str(m["id"]) for m in data.get("data") or []]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return []


def _output(*command: str) -> str | None:
    """What a Windows program printed, or None when it failed."""
    try:
        done = subprocess.run(
            command, capture_output=True, timeout=15, check=False, stdin=subprocess.DEVNULL,
            cwd="/mnt/c" if os.name != "nt" else None,
        )  # fmt: skip
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.decode("utf-8", "replace") if done.returncode == 0 else None


class Machine:
    """What a run needs from this machine. The tests put a fake in its place."""

    def __init__(self, home: Path) -> None:
        self.home = home  # the folder that holds runs/ and the Python of the harness
        self.python = home / "venv" / "Scripts" / "python.exe"

    def models(self) -> list[Json]:
        with ThreadPoolExecutor(len(SERVERS)) as pool:
            found = pool.map(lambda s: _models_at(s[1]), SERVERS)
            return [
                {"id": name.removesuffix(":latest"), "url": url, "tokenizer": windows_path(tokenizer)}
                for (part, url, tokenizer), names in zip(SERVERS, found, strict=True)
                for name in names
                if part in name.lower()
            ]

    def docker(self) -> bool:
        return bool((_output("docker.exe", "version", "--format", "{{.Server.Version}}") or "").strip())

    def unity(self) -> bool:
        return "Unity.exe" in (_output("tasklist.exe", "/FI", "IMAGENAME eq Unity.exe", "/NH") or "")

    def start(self, job: Path) -> None:
        with (job.parent / "launch.log").open("wb") as log:
            subprocess.Popen(  # noqa: S603 - fixed program, and the person's words are in job.json
                [str(self.python), "-u", "-B", "-X", "utf8", windows_path(REPO / "scripts/ui/launch.py"), windows_path(job)],
                stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, cwd=job.parent,
                start_new_session=True,
            )  # fmt: skip

    def kill(self, pid: int) -> None:
        _output("taskkill.exe", "/PID", str(pid), "/T", "/F")


# --- the runs the viewer started ---------------------------------------------------------------


def _read(path: Path) -> Json:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


@dataclass
class Jobs:
    root: Path | None  # the runs folder of this machine; None: nothing can be started
    repo: Path = REPO
    machine: Any = None
    _seen: dict[str, tuple[int, float]] = field(default_factory=dict)
    _lock: Any = field(default_factory=threading.Lock)
    _starting: Any = field(default_factory=threading.Lock)
    _ready: tuple[float, Json] | None = None

    def __post_init__(self) -> None:
        if self.machine is None and self.root is not None:
            self.machine = Machine(self.root.parent)

    # --- reading ---

    def all(self) -> dict[str, Json]:
        """Every run started here, by the name of its folder."""
        if self.root is None:
            return {}
        found = {}
        for path in sorted(self.root.glob("ui-*/job.json")):
            job = _read(path)
            if job.get("key"):
                found[path.parent.name] = {**job, **self._progress(path.parent)}
        return found

    def _progress(self, folder: Path) -> Json:
        state = _read(folder / "state.json")
        alive = state.get("state", "running") == "running" and self._beats(folder)
        error = str(state.get("error") or "")
        if not alive and state.get("state") != "done" and not error and not (folder / "stop").exists():
            error = "Tiến trình chạy harness đã tắt giữa chừng."
        return {"alive": alive, "stopping": (folder / "stop").exists(), "pid": state.get("pid"), "error": error}

    def _beats(self, folder: Path) -> bool:
        """launch.py still writes. Judged by our own clock from the second look on, because the
        clock of Windows may differ from the one of WSL."""
        path = folder / "state.json"
        try:
            stamp = (path if path.exists() else folder / "job.json").stat().st_mtime_ns
        except OSError:
            return False
        now, known = time.monotonic(), self._seen.get(folder.name)
        if known is None:
            known = (stamp, now - max(0.0, time.time() - stamp / 1e9))
        elif known[0] != stamp:
            known = (stamp, now)
        self._seen[folder.name] = known
        return now - known[1] < SILENT_SEC

    def ready(self) -> Json:
        """Whether a run can start now, and with which models."""
        if self.root is None or not self.machine.python.is_file():
            return {"models": [], "problem": "Máy này chưa cài harness, nên app chỉ xem được log.", "busy": None}
        with self._lock:
            if self._ready is None or time.monotonic() - self._ready[0] > READY_SEC:
                with ThreadPoolExecutor(3) as pool:
                    models, docker, unity = (pool.submit(f) for f in (self.machine.models, self.machine.docker, self.machine.unity))
                    seen = {"models": models.result(), "docker": docker.result(), "unity": unity.result()}
                self._ready = (time.monotonic(), seen)
            seen = self._ready[1]
        busy = next((j["key"] for j in self.all().values() if j["alive"]), None)
        problem = ""
        if busy:
            problem = "Máy đang chạy một run. Mỗi lúc chỉ chạy được một run."
        elif not seen["models"]:
            problem = "Chưa có model nào đang mở. Mở server model rồi thử lại."
        elif not seen["docker"]:
            problem = "Docker Desktop chưa mở. Mở Docker rồi thử lại."
        elif seen["unity"]:
            problem = "Unity đang mở ở chỗ khác. Đóng Unity rồi thử lại."
        return {"models": [m["id"] for m in seen["models"]], "problem": problem, "busy": busy}

    # --- starting ---

    def start(self, asked: Json, find: Any = None) -> str:
        """Start a run and give its key. `asked`: model, and one of task | text + game | text + after.
        `find(key)` gives the task, game and log folders of an earlier run."""
        with self._starting:  # one after the other, so the second sees the run of the first
            self._ready = None
            ready = self.ready()
            if ready["problem"]:
                raise JobError(ready["problem"])
            model = next((m for m in self.machine.models() if m["id"] == asked.get("model")), None)
            if model is None:
                raise JobError("Model này không còn mở. Chọn model khác.")
            name = stamp = f"ui-{time.strftime('%m%d-%H%M%S')}"
            more = 1
            while (self.root / name).exists():  # a second run within the same second
                more += 1
                name = f"{stamp}-{more}"
            folder = self.root / name
            folder.mkdir()
            try:
                job = self._plan(asked, folder, find)
                minutes = asked.get("minutes")
                job.update(
                    key=f"{name}/{job['game']}/{job['task']}/0", model=model["id"], base_url=model["url"],
                    tokenizer=model["tokenizer"], started=time.time(),
                    minutes=min(30, max(1, minutes)) if type(minutes) is int else None,
                )  # fmt: skip
                (folder / "job.json").write_text(json.dumps(job, ensure_ascii=False, indent=1), encoding="utf-8")
                self.machine.start(folder / "job.json")
            except BaseException:
                shutil.rmtree(folder, ignore_errors=True)
                raise
        return job["key"]

    def _plan(self, asked: Json, folder: Path, find: Any) -> Json:
        known = {t["id"]: t for t in runs.load_tasks(self.repo)}
        if asked.get("after"):
            return self._follow(str(asked["after"]), asked.get("text"), folder, find)
        if asked.get("task"):
            task = known.get(str(asked["task"]))
            if task is None:
                raise JobError("Không có lỗi này trong danh sách.")
            source = self.repo / "tasks" / task["set"]
            game = "redrunner" if (source / task["id"] / "workspace.json").is_file() else "coin-arena"
            return {"task": task["id"], "game": game, "dataset": windows_path(source), "graded": True, "ask": "", "said": [task["report"]], "after": ""}
        game = asked.get("game")
        if game not in GAMES:
            raise JobError("Hãy chọn game để chạy.")
        text = one_paragraph(asked.get("text"))
        # the name of the set is the name of the saved Unity Library of Coin Arena
        dest = folder / TASK_FOLDER / "multi-place-dev" / FREE_TASK
        free_task(self.repo, game, text, dest)
        return {"task": FREE_TASK, "game": game, "dataset": windows_path(dest.parent), "graded": False, "ask": text, "said": [text], "after": ""}

    def _follow(self, key: str, text: Any, folder: Path, find: Any) -> Json:
        text = one_paragraph(text)
        before = find(key) if find else None
        if before is None:
            raise JobError("Không tìm thấy run trước.")
        kept = next((p / f"assets_seed-{before['seed']}" for p in before["folders"] if (p / f"assets_seed-{before['seed']}").is_dir()), None)
        if kept is None:
            raise JobError("Run này không giữ lại file đã sửa, nên không nhắn tiếp được.")
        job = self.all().get(key.split("/", 1)[0], {})
        made = sorted(self.root.glob(f"{key.split('/', 1)[0]}/{TASK_FOLDER}/*/{before['task']}")) if job else []
        source = made[0] if made else next(iter(sorted((self.repo / "tasks" / s / before["task"]) for s in runs.TASK_SETS if (self.repo / "tasks" / s / before["task"]).is_dir())), None)
        if source is None:
            raise JobError("Không còn đề bài của run này trong repo.")
        said = list(job.get("said") or [before["report"]])
        report = f"{text} (The project already holds the changes made for what was reported before: {' / '.join(said)})"
        dest = folder / TASK_FOLDER / source.parent.name / before["task"]
        next_task(self.repo, source, kept, report, dest)
        return {"task": before["task"], "game": before["game"], "dataset": windows_path(dest.parent), "graded": bool(job.get("graded", True)), "ask": text, "said": [*said, text], "after": key}

    # --- stopping ---

    def stop(self, key: str, now: bool = False) -> None:
        """Ask the run to end, or with `now` end its programs at once. Only runs started here."""
        name = key.split("/", 1)[0]
        job = self.all().get(name)
        if job is None or job["key"] != key:
            raise JobError("App chỉ dừng được run do app bắt đầu.")
        if not job["alive"]:
            raise JobError("Run này đã dừng.")
        (self.root / name / "stop").touch()
        if now and isinstance(job["pid"], int):
            self.machine.kill(job["pid"])
        self._ready = None
