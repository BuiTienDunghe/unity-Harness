"""Mode 1: Guided Replay of a verified trajectory inside a visible Unity Editor GUI.

Emits real-time events for:
  - 7-stage live pipeline flow (unity -> pretest -> diagnose -> llm -> patch -> verify -> done)
  - Real-time code/asset diffs (`code_change`) on every mutating tool call
  - Real-time PlayMode test checklist (`test_matrix`) flipping RED -> GREEN
  - Best-effort Unity Editor GUI window screenshots (`snapshot`: before / after)
  - Full Before/After summary (`before_after`) + keeps Unity Editor open for inspection
"""

from __future__ import annotations

import logging
import re
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable

from frognano.config import UnityConfig
from frognano.harness.leaf_unity.toolbox import UnityToolbox
from frognano.unity.session import UnitySession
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
    DEFAULT_TASKS_DIR,
    load_episode,
    load_task_cross_arm_summary,
    load_task_expected,
    parse_visible_test_states,
)

logger = logging.getLogger(__name__)

EmitFn = Callable[[dict[str, Any]], None]

_UNITY_MUTATING_TOOLS = frozenset({"manage_prefabs", "manage_components"})
_VISIBLE_TEST_NS = "RedRunner.Tests.Visible.VisibleKeypointTests"
SNAPSHOT_DIR = Path(tempfile.gettempdir()) / "unity-evoharness-demo-snapshots"


_HARNESS_NOTE_RE = re.compile(r"[ \t]*(?://|#)[ \t]*\[harness\][^\r\n]*")
# Same test as the exam analysis (phase0/runs/exam-configs/analyze_exam.py).
_TOOL_ERROR_RE = re.compile(r"^\s*(\w*Error\b|ERROR\b|Error\b)")


def succeeded_in_run(name: str, observation: str) -> bool:
    """Whether a recorded mutating call changed the project in the original run.

    The replay re-applies only those, so the Editor ends in the state the graded
    run ended in: an Edit the run refused (old_string not found, several matches,
    the v5 edit guard) must not land here through a more lenient matcher.
    """
    text = observation or ""
    first = text.lstrip().split("\n", 1)[0]
    if name == "Edit":
        return first.startswith("Edited ")
    if _TOOL_ERROR_RE.match(text) or "validation error" in first:
        return False
    return True


def last_full_test_counts(ep: dict[str, Any]) -> dict[str, int] | None:
    """Counts of the last run_tests in the episode that ran the whole visible suite."""
    counts = None
    for step in ep.get("steps") or []:
        for tc in step.get("tool_calls") or []:
            args = tc.get("arguments") if isinstance(tc.get("arguments"), dict) else {}
            if tc.get("name") == "run_tests" and not args.get("test_names"):
                m = re.search(r"PlayMode tests:\s*(\d+)/(\d+)\s*passed", tc.get("observation") or "")
                if m:
                    counts = {"passed": int(m.group(1)), "total": int(m.group(2))}
    return counts


def _strip_harness_notes(s: str) -> str:
    return _HARNESS_NOTE_RE.sub("", s)


def _replace_indentation_tolerant(
    text: str, old_str: str, new_str: str, replace_all: bool
) -> tuple[bool, str]:
    """Match old_str ignoring leading indentation & CRLF differences (matching FrogNano R5 Edit)."""
    eol = "\r\n" if "\r\n" in text else "\n"
    src_lines = text.splitlines()
    old_lines = old_str.splitlines()
    if not old_lines:
        return False, text
    old_stripped = [ln.strip() for ln in old_lines]
    n = len(old_stripped)
    matches: list[int] = []
    for i in range(len(src_lines) - n + 1):
        if all(src_lines[i + j].strip() == old_stripped[j] for j in range(n)):
            matches.append(i)
    if not matches:
        return False, text

    targets = matches if replace_all else [matches[0]]
    new_lines_raw = new_str.splitlines()
    out_lines = list(src_lines)
    for idx in reversed(targets):
        orig_indent = re.match(r"^[ \t]*", out_lines[idx]).group(0)
        old_indent = re.match(r"^[ \t]*", old_lines[0]).group(0)
        adjusted: list[str] = []
        for nl in new_lines_raw:
            if old_indent and nl.startswith(old_indent):
                adjusted.append(orig_indent + nl[len(old_indent):])
            elif not old_indent and nl.strip():
                adjusted.append(orig_indent + nl)
            else:
                adjusted.append(nl)
        out_lines[idx : idx + n] = adjusted

    trailing = eol if text.endswith(("\n", "\r")) else ""
    return True, eol.join(out_lines) + trailing


def _apply_edit_to_workspace(workspace: Path, args: dict[str, Any]) -> tuple[bool, str]:
    rel = str(args.get("file_path") or "").lstrip("/")
    if rel.startswith("app/"):
        rel = rel[4:]
    target = (workspace / rel).resolve()
    try:
        target.relative_to(workspace.resolve())
    except ValueError:
        return False, f"Refused path outside workspace: {rel}"
    if not target.is_file():
        return False, f"File not found in workspace: {rel}"
    old_str = str(args.get("old_string") or "")
    new_str = str(args.get("new_string") or "")
    replace_all = bool(args.get("replace_all", False))
    text = target.read_text(encoding="utf-8", errors="replace")

    for candidate in (old_str, _strip_harness_notes(old_str)):
        if candidate and candidate in text:
            updated = text.replace(candidate, new_str) if replace_all else text.replace(candidate, new_str, 1)
            target.write_text(updated, encoding="utf-8", newline="")
            return True, f"Applied real Edit to {rel}"

    for candidate in (old_str, _strip_harness_notes(old_str)):
        if candidate:
            ok, updated = _replace_indentation_tolerant(text, candidate, new_str, replace_all)
            if ok:
                target.write_text(updated, encoding="utf-8", newline="")
                return True, f"Applied real Edit (whitespace-tolerant) to {rel}"

    return False, f"old_string not found in {rel}"


def _apply_write_to_workspace(workspace: Path, args: dict[str, Any]) -> tuple[bool, str]:
    rel = str(args.get("file_path") or "").lstrip("/")
    if rel.startswith("app/"):
        rel = rel[4:]
    target = (workspace / rel).resolve()
    try:
        target.relative_to(workspace.resolve())
    except ValueError:
        return False, f"Refused path outside workspace: {rel}"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(str(args.get("content") or ""), encoding="utf-8", newline="")
    return True, f"Applied real Write to {rel}"


_VISUAL_TEST_PRIORITY = (
    "Jump_ReachesDesignHeight",
    "Chests_DropCoins",
    "Hazards_KillOnContact",
    "Coins_CollectedOnce",
    "ChestCoins_CanBeCollected",
    "Run_StartsAtRunSpeedAndAccelerates",
    "Fall_BelowLevelKills",
    "Jump_OnlyFromGround",
    "Death_OpensEndScreenAfterDelay",
)


def _visible_failing_test_names(pretest_text: str) -> list[str]:
    """Extract full Namespace.Class.Method names of failing visible tests, ordered by visual clarity."""
    if not pretest_text:
        return []
    names: list[str] = []
    for line in pretest_text.splitlines():
        s = line.strip()
        if not s.startswith("- ") or ":" not in s:
            continue
        head = s[2:].split(":", 1)[0].strip()
        for part in head.split(","):
            m = part.strip()
            if m and m.replace("_", "").isalnum():
                full = f"{_VISIBLE_TEST_NS}.{m}" if "." not in m else m
                if full not in names:
                    names.append(full)
    # Sort so the most visually clear gameplay test comes first (used for video recording)
    def _rank(full: str) -> tuple[int, str]:
        short = full.rsplit(".", 1)[-1]
        try:
            return (_VISUAL_TEST_PRIORITY.index(short), short)
        except ValueError:
            return (len(_VISUAL_TEST_PRIORITY), short)

    names.sort(key=_rank)
    return names[:2]


def _target_test_names(expected: dict[str, Any]) -> list[str]:
    targets = expected.get("target_tests") or []
    if not targets or targets == ["*"]:
        return []
    names: list[str] = []
    for t in targets:
        base = str(t).split("(")[0].strip()
        if base and base not in names:
            names.append(base)
    return names


def extract_step_changes(step: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract structured Before/After code & asset changes from a single step."""
    changes: list[dict[str, Any]] = []
    for tc in step.get("tool_calls") or []:
        fn = tc.get("name")
        args = tc.get("arguments") if isinstance(tc.get("arguments"), dict) else {}
        ok = succeeded_in_run(str(fn), str(tc.get("observation") or ""))
        if fn == "Edit":
            changes.append(
                {
                    "turn": step.get("turn"),
                    "tool": "Edit",
                    "file": str(args.get("file_path") or ""),
                    "before": str(args.get("old_string") or ""),
                    "after": str(args.get("new_string") or ""),
                    "diff": str(tc.get("diff") or ""),
                    "succeeded": ok,
                }
            )
        elif fn == "Write":
            changes.append(
                {
                    "turn": step.get("turn"),
                    "tool": "Write",
                    "file": str(args.get("file_path") or ""),
                    "before": "(File cũ / ghi mới)",
                    "after": str(args.get("content") or "")[:1200],
                    "diff": "",
                    "succeeded": ok,
                }
            )
        elif fn in _UNITY_MUTATING_TOOLS:
            changes.append(
                {
                    "turn": step.get("turn"),
                    "tool": fn,
                    "file": str(args.get("prefab_path") or args.get("target") or "Play.unity (Scene)"),
                    "before": f"Unity MCP ({args.get('action', '')})",
                    "after": str(args),
                    "diff": "",
                    "succeeded": ok,
                }
            )
    return changes


def build_before_after_changes(ep: dict[str, Any]) -> list[dict[str, Any]]:
    changes: list[dict[str, Any]] = []
    for step in ep.get("steps") or []:
        changes.extend(extract_step_changes(step))
    return changes


def _recorded_after_summary(ep: dict[str, Any]) -> str:
    """After-state text from the log only: the last full visible run and the hidden grade."""
    counts = last_full_test_counts(ep)
    visible = (
        f"test nhìn thấy (lần chạy đủ cuối trong log): {counts['passed']}/{counts['total']} qua"
        if counts
        else "không có lần chạy đủ test nhìn thấy trong log"
    )
    graded = (
        "chấm ẩn: GIẢI SẠCH"
        if ep.get("clean")
        else ("chấm ẩn: GIẢI (CÓ HỒI QUY)" if ep.get("reward") == 1.0 else "chấm ẩn: TRƯỢT")
    )
    return f"Theo log: {visible}; {graded}; {ep.get('n_steps')} bước."


def _local_mcp_package_url(library_seed: Path) -> str | None:
    """Prefer the already-cached MCP package on disk so GUI startup never hits GitHub TLS."""
    seed_dir = Path(str(library_seed).replace("{project}", "redrunner"))
    cache = seed_dir / "PackageCache"
    if not cache.is_dir():
        return None
    for entry in sorted(cache.glob("com.coplaydev.unity-mcp@*")):
        if (entry / "package.json").is_file():
            return f"file:{entry.resolve().as_posix()}"
    return None


class GuidedReplayRunner:
    """Runs a 3-act replay in a background thread, emitting JSON events via `emit`."""

    def __init__(
        self,
        *,
        task_id: str,
        arm_key: str = "q-v5",
        dry_run: bool = True,
        step_delay: float = 1.8,
        keep_open_sec: float = 300.0,
        ex_root: Path = DEFAULT_EX_ROOT,
        tasks_dir: Path = DEFAULT_TASKS_DIR,
        workspace_root: Path = Path(r"C:\Users\dungbt06\uw\d"),
        library_seed: Path = Path(r"C:\Users\dungbt06\uw\s\_seed-{project}"),
        emit: EmitFn,
    ) -> None:
        self.task_id = task_id
        self.arm_key = arm_key
        self.dry_run = dry_run
        self.step_delay = max(0.1, float(step_delay))
        self.keep_open_sec = max(0.0, float(keep_open_sec))
        self.ex_root = ex_root
        self.tasks_dir = tasks_dir
        self.workspace_root = workspace_root
        self.library_seed = library_seed
        self.emit = emit
        self._stop = threading.Event()
        self._pause = threading.Event()

    def stop(self) -> None:
        self._stop.set()
        self._pause.clear()

    def set_paused(self, paused: bool) -> None:
        if paused:
            self._pause.set()
        else:
            self._pause.clear()

    def _wait_step(self, seconds: float) -> bool:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if self._stop.is_set():
                return False
            while self._pause.is_set() and not self._stop.is_set():
                time.sleep(0.15)
            time.sleep(0.1)
        return not self._stop.is_set()

    def _pipe(self, stage: str, detail: str) -> None:
        self.emit({"type": "pipeline", "stage": stage, "detail": detail})

    def run(self) -> None:
        ep = load_episode(self.arm_key, self.task_id, ex_root=self.ex_root)
        if ep is None:
            self.emit(
                {
                    "type": "error",
                    "message": f"Trajectory not found for {self.arm_key} / {self.task_id}",
                }
            )
            return

        expected = load_task_expected(self.task_id, tasks_dir=self.tasks_dir)
        target_tests = _visible_failing_test_names(ep.get("pretest_text") or "")
        focus_block, focus_object = extract_focus_from_pretest(ep.get("pretest_text") or "")
        short_test_labels = [t.rsplit(".", 1)[-1] for t in target_tests]
        video_tests_csv = ",".join(short_test_labels[:3])
        badge = f"REPLAY OF VERIFIED RUN ({self.arm_key.upper()})"
        run_tag = f"{self.task_id}-{int(time.time())}"

        self.emit(
            {
                "type": "session_start",
                "mode": "replay",
                "badge": badge,
                "dry_run": self.dry_run,
                "task_id": self.task_id,
                "arm_key": self.arm_key,
                "arm_label": ep["arm_label"],
                "scope": ep["scope"],
                "n_steps": ep["n_steps"],
                "reward": ep["reward"],
                "clean": ep["clean"],
                "target_tests": target_tests,
                "expected": expected,
                "cross_arm": load_task_cross_arm_summary(self.task_id, ex_root=self.ex_root),
            }
        )

        session: UnitySession | None = None
        toolbox: UnityToolbox | None = None

        try:
            # --- ACT 1: Reproduce bug ---
            self.emit(
                {
                    "type": "act",
                    "act": 1,
                    "title": "Hồi 1: Tái hiện lỗi trong Game (PlayMode Test ĐỎ)",
                    "status": "running",
                }
            )

            act1_obs = ""
            if not self.dry_run:
                self._pipe("unity", "Đang mở Unity Editor GUI & kết nối cầu nối MCP…")
                task_dir = self.tasks_dir / self.task_id
                task_dict = {
                    "instance_id": self.task_id,
                    "tests_dir": str(task_dir / "tests"),
                    "repo_path": "/app",
                }
                local_pkg = _local_mcp_package_url(self.library_seed)
                cfg = UnityConfig(
                    enabled=True,
                    gui=True,
                    workspace_root=self.workspace_root,
                    library_seed=self.library_seed if self.library_seed.parent.exists() else None,
                    package_url=local_pkg or UnityConfig().package_url,
                    open_scene="Assets/Scenes/Play.unity",
                    keep_workspace=False,
                    start_timeout_sec=300,
                    tool_timeout_sec=120,
                    test_timeout_sec=300,
                    feedback="F4",
                )
                session = UnitySession(task_dict, cfg, f"d{int(time.time()) % 100000}")
                session.start()
                toolbox = UnityToolbox(
                    session,
                    open_scene=cfg.open_scene,
                    tool_timeout_sec=cfg.tool_timeout_sec,
                    test_timeout_sec=cfg.test_timeout_sec,
                    feedback="F4",
                )
                session.call(
                    "manage_scene",
                    {"action": "load", "path": "Assets/Scenes/Play.unity"},
                    timeout=cfg.tool_timeout_sec,
                )
                # Install demo-only pure-Unity Camera RenderTexture video recorder (never captures desktop)
                if install_game_capture_hook(session.workspace):
                    self._pipe("unity", "Cài Camera Video Recorder để quay trực tiếp trong game RedRunner…")
                    session.call(
                        "refresh_unity",
                        {
                            "mode": "force",
                            "scope": "scripts",
                            "compile": "request",
                            "wait_for_ready": True,
                        },
                        timeout=120.0,
                    )
                self._pipe(
                    "pretest",
                    f"Chạy PlayMode test đích ({', '.join(short_test_labels) or '14 visible'}) & quay video lỗi ĐỎ…",
                )
                before_clip_id = f"{run_tag}-before"
                before_dir = SNAPSHOT_DIR / before_clip_id
                set_clip_target(session.workspace, before_dir, focus_block, focus_object, video_tests_csv)
                test_args: dict[str, Any] = {"mode": "PlayMode"}
                if target_tests:
                    test_args["test_names"] = target_tests
                act1_obs = toolbox.execute("run_tests", test_args)
                clear_clip_target(session.workspace)
                self.emit(
                    {
                        "type": "live_test",
                        "act": 1,
                        "test_names": target_tests,
                        "observation": act1_obs,
                    }
                )
                # Pure in-game RedRunner video clip(s) — 1 clean continuous clip per scene
                before_scenes = read_all_clip_manifests(before_dir, short_test_labels)
                if not before_scenes:
                    fb = capture_unity_camera_fallback(session, before_dir)
                    if fb is not None:
                        before_scenes = [("", fb)]
                for scene_name, manifest in before_scenes:
                    base_url = f"/api/clip/{before_clip_id}/{scene_name}" if scene_name else f"/api/clip/{before_clip_id}"
                    self.emit(
                        {
                            "type": "video_clip",
                            "phase": "before",
                            "scene_id": scene_name or manifest.get("test") or "scene",
                            "clip_id": before_clip_id,
                            "base_url": base_url,
                            "manifest": manifest,
                            "caption": format_game_caption("before", manifest),
                        }
                    )
            else:
                self._pipe("pretest", "Đọc kết quả Pretest từ log đã kiểm chứng…")

            if ep["has_pretest"]:
                self._pipe("diagnose", "Chạy đồ thị Code–Asset (F4) & Kiểm tra nhất quán (v4/v5)…")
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

            if not self._wait_step(self.step_delay):
                return

            # --- ACT 2: Replay recorded agent turns ---
            self.emit(
                {
                    "type": "act",
                    "act": 2,
                    "title": f"Hồi 2: Agent suy luận & sửa Code/Asset ({ep['n_steps']} bước)",
                    "status": "running",
                }
            )

            for step in ep["steps"]:
                if self._stop.is_set():
                    return

                self._pipe("llm", f"Bước {step['turn']}/{ep['n_steps']}: Model đọc bằng chứng & suy luận…")
                step_changes = extract_step_changes(step)
                live_actions: list[str] = []

                if not self.dry_run and session is not None and toolbox is not None:
                    mutated_disk = False
                    for tc in step["tool_calls"]:
                        fn = tc["name"]
                        args = tc["arguments"] if isinstance(tc["arguments"], dict) else {}
                        if fn in ("Edit", "Write", *_UNITY_MUTATING_TOOLS) and not succeeded_in_run(
                            fn, tc.get("observation") or ""
                        ):
                            live_actions.append(
                                f"{fn}: bỏ qua — lời gọi này đã lỗi trong lượt chạy gốc, không thay đổi project"
                            )
                            continue
                        if fn == "Edit":
                            self._pipe("patch", f"Đang áp dụng Edit thật vào {args.get('file_path', '')}…")
                            ok, msg = _apply_edit_to_workspace(session.workspace, args)
                            live_actions.append(msg)
                            if ok:
                                mutated_disk = True
                        elif fn == "Write":
                            self._pipe("patch", f"Đang ghi file thật {args.get('file_path', '')}…")
                            ok, msg = _apply_write_to_workspace(session.workspace, args)
                            live_actions.append(msg)
                            if ok:
                                mutated_disk = True
                        elif fn in _UNITY_MUTATING_TOOLS:
                            self._pipe("patch", f"Đang gọi {fn} thật trên Unity Editor…")
                            obs = toolbox.execute(fn, args)
                            live_actions.append(f"{fn}: {obs[:160]}")
                        elif fn == "run_tests":
                            self._pipe("verify", "Kiểm thử PlayMode (hiển thị kết quả log giữa episode)…")
                            live_actions.append("run_tests (giữa episode): hiển thị kết quả từ log để giữ nhịp nhanh")
                    if mutated_disk:
                        toolbox.mark_dirty()
                        session.call(
                            "refresh_unity",
                            {
                                "mode": "force",
                                "scope": "all",
                                "compile": "request",
                                "wait_for_ready": True,
                            },
                            timeout=120.0,
                        )
                        live_actions.append("refresh_unity: đã đồng bộ & biên dịch lại trong Editor GUI")
                else:
                    if step_changes:
                        self._pipe("patch", f"Bước {step['turn']}: Sửa {step_changes[0]['file']}…")
                    elif any(tc["name"] == "run_tests" for tc in step["tool_calls"]):
                        self._pipe("verify", f"Bước {step['turn']}: Chạy PlayMode kiểm tra lại…")

                self.emit(
                    {
                        "type": "step",
                        "step": step,
                        "live_actions": live_actions,
                    }
                )

                # Emit real-time code/asset diffs immediately on every mutating step!
                for ch in step_changes:
                    self.emit(
                        {
                            "type": "code_change",
                            "change": ch,
                            "applied_live": (not self.dry_run) and ch.get("succeeded", True),
                        }
                    )

                # Update live test checklist if this step ran tests
                for tc in step["tool_calls"]:
                    if tc["name"] == "run_tests":
                        tm = parse_visible_test_states(tc.get("observation") or "")
                        if tm:
                            self.emit({"type": "test_matrix", "phase": "after", **tm})

                if not self._wait_step(self.step_delay):
                    return

            # --- ACT 3: Verify fix in live Unity Editor GUI ---
            self.emit(
                {
                    "type": "act",
                    "act": 3,
                    "title": "Hồi 3: Xác nhận sau khi sửa (PlayMode Test XANH)",
                    "status": "running",
                }
            )

            act3_obs = ""
            if not self.dry_run and toolbox is not None and session is not None:
                self._pipe(
                    "verify",
                    f"Chạy lại PlayMode test đích ({', '.join(short_test_labels) or '14 visible'}) thật trên Unity GUI…",
                )
                after_clip_id = f"{run_tag}-after"
                after_dir = SNAPSHOT_DIR / after_clip_id
                set_clip_target(session.workspace, after_dir, focus_block, focus_object, video_tests_csv)
                test_args = {"mode": "PlayMode"}
                if target_tests:
                    test_args["test_names"] = target_tests
                act3_obs = toolbox.execute("run_tests", test_args)
                clear_clip_target(session.workspace)
                self.emit(
                    {
                        "type": "live_test",
                        "act": 3,
                        "test_names": target_tests,
                        "observation": act3_obs,
                    }
                )
                after_scenes = read_all_clip_manifests(after_dir, short_test_labels)
                if not after_scenes:
                    fb = capture_unity_camera_fallback(session, after_dir)
                    if fb is not None:
                        after_scenes = [("", fb)]
                for scene_name, manifest in after_scenes:
                    base_url = f"/api/clip/{after_clip_id}/{scene_name}" if scene_name else f"/api/clip/{after_clip_id}"
                    self.emit(
                        {
                            "type": "video_clip",
                            "phase": "after",
                            "scene_id": scene_name or manifest.get("test") or "scene",
                            "clip_id": after_clip_id,
                            "base_url": base_url,
                            "manifest": manifest,
                            "caption": format_game_caption("after", manifest),
                        }
                    )

            self._pipe(
                "done",
                f"Hoàn tất: {'GIẢI SẠCH (PASS)' if ep['clean'] else ('GIẢI (CÓ HỒI QUY)' if ep['reward'] == 1.0 else 'TRƯỢT')} sau {ep['n_steps']} bước.",
            )

            self.emit(
                {
                    "type": "before_after",
                    "task_id": self.task_id,
                    "changes": build_before_after_changes(ep),
                    "before_summary": act1_obs or ep.get("pretest_text") or "Trạng thái lỗi ban đầu",
                    "after_summary": act3_obs or _recorded_after_summary(ep),
                    "reward": ep["reward"],
                    "clean": ep["clean"],
                }
            )

            self.emit(
                {
                    "type": "session_end",
                    "mode": "replay",
                    "task_id": self.task_id,
                    "reward": ep["reward"],
                    "clean": ep["clean"],
                    "n_steps": ep["n_steps"],
                    "exit_reason": ep["exit_reason"],
                    "editor_kept_open": (not self.dry_run and self.keep_open_sec > 0),
                }
            )

            if not self.dry_run and session is not None and self.keep_open_sec > 0:
                self.emit(
                    {
                        "type": "status",
                        "message": "Unity Editor đang được GIỮ MỞ để bạn soi Inspector / bấm Play chơi thử. Bấm 'Đóng Unity / Dừng' khi xem xong.",
                    }
                )
                self._wait_step(self.keep_open_sec)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Replay error")
            self.emit({"type": "error", "message": f"Lỗi khi chạy replay: {exc}"})
        finally:
            if session is not None:
                try:
                    session.close()
                except Exception:  # noqa: BLE001
                    logger.warning("Could not close demo UnitySession cleanly", exc_info=True)
