"""One Unity Editor per episode, reachable through MCP for Unity.

The Editor runs on the host in batchmode on a private copy of the task's Unity
project (its workspace/, or the workspace materialized from its base project:
frognano/datasets/workspace.py). The agent's container sees the same `Assets/`
folder through a bind mount, so file edits made in the container and asset
edits made by the Editor land in one place, and the unchanged Harbor verifier
grades both.

MCP for Unity (https://github.com/CoplayDev/unity-mcp, MIT) is pinned in
`UnityConfig`. Its Editor package is added to the copy's package manifest, and
its Python server is started with `uvx` and spoken to over stdio. Telemetry is
switched off in both processes before either starts.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import queue
import shutil
import socket
import subprocess
import sys
import threading
import time
from concurrent.futures import Future
from pathlib import Path
from typing import Any

from frognano.config import UnityConfig
from frognano.datasets.workspace import (
    copy_library_seed,
    library_seed_for,
    task_workspace,
)
from frognano.unity import line_runs
from frognano.unity.kept_assets import keep_assets

logger = logging.getLogger(__name__)
# Saving a Library seed: one session at a time in a process, so two episodes
# that finish together do not both write it.
_SEED_SAVE_LOCK = threading.Lock()

BOOT_PACKAGE = "com.frognano.leafunity-boot"
BOOT_METHOD = "FrogNano.LeafUnity.Boot.Start"
MCP_PACKAGE = "com.coplaydev.unity-mcp"
_ROOT_IGNORE = shutil.ignore_patterns(
    "Library", "Temp", "Logs", "obj", "UserSettings", "*.csproj", "*.sln"
)


def _ignore_generated(root: Path):
    """Skip the folders Unity and IDEs generate, at the project root only.

    The same names deeper down (Assets/Plugins/obj, Assets/Docs/Logs) belong
    to the project and must be copied; a no-op episode would otherwise record
    them as deleted (p4-e2e check, 2026-12-04).
    """

    def ignore(directory: str, names: list[str]) -> set[str]:
        if Path(directory).resolve() != root:
            return set()
        return set(_ROOT_IGNORE(directory, names))

    return ignore


# Read by the Editor package and by the Python server. The first three switch
# telemetry off; ALLOW_BATCH lets the bridge start in batchmode; the focus
# nudge would otherwise try to bring an Editor window to the front.
MCP_ENV = {
    "DISABLE_TELEMETRY": "true",
    "UNITY_MCP_DISABLE_TELEMETRY": "true",
    "MCP_DISABLE_TELEMETRY": "true",
    "UNITY_MCP_ALLOW_BATCH": "1",
    "UNITY_MCP_DISABLE_FOCUS_NUDGE": "1",
}

# Several Editors at once (2026-12-07). Left alone, every bridge starts on port
# 6400 and moves when it finds the port taken, and every MCP server reads the
# status files of all Editors in ~/.unity-mcp: in the check of that day one
# episode's run_tests ran another episode's project. So each Editor is given a
# port before it starts (a per-project port file, read by the bridge's
# PortManager) and a status folder of its own (UNITY_MCP_STATUS_DIR, read by
# the bridge and by its MCP server), and a session checks that its MCP server
# reaches its own project before the agent starts.
#
# reserve_port only knows the ports of its own process, and an Editor binds its
# port a minute or more after the port is chosen. Two runs on one PC at once
# (for example one per Colab endpoint) must therefore use disjoint ranges:
# FROGNANO_UNITY_PORTS="6410-6454" for one, "6455-6499" for the other.
DEFAULT_PORTS = (6410, 6499)


def port_range(value: str | None) -> range:
    """The bridge ports of this process: "first-last" (inclusive) or the default."""
    if value is None or not value.strip():
        first, last = DEFAULT_PORTS
    else:
        head, _, tail = value.strip().partition("-")
        try:
            first, last = int(head), int(tail or head)
        except ValueError:
            raise ValueError(
                f"FROGNANO_UNITY_PORTS must be 'first-last', got {value!r}"
            ) from None
    if not 1024 <= first <= last <= 65535:
        raise ValueError(f"FROGNANO_UNITY_PORTS out of range: {first}-{last}")
    return range(first, last + 1)


PORT_RANGE = port_range(os.environ.get("FROGNANO_UNITY_PORTS"))
_ports_lock = threading.Lock()
_ports_taken: set[int] = set()


def _port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        try:
            probe.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def reserve_port() -> int:
    """A loopback port no other Editor of this process uses and nothing holds."""
    with _ports_lock:
        for port in PORT_RANGE:
            if port not in _ports_taken and _port_free(port):
                _ports_taken.add(port)
                return port
    raise UnityError(f"no free port for the Unity bridge in {PORT_RANGE}")


def release_port(port: int | None) -> None:
    with _ports_lock:
        _ports_taken.discard(port)


def project_hash(data_path: str) -> str:
    """The bridge's file-name hash of a project (PortManager.ComputeProjectHash)."""
    return hashlib.sha1(data_path.encode("utf-8")).hexdigest()[:8]


def same_path(a: str | Path, b: str | Path) -> bool:
    def norm(value: str | Path) -> str:
        return str(value).replace("\\", "/").rstrip("/").lower()

    return norm(a) == norm(b)


_BOOT_PACKAGE_JSON = {
    "name": BOOT_PACKAGE,
    "version": "0.1.0",
    "displayName": "Leaf-Unity boot",
    "description": "Starts the MCP for Unity stdio bridge in batchmode.",
    "unity": "2021.3",
}
_BOOT_ASMDEF = {
    "name": "FrogNano.LeafUnity.Boot",
    "references": ["MCPForUnity.Editor"],
    "includePlatforms": ["Editor"],
    "autoReferenced": False,
}
# PinStdioForSession is session-scoped: it survives domain reloads (so the
# bridge comes back after every recompile) and leaves the user's EditorPrefs
# alone.
_BOOT_SOURCE = """\
using MCPForUnity.Editor.Services;
using MCPForUnity.Editor.Services.Transport.Transports;
using UnityEngine;

namespace FrogNano.LeafUnity
{
    public static class Boot
    {
        public static void Start()
        {
            EditorConfigurationCache.Instance.PinStdioForSession();
            if (!StdioBridgeHost.IsRunning)
            {
                StdioBridgeHost.StartAutoConnect();
            }
            Debug.Log("[LeafUnityBoot] bridge running=" + StdioBridgeHost.IsRunning
                + " port=" + StdioBridgeHost.GetCurrentPort());
        }
    }
}
"""


class UnityError(RuntimeError):
    """The Editor or its MCP server could not be started or reached."""


def find_editor(config: UnityConfig) -> Path:
    # An Editor named explicitly must exist: falling back to another install
    # would grade or run with an Editor the config did not ask for.
    for named in (config.editor_path, os.environ.get("UNITY_EDITOR_PATH")):
        if named:
            if not Path(named).is_file():
                raise UnityError(f"Unity Editor not found at {named}")
            return Path(named)
    candidates: list[str | None] = []
    for root in (Path(r"C:\Program Files"), Path(r"C:\Program Files\Unity\Hub\Editor")):
        if root.is_dir():
            for entry in sorted(root.glob("*2022.3*"), reverse=True):
                candidates.append(str(entry / "Editor" / "Unity.exe"))
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return Path(candidate)
    raise UnityError(
        "Unity Editor not found; set unity.editor_path or UNITY_EDITOR_PATH"
    )


def prepare_workspace(
    source: Path,
    dest: Path,
    config: UnityConfig,
    *,
    library_seed: Path | None = None,
) -> None:
    """Copy a Unity project and add what the Editor side of the bridge needs.

    `library_seed` is the seed for this project (`{project}` filled in); by
    default the configured one.
    """
    if dest.exists():
        raise UnityError(f"Unity workspace already exists: {dest}")
    shutil.copytree(source, dest, ignore=_ignore_generated(source.resolve()))
    manifest_path = dest / "Packages" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest.setdefault("dependencies", {})[MCP_PACKAGE] = config.package_url
    _write(manifest_path, json.dumps(manifest, indent=2) + "\n")
    boot = dest / "Packages" / BOOT_PACKAGE
    (boot / "Editor").mkdir(parents=True)
    _write(boot / "package.json", json.dumps(_BOOT_PACKAGE_JSON, indent=2) + "\n")
    _write(
        boot / "Editor" / "FrogNano.LeafUnity.Boot.asmdef",
        json.dumps(_BOOT_ASMDEF, indent=2) + "\n",
    )
    _write(boot / "Editor" / "Boot.cs", _BOOT_SOURCE)
    if getattr(config, "line_runs", False):
        line_runs.install(boot)
    seed = library_seed if library_seed is not None else config.library_seed
    if seed is not None and seed.expanduser().is_dir():
        copy_library_seed(seed.expanduser(), dest / "Library")


def _write(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8", newline="\n")


def short_name(*parts: str, limit: int = 40) -> str:
    """A project folder name of at most `limit` characters, unique for its parts.

    Unity packages bring files whose path inside Library/PackageCache is about 170
    characters long, and the Editor's copy of a seed fails past Windows' 260-character
    limit (found 2026-12-05 with RedRunner task names); long names keep a readable
    prefix and end with a hash of the full name.
    """
    full = "-".join(parts)
    if len(full) <= limit:
        return full
    digest = hashlib.sha1(full.encode("utf-8")).hexdigest()[:8]
    return f"{full[: limit - 9]}-{digest}"


def remove_path(path: Path, *, attempts: int = 20, delay: float = 0.5) -> bool:
    """Delete a file or folder the Editor's process tree may still hold.

    On Windows a killed Editor's helper processes keep the log file and the
    project folder (their working directory) open for a moment after the
    Editor itself has exited, and deleting them fails with a sharing violation.
    So this retries for a few seconds. It never raises: clean-up runs after the
    episode has been graded, and an exception there would replace the result
    (leaf-unity-128k run, 2026-12-03: one finished episode was recorded as an
    internal error because the Editor log could not be deleted).
    """
    for _ in range(attempts):
        try:
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink(missing_ok=True)
        except OSError:
            time.sleep(delay)
            continue
        if not path.exists():
            return True
    logger.warning("Could not remove %s; delete it by hand", path)
    return False


class UnityEditor:
    """A batchmode Editor process with the stdio bridge running."""

    def __init__(self, workspace: Path, config: UnityConfig) -> None:
        self.workspace = workspace
        self.config = config
        self.log_path = workspace.parent / f"{workspace.name}.editor.log"
        self.status_dir = workspace.parent / f"{workspace.name}.mcp-status"
        self.port: int | None = None
        self._process: subprocess.Popen[bytes] | None = None

    @property
    def data_path(self) -> str:
        """Application.dataPath of the project, as the bridge spells it."""
        return (self.workspace / "Assets").as_posix()

    @property
    def env(self) -> dict[str, str]:
        """For the Editor and its MCP server: both read this status folder."""
        extra = dict(MCP_ENV)
        if self.config.gui:
            extra.pop("UNITY_MCP_DISABLE_FOCUS_NUDGE", None)
        return {**os.environ, **extra, "UNITY_MCP_STATUS_DIR": str(self.status_dir)}

    def _port_file(self) -> Path:
        return (
            Path.home()
            / ".unity-mcp"
            / f"unity-mcp-port-{project_hash(self.data_path)}.json"
        )

    def start(self) -> None:
        editor = find_editor(self.config)
        shutil.rmtree(self.status_dir, ignore_errors=True)
        self.status_dir.mkdir(parents=True, exist_ok=True)
        self.port = reserve_port()
        self._port_file().parent.mkdir(parents=True, exist_ok=True)
        self._port_file().write_text(
            json.dumps(
                {
                    "unity_port": self.port,
                    "created_date": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "project_path": self.data_path,
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        command = [str(editor)]
        if not self.config.gui:
            command.extend(["-batchmode", "-nographics"])
        if getattr(self.config, "line_runs", False):
            command.append(line_runs.EDITOR_FLAG)
        command.extend(
            [
                # Scripts compiled with Release code optimization (the default)
                # give stack traces with wrong line numbers: an exception thrown on
                # line 33 was reported at line 76, the method's last line. Debug
                # holds for this Editor process only; EditorPrefs are not changed.
                "-debugCodeOptimization",
                "-projectPath",
                str(self.workspace),
                "-executeMethod",
                BOOT_METHOD,
                "-logFile",
                str(self.log_path),
            ]
        )
        logger.info(
            "Starting Unity Editor on %s (bridge port %s)", self.workspace, self.port
        )
        self._process = subprocess.Popen(
            command,
            env=self.env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        deadline = time.monotonic() + self.config.start_timeout_sec
        while time.monotonic() < deadline:
            if self._process.poll() is not None:
                raise UnityError(
                    f"Unity Editor exited with code {self._process.returncode} "
                    f"before the bridge started:\n{self.log_tail()}"
                )
            ready = self._ready_status()
            if ready is not None:
                port = ready.get("unity_port")
                if port != self.port:
                    self.stop()
                    raise UnityError(
                        f"Unity bridge started on port {port}, not on its own "
                        f"port {self.port}"
                    )
                return
            time.sleep(0.5)
        self.stop()
        raise UnityError(
            f"Unity bridge did not start within {self.config.start_timeout_sec}s:\n"
            f"{self.log_tail()}"
        )

    def running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def _status_files(self) -> list[Path]:
        """Status files the bridge wrote for this project (ready or reloading)."""
        expected = (self.workspace / "Assets").resolve().as_posix().lower()
        found = []
        for path in self.status_dir.glob("unity-mcp-status-*.json"):
            try:
                status = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if str(status.get("project_path", "")).lower() == expected:
                found.append(path)
        return found

    def _ready_status(self) -> dict[str, Any] | None:
        """This project's status once the bridge is listening, else None."""
        for path in self._status_files():
            try:
                status = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if status.get("reason") == "ready" and not status.get("reloading"):
                return status
        return None

    def log_tail(self, lines: int = 25) -> str:
        try:
            text = self.log_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return "(no Editor log)"
        rows = text.splitlines()
        errors = [row for row in rows if "error CS" in row or "Aborting" in row]
        return "\n".join(errors[:10] + rows[-lines:])

    def stop(self) -> None:
        try:
            self._stop_process()
        finally:
            # A killed Editor leaves its status file behind, and the server
            # would keep listing it as an instance.
            for stale in self._status_files():
                remove_path(stale, attempts=6)
            shutil.rmtree(self.status_dir, ignore_errors=True)
            if self.port is not None:
                self._port_file().unlink(missing_ok=True)
                release_port(self.port)
                self.port = None

    def _stop_process(self) -> None:
        process, self._process = self._process, None
        if process is not None:
            kill_tree(process)


def kill_tree(process: subprocess.Popen[bytes]) -> None:
    """End an Editor process and the helper processes it started."""
    if process.poll() is not None:
        return
    if sys.platform == "win32":
        # Unity starts helper processes (asset import workers, shader
        # compiler); /T ends the whole tree.
        subprocess.run(
            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
            capture_output=True,
            check=False,
        )
    else:
        process.kill()
    try:
        process.wait(timeout=30)
    except subprocess.TimeoutExpired:
        logger.warning("Unity Editor %s did not exit", process.pid)


class McpToolClient:
    """Synchronous calls to an MCP stdio server.

    The MCP SDK is asyncio-only and its context managers must be entered and
    left by the same task, so one task on a private event-loop thread owns the
    connection and serves requests from a queue, one at a time.
    """

    def __init__(
        self,
        command: str,
        args: list[str],
        *,
        env: dict[str, str],
        errlog: Path,
        startup_timeout: float,
    ) -> None:
        self._command = command
        self._args = args
        self._env = env
        self._errlog = errlog
        self._requests: queue.Queue[tuple[Any, ...] | None] = queue.Queue()
        self._ready = threading.Event()
        self._failure: BaseException | None = None
        self._closed = False
        self._thread = threading.Thread(
            target=self._run, name="unity-mcp-client", daemon=True
        )
        self._thread.start()
        if not self._ready.wait(startup_timeout):
            self.close()
            raise UnityError(f"MCP server did not start within {startup_timeout}s")
        if self._failure is not None:
            raise UnityError(f"MCP server failed to start: {self._failure!r}")

    def _run(self) -> None:
        try:
            asyncio.run(self._serve())
        except BaseException as exc:  # noqa: BLE001 - reported to the caller
            self._failure = exc
        finally:
            self._closed = True
            self._ready.set()
            self._drain(self._failure or UnityError("MCP client closed"))

    async def _serve(self) -> None:
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        parameters = StdioServerParameters(
            command=self._command, args=self._args, env=self._env
        )
        loop = asyncio.get_running_loop()
        with self._errlog.open("a", encoding="utf-8") as errlog:
            async with stdio_client(parameters, errlog=errlog) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    self._ready.set()
                    while True:
                        request = await loop.run_in_executor(None, self._requests.get)
                        if request is None:
                            return
                        kind, target, arguments, timeout, future = request
                        try:
                            if kind == "tool":
                                call = session.call_tool(target, arguments)
                            else:
                                call = session.read_resource(target)
                            result = await asyncio.wait_for(call, timeout)
                            future.set_result(_result_text(result))
                        except Exception as exc:  # noqa: BLE001 - goes to caller
                            future.set_exception(exc)

    def _drain(self, error: BaseException) -> None:
        while True:
            try:
                request = self._requests.get_nowait()
            except queue.Empty:
                return
            if request is not None:
                request[-1].set_exception(error)

    def _submit(self, kind: str, target: str, arguments: Any, timeout: float) -> str:
        if self._closed:
            raise UnityError(f"MCP client is closed: {self._failure!r}")
        future: Future[str] = Future()
        self._requests.put((kind, target, arguments, timeout, future))
        return future.result(timeout + 30)

    def call(self, name: str, arguments: dict[str, Any], *, timeout: float) -> str:
        return self._submit("tool", name, arguments, timeout)

    def read(self, uri: str, *, timeout: float) -> str:
        return self._submit("resource", uri, None, timeout)

    def close(self) -> None:
        self._requests.put(None)
        self._thread.join(timeout=20)


def _result_text(result: Any) -> str:
    parts = []
    for item in getattr(result, "content", None) or getattr(result, "contents", []):
        text = getattr(item, "text", None)
        if text is not None:
            parts.append(text)
    return "\n".join(parts)


class UnitySession:
    """Workspace, Editor and MCP client for one episode."""

    def __init__(self, task: dict[str, Any], config: UnityConfig, run_id: str) -> None:
        task_dir = Path(str(task["tests_dir"])).parent
        project = task_workspace(task_dir)
        source = project.path
        if not (source / "Assets").is_dir():
            raise UnityError(f"task has no Unity project at {source}")
        root = config.workspace_root.expanduser().resolve()
        root.mkdir(parents=True, exist_ok=True)
        self.config = config
        self.source = source
        self.library_seed = library_seed_for(config.library_seed, task_dir)
        # A task on a base project keeps only the Assets/ files that changed.
        self.assets_base = (
            (source / "Assets", project.key) if project.key is not None else None
        )
        # The folder name is the Editor's instance name on the MCP side.
        self.workspace = root / short_name(str(task["instance_id"]), str(run_id))
        self.repo_path = str(task["repo_path"]).rstrip("/")
        prepare_workspace(
            source, self.workspace, config, library_seed=self.library_seed
        )
        self.editor = UnityEditor(self.workspace, config)
        self.client: McpToolClient | None = None
        # Set by the caller to keep the final Assets/ when the session closes.
        self.assets_snapshot: Path | None = None
        self._closed = False

    def docker_volumes(self) -> list[str]:
        return [f"{self.workspace / 'Assets'}:{self.repo_path}/Assets"]

    def start(self) -> None:
        self.editor.start()
        self.client = McpToolClient(
            self.config.server_command,
            [
                *self.config.server_args,
                "--transport",
                "stdio",
                "--default-instance",
                self.workspace.name,
            ],
            env=self.editor.env,
            errlog=self.workspace.parent / f"{self.workspace.name}.mcp.log",
            startup_timeout=self.config.start_timeout_sec,
        )
        self._check_identity()

    def _check_identity(self) -> None:
        """Fail unless the MCP server reaches this session's own Editor."""
        root = None
        for attempt in range(5):
            try:
                answer = json.loads(
                    self.client.read(
                        "mcpforunity://project/info",
                        timeout=self.config.tool_timeout_sec,
                    )
                )
                root = (answer.get("data") or {}).get("projectRoot")
            except Exception:  # noqa: BLE001 - retried, then reported below
                logger.warning("project/info failed (attempt %s)", attempt + 1)
            if root:
                break
            time.sleep(2 * (attempt + 1))
        if not root or not same_path(root, self.workspace):
            raise UnityError(
                f"MCP server reached the Editor of {root!r}, not {self.workspace}"
            )

    def call(self, name: str, arguments: dict[str, Any], *, timeout: float) -> str:
        if self.client is None:
            raise UnityError("Unity session is not started")
        return self.client.call(name, arguments, timeout=timeout)

    def read(self, uri: str, *, timeout: float) -> str:
        if self.client is None:
            raise UnityError("Unity session is not started")
        return self.client.read(uri, timeout=timeout)

    def close(self) -> None:
        """Stop everything, keep Assets/ if asked, remove the workspace.

        Once only: a Unity-verified episode closes its session before it is
        graded, and the runner closes it again when the attempt ends.
        """
        if self._closed:
            return
        self._closed = True
        if self.client is not None:
            try:
                self.client.close()
            except Exception:  # noqa: BLE001 - closing must not mask the result
                logger.warning("MCP client did not close cleanly", exc_info=True)
            self.client = None
        self.editor.stop()
        if self.assets_snapshot is not None:
            self._save_assets(self.assets_snapshot)
        seed = self.library_seed
        library = self.workspace / "Library"
        if seed is not None and library.is_dir():
            # First run: keep the imported Library so later Editors start warm.
            self._save_seed(library, seed.expanduser())
        if not self.config.keep_workspace:
            remove_path(self.workspace)
            for suffix in (".editor.log", ".mcp.log"):
                remove_path(self.workspace.parent / f"{self.workspace.name}{suffix}")

    @staticmethod
    def _save_seed(library: Path, seed: Path) -> None:
        """Copy to a temporary folder, then rename: an episode starting
        meanwhile sees either no seed or a whole one, never a partial copy."""
        with _SEED_SAVE_LOCK:
            if seed.exists():
                return
            partial = seed.with_name(f"{seed.name}.partial-{os.getpid()}")
            try:
                shutil.rmtree(partial, ignore_errors=True)
                copy_library_seed(library, partial)
                partial.rename(seed)
            except OSError:
                logger.warning("Could not save the Library seed", exc_info=True)
                shutil.rmtree(partial, ignore_errors=True)

    def _save_assets(self, dest: Path) -> None:
        """Copy Assets/ as the Editor and the container left it (for a task on
        a base project, only what differs from its workspace).

        Runs after the Editor has stopped, so nothing is still writing. The
        verifier grades a copy of the project, so this is the graded state.
        A failed copy is logged, never raised: the episode's result stands,
        and `dest` is left absent rather than partial or stale.
        """
        base, key = self.assets_base or (None, None)
        try:
            keep_assets(self.workspace / "Assets", dest, base=base, key=key)
        except Exception:  # noqa: BLE001 - closing must not mask the result
            logger.warning("Could not keep the final Assets in %s", dest, exc_info=True)
