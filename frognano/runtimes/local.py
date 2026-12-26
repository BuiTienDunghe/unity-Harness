"""Local host runtime (`runtime: local`): run Leaf-Unity directly on Windows without Docker.

Implements the same runtime interface that `LeafEnvironment` and `runner.py` expect, executing
`Read`, `Write`, `Edit`, `Glob` strictly inside the task's Unity workspace directory (blocking
any path traversal outside the workspace) and running `Bash` via MSYS2/Git Bash with `cwd`
pinned to the workspace.
"""

from __future__ import annotations

import glob as globlib
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from frognano.harness.leaf.tool_runner import _int_env, _optional_int, _timeout_seconds, _truncate, _truthy

_REQUEST_RE = re.compile(r"/tmp/frognano_leaf_request_[0-9a-f]+\.json")
_BASH_CANDIDATES = (
    r"D:\msys64\usr\bin\bash.exe",
    r"C:\Program Files\Git\bin\bash.exe",
    r"C:\msys64\usr\bin\bash.exe",
)
_BLOCKED_BASH = re.compile(
    r"(?:rm\s+-[^\s]*r[^\s]*f[^\s]*\s+(?:/|~|[A-Za-z]:)|format\s+[A-Za-z]:|shutdown\b|reg\s+delete\b)",
    re.I,
)


def _find_bash() -> str | None:
    for candidate in _BASH_CANDIDATES:
        if Path(candidate).is_file():
            return candidate
    found = shutil.which("bash")
    # Avoid WSL bash.exe if MSYS2/Git bash isn't present and WSL is broken
    if found and "system32" not in found.lower():
        return found
    return None


def _workspace_from_task(task: dict[str, Any]) -> Path | None:
    for volume in task.get("docker_volumes") or ():
        text = str(volume)
        # Format on Windows: "D:\Unity\uw\s\...\Assets:/app/Assets"
        marker = ":/app/Assets"
        idx = text.find(marker)
        if idx > 0:
            assets_host = Path(text[:idx])
            return assets_host.parent
    return None


class LocalHostRuntime:
    """Host-native runtime for Leaf-Unity on Windows (no Docker Desktop required)."""

    def __init__(
        self,
        task: dict[str, Any],
        *,
        run_id: str,
        logger: logging.Logger | None = None,
    ) -> None:
        self.task = task
        self._run_id = run_id
        self.logger = logger or logging.getLogger(__name__)
        self.namespace = "local"
        self.pod_name = f"local-{task.get('instance_id', 'task')}-{run_id}"
        self._tmp_dir = Path(tempfile.mkdtemp(prefix="frognano-local-"))
        self._owns_workspace = False
        ws = _workspace_from_task(task)
        if ws is None:
            ws = self._tmp_dir / "workspace"
            ws.mkdir(parents=True, exist_ok=True)
            self._owns_workspace = True
        self.workspace = ws.resolve()
        self._repo_path = str(task.get("repo_path") or "/app").rstrip("/")
        self._bash = _find_bash()
        self._copied: dict[str, Path] = {}

    def get_task_instruction(self) -> str:
        return str(self.task.get("instruction") or "")

    def copy_to_container(self, local_path: Path, container_path: str) -> None:
        name = Path(container_path).name
        dest = self._tmp_dir / name
        shutil.copy2(local_path, dest)
        self._copied[container_path] = dest

    def copy_from_container(self, container_path: str, local_path: Path) -> None:
        src = self._resolve_path(container_path)
        if src.is_dir():
            shutil.copytree(src, local_path, dirs_exist_ok=True)
        elif src.is_file():
            local_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, local_path)

    def _resolve_path(self, raw: Any) -> Path:
        text = str(raw or ".").strip().replace("\\", "/")
        prefix = self._repo_path + "/"
        if text == self._repo_path:
            candidate = self.workspace
        elif text.startswith(prefix):
            candidate = self.workspace / text[len(prefix) :]
        elif text.startswith("/app/"):
            candidate = self.workspace / text[5:]
        elif text == "/app":
            candidate = self.workspace
        else:
            p = Path(text)
            candidate = p if p.is_absolute() else (self.workspace / p)
        resolved = candidate.resolve()
        try:
            resolved.relative_to(self.workspace)
        except ValueError as exc:
            raise PermissionError(
                f"Access outside workspace is blocked: {text!r}"
            ) from exc
        return resolved

    def _display(self, path: Path) -> str:
        try:
            return path.resolve().relative_to(self.workspace).as_posix()
        except ValueError:
            return path.as_posix()

    def run(
        self,
        command: str,
        *,
        timeout: float = 120.0,
        workdir: str | None = None,
    ) -> tuple[str, int]:
        match = _REQUEST_RE.search(command)
        if match:
            req_key = match.group(0)
            req_file = self._copied.get(req_key)
            if req_file and req_file.is_file():
                try:
                    payload = json.loads(req_file.read_text(encoding="utf-8"))
                    out = self._run_tool(
                        str(payload.get("tool") or ""),
                        dict(payload.get("args") or {}),
                    )
                    return out, 0
                finally:
                    req_file.unlink(missing_ok=True)
                    self._copied.pop(req_key, None)
        return self._run_shell(command, timeout=timeout)

    def _run_tool(self, name: str, arguments: dict[str, Any]) -> str:
        try:
            if name == "Read":
                return self._read(arguments)
            if name == "Write":
                return self._write(arguments)
            if name == "Edit":
                return self._edit(arguments)
            if name == "Glob":
                return self._glob(arguments)
            if name == "Bash":
                return self._bash_tool(arguments)
            return f"Unknown tool: {name}"
        except Exception as exc:  # noqa: BLE001
            return f"{type(exc).__name__}: {exc}"

    def _read(self, arguments: dict[str, Any]) -> str:
        path = self._resolve_path(arguments.get("file_path") or arguments.get("path"))
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        offset = max(1, _optional_int(arguments.get("offset"), 1))
        limit = _optional_int(arguments.get("limit"), 0)
        end = len(lines) if limit <= 0 else min(len(lines), offset - 1 + limit)
        selected = "\n".join(
            f"{number}. {line}"
            for number, line in enumerate(lines[offset - 1 : end], start=offset)
        )
        return _truncate(
            f"{self._display(path)}\n{selected}",
            _int_env("LEAF_TOOL_OUTPUT_CHARS", 20000),
        )

    def _write(self, arguments: dict[str, Any]) -> str:
        path = self._resolve_path(arguments.get("file_path") or arguments.get("path"))
        content = str(arguments.get("content", ""))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return f"Wrote {self._display(path)} ({len(content)} bytes)."

    def _edit(self, arguments: dict[str, Any]) -> str:
        path = self._resolve_path(arguments.get("file_path") or arguments.get("path"))
        old = str(arguments.get("old_string") or "")
        new = str(arguments.get("new_string") or "")
        if not old:
            raise ValueError("old_string must be non-empty")
        text = path.read_text(encoding="utf-8", errors="replace")
        count = text.count(old)
        replace_all = _truthy(arguments.get("replace_all"))
        if count == 0:
            raise ValueError("old_string was not found")
        if count != 1 and not replace_all:
            raise ValueError(
                f"old_string matched {count} times; set replace_all=true or use a "
                "more specific old_string"
            )
        updated = text.replace(old, new) if replace_all else text.replace(old, new, 1)
        path.write_text(updated, encoding="utf-8")
        changed = count if replace_all else 1
        suffix = "s" if changed != 1 else ""
        return f"Edited {self._display(path)} ({changed} replacement{suffix})."

    def _glob(self, arguments: dict[str, Any]) -> str:
        pattern = str(arguments.get("pattern") or "")
        if not pattern:
            raise ValueError("pattern is required")
        root = self._resolve_path(arguments.get("path") or ".")
        matches = sorted(
            self._display(Path(match))
            for match in globlib.glob(str(root / pattern), recursive=True)
            if Path(match).is_file()
        )
        limit = max(1, _int_env("LEAF_GLOB_LIMIT", 1000))
        shown = matches[:limit]
        suffix = "" if len(matches) <= limit else f"\n... {len(matches) - limit} more files"
        return "\n".join(shown) + suffix if shown else "No files matched."

    def _bash_tool(self, arguments: dict[str, Any]) -> str:
        command = str(arguments.get("command") or "")
        if not command:
            raise ValueError("command is required")
        if _BLOCKED_BASH.search(command):
            return "ERROR: command blocked by local workspace safety guard."
        timeout = _timeout_seconds(arguments)
        # Rewrite /app references to relative '.' inside workspace cwd
        cmd = command.replace("/app/", "./").replace("/app", ".")
        out, code = self._run_shell(cmd, timeout=timeout)
        return _truncate(out, _int_env("LEAF_BASH_OUTPUT_CHARS", 30000))

    def _run_shell(self, command: str, *, timeout: float) -> tuple[str, int]:
        try:
            if self._bash:
                argv = [self._bash, "-lc", command]
            else:
                argv = ["powershell", "-NoProfile", "-Command", command]
            completed = subprocess.run(
                argv,
                cwd=str(self.workspace),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=max(0.1, timeout),
                check=False,
            )
            return (
                f"Exit code: {completed.returncode}\n"
                f"STDOUT:\n{completed.stdout or ''}\n"
                f"STDERR:\n{completed.stderr or ''}",
                completed.returncode,
            )
        except subprocess.TimeoutExpired as exc:
            stdout = exc.stdout if isinstance(exc.stdout, str) else ""
            stderr = exc.stderr if isinstance(exc.stderr, str) else ""
            return f"Timed out after {timeout:.1f}s\nSTDOUT:\n{stdout}\nSTDERR:\n{stderr}", 124

    def get_patch(self) -> str:
        return ""

    def compute_reward(self) -> tuple[float, str]:
        return 0.0, "local runtime: requires unity verifier"

    def recreate(self) -> None:
        return None

    def close(self) -> None:
        shutil.rmtree(self._tmp_dir, ignore_errors=True)
