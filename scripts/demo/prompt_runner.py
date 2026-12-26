"""Prompt mode of the demo studio: the person types what to change, the model changes the game.

A typed prompt becomes a level-A free request (scripts/free_tasks.py): it has no criteria test,
so a run is never called solved. The result says what changed and which of the game's own tests
fail afterwards; a person reads the diff to see whether the wish was met.

The start is the original game or one of the buggy games of the prompts in prompt_presets.json.
Agent settings: configs/free-a2.yaml, the ones free requests have been run with. The later
new-failure and minimality notes ask the agent to undo changes that turn a test red, and a
requested change may do exactly that.

Each run has its own folder under RUNS_ROOT (short on purpose: Windows paths stop at 260
characters), with result.json at the end.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from frognano.datasets.workspace import WORKSPACE_FILE
from scripts import free_tasks as ft
from scripts.demo.live_runner import EmitFn, LiveAgentRunner
from scripts.demo.trajectory_loader import REPO_ROOT, parse_trajectory

logger = logging.getLogger(__name__)

RUNS_ROOT = Path.home() / "uw" / "p"
PRESETS_FILE = Path(__file__).resolve().parent / "prompt_presets.json"
CONFIG = REPO_ROOT / "configs" / "free-a2.yaml"
BUG_TASK_DIRS = ("redrunner", "redrunner-heldout-v5", "redrunner-heldout")
MODELS = {"qwen3.5-4b": "Qwen3.5-4B", "frognano-4b": "FrogNano-4B"}
MIN_PROMPT, MAX_PROMPT = 10, 800
RESULT_FILE = "result.json"


@lru_cache(maxsize=1)
def presets() -> list[dict[str, str]]:
    return json.loads(PRESETS_FILE.read_text(encoding="utf-8"))


def buggy_starts() -> dict[str, str]:
    """Bug task id -> its title, for the buggy games a prompt may start from."""
    return {p["start"]: p["start_title"] for p in presets() if p["start"]}


def bug_task_dir(task_id: str) -> Path:
    for name in BUG_TASK_DIRS:
        folder = REPO_ROOT / "tasks" / name / task_id
        if (folder / WORKSPACE_FILE).is_file():
            return folder
    raise ValueError(f"không tìm thấy game lỗi {task_id!r}")


def check_prompt(text: Any) -> str:
    """The prompt as one paragraph, or ValueError with a message for the page."""
    prompt = ft.one_paragraph(text if isinstance(text, str) else "")
    if len(prompt) < MIN_PROMPT:
        raise ValueError(f"lệnh quá ngắn, cần ít nhất {MIN_PROMPT} ký tự")
    if len(prompt) > MAX_PROMPT:
        raise ValueError(f"lệnh quá dài ({len(prompt)} ký tự), tối đa {MAX_PROMPT}")
    return prompt


def build_prompt_task(prompt: str, start: str, run_dir: Path) -> Path:
    """The task folder of a prompt: a level-A free request, on the buggy game if `start` is set."""
    source = run_dir / "request" / run_dir.name
    source.mkdir(parents=True)
    (source / "request.json").write_text(
        json.dumps({"id": run_dir.name, "level": "A", "request": prompt}, ensure_ascii=False),
        encoding="utf-8",
    )
    tasks = run_dir / "tasks"
    ft.build_request(ft.load_request(source), tasks)
    task_dir = tasks / run_dir.name

    # The base is given as an absolute path: the run folder is outside the repository.
    spec = {"base": str(REPO_ROOT / "games" / "redrunner"), "project": "redrunner"}
    if start:
        bug = bug_task_dir(start)
        ft.rt.apply_overlay(task_dir / "workspace", bug / "workspace")
        deleted = json.loads((bug / WORKSPACE_FILE).read_text(encoding="utf-8")).get("deleted")
        if deleted:
            spec["deleted"] = deleted
        # The grader first runs the hidden tests on a reference solution and refuses to grade when
        # one fails. The buggy game itself would fail, so the reference is the bug's own fix.
        ft.rt.apply_overlay(task_dir / "solution" / "files", bug / "solution" / "files")
    (task_dir / WORKSPACE_FILE).write_text(json.dumps(spec), encoding="utf-8")
    return task_dir


def list_runs(limit: int = 30) -> list[dict[str, Any]]:
    """The results of earlier prompts, newest first."""
    rows = []
    if RUNS_ROOT.is_dir():
        for path in sorted(RUNS_ROOT.glob(f"*/{RESULT_FILE}"), reverse=True)[:limit]:
            try:
                rows.append(json.loads(path.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                continue
    return rows


def remove_leftovers(run_id: str) -> None:
    """Remove the container and the Unity folder of a stopped run; a killed run cannot do it.

    `run_id` is unique to the run and part of both names, so nothing else can match.
    """
    try:
        found = subprocess.run(
            ["docker", "ps", "-aq", "--filter", f"name=^local-{run_id}-"],
            capture_output=True, text=True, timeout=30, check=False,
        )  # fmt: skip
        ids = found.stdout.split()
        if ids:
            subprocess.run(["docker", "rm", "-f", *ids], capture_output=True, timeout=60, check=False)
    except (OSError, subprocess.SubprocessError):
        logger.warning("Could not remove the container of %s", run_id, exc_info=True)
    unity = Path(os.environ.get("FROGNANO_UNITY_WORKSPACES") or Path.home() / "uw")
    for folder in ("fs", "fe"):
        for path in (unity / folder).glob(f"*{run_id}-*"):
            if path.is_dir():
                shutil.rmtree(path, ignore_errors=True)
            else:
                path.unlink(missing_ok=True)


def outcome(ep: dict[str, Any], start: str) -> tuple[str, str]:
    """(kind, sentence) for a finished episode; kind: ok, warn or bad."""
    if ep["status"] != "completed":
        reason = str(ep["error"] or ep["status"])  # may carry a whole grade: the log has it all
        return "bad", f"Lượt chạy bị lỗi: {reason[:300]}{'…' if len(reason) > 300 else ''}"
    if not ep["files"]:
        return "bad", "Model không sửa gì: lệnh chưa được làm."
    if not ep["graded"]:
        return "warn", "Model đã sửa, nhưng chưa chạy được bộ test kiểm tra lại game."
    if ep["compile_errors"]:
        return "bad", "Game không biên dịch được sau khi sửa."
    n = len(ep["failed_tests"])
    if not n:
        return "ok", "Model đã sửa, chưa biết đúng ý bạn chưa: test cũ của game đều qua nhưng không kiểm tra điều bạn yêu cầu. Hãy đọc phần thay đổi."
    tail = (
        "Có thể do lỗi có sẵn chưa hết, hoặc do chính điều bạn yêu cầu."
        if start
        else "Có thể do chính điều bạn yêu cầu làm test cũ không còn đúng."
    )
    return "warn", f"Model đã sửa, nhưng {n} test của game đang trượt. {tail}"


class PromptRunner(LiveAgentRunner):
    """Runs one typed prompt with run_matrix and streams it to the page."""

    def __init__(
        self,
        *,
        prompt: str,
        start: str = "",
        model_name: str = "qwen3.5-4b",
        gui: bool = False,
        gpu_pause_c: int = 75,
        emit: EmitFn,
    ) -> None:
        self.prompt = check_prompt(prompt)
        if start and start not in buggy_starts():
            raise ValueError(f"game khởi đầu không hợp lệ: {start!r}")
        if model_name not in MODELS:
            raise ValueError(f"model không hợp lệ: {model_name!r}")
        super().__init__(
            task_id=f"free-ui-{time.strftime('%m%d-%H%M%S')}",
            model_name=model_name,
            gpu_pause_c=gpu_pause_c,
            record_video=False,
            emit=emit,
        )
        self.start_game = start
        self.gui = bool(gui)

    def stop(self) -> None:
        super().stop()
        if self._proc is not None:
            remove_leftovers(self.task_id)

    def _emit_step_updates(self, step: dict[str, Any]) -> None:
        super()._emit_step_updates(step)
        if not step["tool_calls"]:  # the closing message: only the grading is left
            self._pipe("verify", "Model đã xong. Đang chạy toàn bộ test của game để kiểm tra (2–3 phút)…")

    def run(self) -> None:
        try:
            self._run()
        except Exception as exc:  # noqa: BLE001 - shown on the page
            logger.exception("Prompt run error")
            self.emit({"type": "error", "message": f"Lỗi khi chạy lệnh: {exc}"})

    def _run(self) -> None:
        self.emit(
            {
                "type": "session_start",
                "mode": "prompt",
                "badge": f"ĐANG CHẠY LỆNH · {MODELS[self.model_name]}",
                "task_id": self.task_id,
                "arm_label": MODELS[self.model_name],
                "n_steps": None,
                "prompt": self.prompt,
                "start": self.start_game,
            }
        )
        self._pipe("unity", "Đang chuẩn bị game và mở Unity (1–2 phút)…")
        run_dir = RUNS_ROOT / self.task_id
        run_dir.mkdir(parents=True, exist_ok=False)
        task_dir = build_prompt_task(self.prompt, self.start_game, run_dir)

        cfg = yaml.safe_load(ft.cell_config(CONFIG.read_text(encoding="utf-8"), self.task_id))
        if self.gui:
            cfg["unity"]["gui"] = True
        config = run_dir / "config.yaml"
        config.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
        env = ft.run_env()
        env["FROGNANO_LOCAL_TASKS"] = str(task_dir.parent)
        env["FROGNANO_GPU_TEMP_PAUSE_C"] = str(self.gpu_pause_c)
        out = run_dir / "o"
        cmd = [
            sys.executable, str(REPO_ROOT / "scripts" / "run_matrix.py"),
            "--config", str(config), "--out", str(out), "--models", self.model_name,
            "--conditions", "F4", "--loop-arm", "rescue", "--tasks-dir", str(task_dir.parent),
        ]  # fmt: skip
        if self._stop.is_set():
            return
        self._proc = subprocess.Popen(
            cmd, cwd=str(REPO_ROOT), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace",
        )  # fmt: skip
        if self._stop.is_set():  # stopped between the check and the start
            self.stop()
        seen: set[int] = set()
        pretest_sent = [False]
        poller = threading.Thread(target=self._poll_partial, args=(out, seen, pretest_sent), daemon=True)
        poller.start()
        assert self._proc.stdout is not None
        with (run_dir / "run.log").open("w", encoding="utf-8", buffering=1) as log:
            for line in self._proc.stdout:
                log.write(line)
                if line.strip() and not self._stop.is_set():
                    self.emit({"type": "live_log", "line": line.rstrip()})
        code = self._proc.wait(timeout=60)
        poller.join(timeout=3)
        if self._stop.is_set():
            return
        self._finish(run_dir, task_dir, out, code, seen)

    def _finish(self, run_dir: Path, task_dir: Path, out: Path, code: int, seen: set[int]) -> None:
        results = next(iter(out.rglob("results.jsonl")), None)
        rows = ft.latest_rows(results.parent) if results else []
        if not rows:
            self.emit(
                {
                    "type": "error",
                    "message": f"Lượt chạy dừng (mã {code}) mà chưa có kết quả. Xem {run_dir / 'run.log'}",
                }
            )
            return
        folder = results.parent
        ep = ft.episode_summary(folder, rows[-1], ft.grades_by_key(folder), task_dir, "A")
        traj = folder / "trajectories" / self.task_id / f"trajectory_seed-{ep['seed']}.json"
        if traj.is_file():
            for step in parse_trajectory(traj, arm_key="prompt", task_id=self.task_id)["steps"]:
                if int(step["turn"]) not in seen:  # steps the poller had not seen yet
                    self._emit_step_updates(step)
        kind, sentence = outcome(ep, self.start_game)
        result = {
            "id": self.task_id,
            "prompt": self.prompt,
            "start": self.start_game,
            "start_title": buggy_starts().get(self.start_game, ""),
            "model": MODELS[self.model_name],
            "finished_at": time.strftime("%Y-%m-%d %H:%M"),
            "kind": kind,
            "verdict": sentence,
            "steps": ep["steps"],
            "minutes": ep["minutes"],
            "files": ep["files"],
            "failed_tests": ep["failed_tests"],
            "message": ep["final_message"],
            "folder": str(run_dir),
        }
        (run_dir / RESULT_FILE).write_text(
            json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        self.emit({"type": "prompt_result", "result": result})
        self.emit(
            {
                "type": "session_end",
                "mode": "prompt",
                "task_id": self.task_id,
                "kind": kind,
                "verdict": sentence,
                "n_steps": ep["steps"],
                "editor_kept_open": False,
            }
        )
