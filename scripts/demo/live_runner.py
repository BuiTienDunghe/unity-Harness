"""Mode 2: Live Qwen3.5-4B run with visible Unity Editor GUI, streaming to the demo Web UI.

Streams real-time 7-stage pipeline status, step thinking/tool cards, live code/asset
diffs (`code_change`), and live PlayMode test flips (`test_matrix`) while Qwen runs!
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable

import yaml

from frognano.config import UnityConfig
from frognano.harness.leaf_unity.toolbox import UnityToolbox
from frognano.unity.session import UnitySession
from scripts.demo.replay_runner import (
    SNAPSHOT_DIR,
    _apply_edit_to_workspace,
    _apply_write_to_workspace,
    _local_mcp_package_url,
    _visible_failing_test_names,
    build_before_after_changes,
    extract_step_changes,
    succeeded_in_run,
)
from scripts.demo.snapshot import (
    capture_unity_camera_fallback,
    clear_clip_target,
    extract_focus_from_pretest,
    format_game_caption,
    install_game_capture_hook,
    read_all_clip_manifests,
    set_clip_target,
)
from scripts.demo.trajectory_loader import (
    DEFAULT_EX_ROOT,
    REPO_ROOT,
    load_task_cross_arm_summary,
    load_task_expected,
    parse_trajectory,
    parse_visible_test_states,
)

logger = logging.getLogger(__name__)
EmitFn = Callable[[dict[str, Any]], None]
LIVE_OUT_ROOT = DEFAULT_EX_ROOT / "live"


def _kill_tree(proc: subprocess.Popen[str]) -> None:
    """Stop run_matrix and everything it started (Unity Editor, MCP bridge, docker CLI)."""
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
        else:
            proc.terminate()
    except OSError:
        pass


def _clean_local_env(base_env: dict[str, str], gpu_pause_c: int) -> dict[str, str]:
    # Keep outbound proxy for uvx/PyPI, but bypass proxy for localhost Ollama (11434).
    env = dict(base_env)
    existing_no_proxy = env.get("NO_PROXY") or env.get("no_proxy") or ""
    bypass = ",".join(
        dict.fromkeys(
            p.strip()
            for p in f"{existing_no_proxy},localhost,127.0.0.1,::1".split(",")
            if p.strip()
        )
    )
    env.update(
        {
            "PYTHONPATH": str(REPO_ROOT),
            "OPENAI_API_KEY": base_env.get("OPENAI_API_KEY", "ollama"),
            "PYTHONIOENCODING": "utf-8",
            "NO_PROXY": bypass,
            "no_proxy": bypass,
            "FROGNANO_GPU_TEMP_PAUSE_C": str(gpu_pause_c),
            "FROGNANO_UNITY_WORKSPACES": r"C:\Users\dungbt06\uw\d",
            "FROGNANO_UNITY_PORTS": "6600-6620",
        }
    )
    return env


class LiveAgentRunner:
    """Launches a real single-task v5 Qwen3.5-4B episode with GUI Editor enabled."""

    def __init__(
        self,
        *,
        task_id: str,
        model_name: str = "qwen3.5-4b",
        gpu_pause_c: int = 75,
        record_video: bool = True,
        ex_root: Path = DEFAULT_EX_ROOT,
        emit: EmitFn,
    ) -> None:
        self.task_id = task_id
        self.model_name = model_name
        self.gpu_pause_c = int(gpu_pause_c)
        self.record_video = bool(record_video)
        self.ex_root = ex_root
        self.emit = emit
        self._stop = threading.Event()
        self._proc: subprocess.Popen[str] | None = None

    def stop(self) -> None:
        self._stop.set()
        if self._proc is not None and self._proc.poll() is None:
            _kill_tree(self._proc)

    def _pipe(self, stage: str, detail: str) -> None:
        self.emit({"type": "pipeline", "stage": stage, "detail": detail})

    def _emit_step_updates(self, step: dict[str, Any]) -> None:
        changes = extract_step_changes(step)
        if changes:
            self._pipe("patch", f"Bước {step['turn']}: {self.model_name} vừa sửa {changes[0]['file']}")
        elif any(tc["name"] == "run_tests" for tc in step["tool_calls"]):
            self._pipe("verify", f"Bước {step['turn']}: {self.model_name} đang chạy PlayMode kiểm tra lại…")
        else:
            self._pipe("llm", f"Bước {step['turn']}: {self.model_name} đang phân tích…")

        self.emit({"type": "step", "step": step, "live_actions": ["live"]})
        for ch in changes:
            self.emit({"type": "code_change", "change": ch, "applied_live": ch.get("succeeded", True)})
        for tc in step["tool_calls"]:
            if tc["name"] == "run_tests":
                tm = parse_visible_test_states(tc.get("observation") or "")
                if tm:
                    self.emit({"type": "test_matrix", "phase": "after", **tm})

    def _poll_partial(self, out_dir: Path, emitted_turns: set[int], pretest_sent: list[bool]) -> None:
        while not self._stop.is_set():
            if self._proc is not None and self._proc.poll() is not None:
                return
            partials = list(out_dir.rglob("trajectory_seed-*.partial.json"))
            if partials:
                try:
                    ep = parse_trajectory(partials[0], arm_key="q-v5", task_id=self.task_id)
                    if ep["has_pretest"] and not pretest_sent[0]:
                        pretest_sent[0] = True
                        self._pipe("diagnose", "Pretest xong — F4 & Consistency đã gửi bằng chứng cho model…")
                        self.emit(
                            {
                                "type": "pretest",
                                "text": ep["pretest_text"],
                                "counts": ep["pretest_counts"],
                                "badges": ep["pretest_badges"],
                            }
                        )
                        tm = parse_visible_test_states(ep["pretest_text"])
                        if tm:
                            self.emit({"type": "test_matrix", "phase": "before", **tm})
                        self.emit(
                            {
                                "type": "act",
                                "act": 2,
                                "title": f"Hồi 2: {self.model_name} đang suy luận & sửa trực tiếp…",
                                "status": "running",
                            }
                        )
                        self._pipe("llm", f"{self.model_name} đang suy luận bước tiếp theo…")
                    for step in ep["steps"]:
                        t = int(step["turn"])
                        if t not in emitted_turns:
                            emitted_turns.add(t)
                            self._emit_step_updates(step)
                except Exception:  # noqa: BLE001 - file may be mid-write
                    pass
            time.sleep(1.5)

    def _record_live_video_clips(self, ep: dict[str, Any]) -> None:
        """Record pure in-game Before/After video clips from the freshly completed Live run."""
        if self._stop.is_set():
            return
        target_tests = _visible_failing_test_names(ep.get("pretest_text") or "")
        focus_block, focus_object = extract_focus_from_pretest(ep.get("pretest_text") or "")
        short_labels = [t.rsplit(".", 1)[-1] for t in target_tests]
        video_tests_csv = ",".join(short_labels[:2])
        run_tag = f"live-{self.task_id}-{int(time.time())}"

        self._pipe("verify", "Đang quay Video TRƯỚC ↔ SAU trong game từ bản vá vừa chạy Live…")
        warm_seed = Path(r"C:\Users\dungbt06\uw\s\_seed-{project}")
        local_pkg = _local_mcp_package_url(warm_seed)
        cfg = UnityConfig(
            enabled=True,
            gui=True,
            workspace_root=Path(r"C:\Users\dungbt06\uw\d"),
            library_seed=warm_seed if warm_seed.parent.is_dir() else None,
            package_url=local_pkg or UnityConfig().package_url,
            open_scene="Assets/Scenes/Play.unity",
            keep_workspace=False,
            start_timeout_sec=300,
            tool_timeout_sec=120,
            test_timeout_sec=300,
            feedback="F4",
        )
        task_dict = {
            "instance_id": self.task_id,
            "tests_dir": str(REPO_ROOT / "tasks" / "redrunner" / self.task_id / "tests"),
            "repo_path": "/app",
        }
        session: UnitySession | None = None
        try:
            session = UnitySession(task_dict, cfg, f"lv{int(time.time()) % 100000}")
            session.start()
            toolbox = UnityToolbox(
                session,
                open_scene=cfg.open_scene,
                tool_timeout_sec=cfg.tool_timeout_sec,
                test_timeout_sec=cfg.test_timeout_sec,
                feedback="F4",
            )
            session.call("manage_scene", {"action": "load", "path": "Assets/Scenes/Play.unity"}, timeout=120.0)
            if install_game_capture_hook(session.workspace):
                session.call(
                    "refresh_unity",
                    {"mode": "force", "scope": "scripts", "compile": "request", "wait_for_ready": True},
                    timeout=120.0,
                )

            test_args: dict[str, Any] = {"mode": "PlayMode"}
            if target_tests:
                test_args["test_names"] = target_tests

            # 1. BEFORE video
            before_id = f"{run_tag}-before"
            before_dir = SNAPSHOT_DIR / before_id
            set_clip_target(session.workspace, before_dir, focus_block, focus_object, video_tests_csv)
            toolbox.execute("run_tests", test_args)
            clear_clip_target(session.workspace)
            before_scenes = read_all_clip_manifests(before_dir, short_labels)
            if not before_scenes:
                fb = capture_unity_camera_fallback(session, before_dir)
                if fb is not None:
                    before_scenes = [("", fb)]
            for sname, manifest in before_scenes:
                burl = f"/api/clip/{before_id}/{sname}" if sname else f"/api/clip/{before_id}"
                self.emit(
                    {
                        "type": "video_clip",
                        "phase": "before",
                        "scene_id": sname or manifest.get("test") or "scene",
                        "clip_id": before_id,
                        "base_url": burl,
                        "manifest": manifest,
                        "caption": format_game_caption("before", manifest),
                    }
                )

            if self._stop.is_set():
                return

            # 2. Apply ONLY succeeded mutating calls from the live trajectory
            mutated_disk = False
            for step in ep.get("steps") or []:
                for tc in step.get("tool_calls") or []:
                    fn = tc["name"]
                    if not succeeded_in_run(fn, tc.get("observation") or ""):
                        continue
                    args = tc["arguments"] if isinstance(tc["arguments"], dict) else {}
                    if fn == "Edit":
                        ok, _ = _apply_edit_to_workspace(session.workspace, args)
                        mutated_disk = mutated_disk or ok
                    elif fn == "Write":
                        ok, _ = _apply_write_to_workspace(session.workspace, args)
                        mutated_disk = mutated_disk or ok
                    elif fn in ("manage_prefabs", "manage_components"):
                        toolbox.execute(fn, args)
            if mutated_disk:
                toolbox.mark_dirty()
                session.call(
                    "refresh_unity",
                    {"mode": "force", "scope": "all", "compile": "request", "wait_for_ready": True},
                    timeout=120.0,
                )

            # 3. AFTER video
            after_id = f"{run_tag}-after"
            after_dir = SNAPSHOT_DIR / after_id
            set_clip_target(session.workspace, after_dir, focus_block, focus_object, video_tests_csv)
            toolbox.execute("run_tests", test_args)
            clear_clip_target(session.workspace)
            after_scenes = read_all_clip_manifests(after_dir, short_labels)
            if not after_scenes:
                fb = capture_unity_camera_fallback(session, after_dir)
                if fb is not None:
                    after_scenes = [("", fb)]
            for sname, manifest in after_scenes:
                burl = f"/api/clip/{after_id}/{sname}" if sname else f"/api/clip/{after_id}"
                self.emit(
                    {
                        "type": "video_clip",
                        "phase": "after",
                        "scene_id": sname or manifest.get("test") or "scene",
                        "clip_id": after_id,
                        "base_url": burl,
                        "manifest": manifest,
                        "caption": format_game_caption("after", manifest),
                    }
                )
        except Exception:  # noqa: BLE001 - video recording is strictly best-effort
            logger.warning("Live video capture skipped", exc_info=True)
        finally:
            if session is not None:
                try:
                    session.close()
                except Exception:  # noqa: BLE001
                    pass

    def run(self) -> None:
        base_cfg_path = REPO_ROOT / "configs" / "v5-full.yaml"
        if not base_cfg_path.is_file():
            self.emit({"type": "error", "message": f"Không tìm thấy config: {base_cfg_path}"})
            return

        self.emit(
            {
                "type": "session_start",
                "mode": "live",
                "badge": f"LIVE {self.model_name.upper()} RUN",
                "dry_run": False,
                "task_id": self.task_id,
                "arm_key": "live-v5",
                "arm_label": f"Live {self.model_name} (v5 + GUI Editor)",
                "scope": "live run",
                "n_steps": None,
                "reward": None,
                "clean": None,
                "target_tests": [],
                "expected": load_task_expected(self.task_id),
                "cross_arm": load_task_cross_arm_summary(self.task_id, ex_root=self.ex_root),
            }
        )
        self.emit(
            {
                "type": "act",
                "act": 1,
                "title": f"Hồi 1: Mở Unity GUI & chạy Pretest ({self.task_id}, GPU hold {self.gpu_pause_c} °C)",
                "status": "running",
            }
        )
        self._pipe("unity", "Đang mở Unity Editor GUI (dùng lại cache Library) & kết nối MCP…")

        # Kept after the run (the live trajectory is evidence) and short, because
        # keep_assets copies Assets/ under it and Windows paths stop at 260 chars.
        tmp_path = LIVE_OUT_ROOT / f"{self.task_id.replace('rr-test-', '')}-{time.strftime('%m%d-%H%M%S')}"
        tmp_path.mkdir(parents=True, exist_ok=True)
        self.emit({"type": "status", "message": f"Kết quả live lưu ở {tmp_path}"})
        cfg = yaml.safe_load(base_cfg_path.read_text(encoding="utf-8"))
        cfg["task_ids"] = [self.task_id]
        cfg["seeds_per_task"] = 1
        cfg["max_workers"] = 1
        unity_cfg = cfg.setdefault("unity", {})
        unity_cfg["gui"] = True
        warm_seed = Path(r"C:\Users\dungbt06\uw\s\_seed-{project}")
        if warm_seed.parent.is_dir():
            unity_cfg["library_seed"] = str(warm_seed)
        local_pkg = _local_mcp_package_url(warm_seed)
        if local_pkg:
            unity_cfg["package_url"] = local_pkg
        cfg.setdefault("model", {})["gpu_temp_pause_c"] = self.gpu_pause_c
        live_cfg_path = tmp_path / "live-demo.yaml"
        live_cfg_path.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")

        out_dir = tmp_path / "out"
        env = _clean_local_env(dict(os.environ), self.gpu_pause_c)
        cmd = [
            sys.executable,
            str(REPO_ROOT / "scripts" / "run_matrix.py"),
            "--config",
            str(live_cfg_path),
            "--out",
            str(out_dir),
            "--models",
            self.model_name,
            "--conditions",
            "F4",
            "--loop-arm",
            "rescue",
            "--tasks-dir",
            str(REPO_ROOT / "tasks" / "redrunner"),
        ]

        emitted_turns: set[int] = set()
        pretest_sent = [False]
        try:
            self._proc = subprocess.Popen(
                cmd,
                cwd=str(REPO_ROOT),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            poller = threading.Thread(
                target=self._poll_partial,
                args=(out_dir, emitted_turns, pretest_sent),
                daemon=True,
            )
            poller.start()

            assert self._proc.stdout is not None
            for line in self._proc.stdout:
                if self._stop.is_set():
                    break
                clean_line = line.rstrip()
                if clean_line:
                    self.emit({"type": "live_log", "line": clean_line})
            rc = self._proc.wait(timeout=60)
            poller.join(timeout=3)

            trajs = [
                p
                for p in out_dir.rglob("trajectory_seed-*.json")
                if not p.name.endswith(".partial.json")
            ]
            if trajs:
                arm_tag = "f-v5" if "frognano" in self.model_name.lower() else "q-v5"
                ep = parse_trajectory(trajs[0], arm_key=arm_tag, task_id=self.task_id)
                if ep["has_pretest"] and not pretest_sent[0]:
                    self.emit(
                        {
                            "type": "pretest",
                            "text": ep["pretest_text"],
                            "counts": ep["pretest_counts"],
                            "badges": ep["pretest_badges"],
                        }
                    )
                    tm = parse_visible_test_states(ep["pretest_text"])
                    if tm:
                        self.emit({"type": "test_matrix", "phase": "before", **tm})
                for step in ep["steps"]:
                    if int(step["turn"]) not in emitted_turns:
                        emitted_turns.add(int(step["turn"]))
                        self._emit_step_updates(step)
                if self.record_video and not self._stop.is_set() and build_before_after_changes(ep):
                    self._record_live_video_clips(ep)
                self._pipe(
                    "done",
                    f"Hoàn tất chấm ẩn: {'GIẢI SẠCH' if ep['clean'] else ('GIẢI (CÓ HỒI QUY)' if ep['reward'] == 1.0 else 'TRƯỢT')} ({ep['n_steps']} bước).",
                )
                self.emit(
                    {
                        "type": "before_after",
                        "task_id": self.task_id,
                        "changes": build_before_after_changes(ep),
                        "before_summary": ep.get("pretest_text") or "Trạng thái trước khi sửa",
                        "after_summary": (
                            f"Kết quả chấm thật: {'GIẢI SẠCH (PASS)' if ep['clean'] else ('GIẢI (CÓ HỒI QUY)' if ep['reward'] == 1.0 else 'TRƯỢT')} "
                            f"sau {ep['n_steps']} bước."
                        ),
                        "reward": ep["reward"],
                        "clean": ep["clean"],
                    }
                )
                self.emit(
                    {
                        "type": "session_end",
                        "mode": "live",
                        "task_id": self.task_id,
                        "reward": ep["reward"],
                        "clean": ep["clean"],
                        "n_steps": ep["n_steps"],
                        "exit_reason": ep["exit_reason"],
                        "editor_kept_open": False,
                    }
                )
            else:
                self.emit(
                    {
                        "type": "error",
                        "message": f"Live run kết thúc (exit={rc}) nhưng chưa có trajectory.",
                    }
                )
        except Exception as exc:  # noqa: BLE001
            logger.exception("Live run error")
            self.emit({"type": "error", "message": f"Lỗi khi chạy live: {exc}"})
