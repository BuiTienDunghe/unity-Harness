"""Local Docker task runtime.

Runs each task in a local Docker container instead of a Kubernetes pod. Only the
transport and container lifecycle are replaced: command execution, checksummed
file-backed output, file copies, patch capture, grading and pod recovery are
inherited unchanged from :class:`KubernetesTaskRuntime`. Copying out of the
container (`copy_from_container`) exists only here.
"""

from __future__ import annotations

import base64
import logging
import subprocess
from pathlib import Path, PurePosixPath
from typing import Any

from frognano.config import DockerConfig
from frognano.runtimes.errors import CommandTimeoutError, PodExecutionError
from frognano.runtimes.kubernetes import KubernetesTaskRuntime, _pod_name, _run_label

# Decodes base64 argv elements inside the container. Encoding every argument
# keeps multi-line scripts, quotes and `$` intact across the Windows command line
# that `docker exec` receives. The trailing `x` keeps trailing newlines exact.
_ARGV_DECODER = (
    'args=(); for a in "$@"; do x=$(printf %s "$a" | base64 -d; printf x); '
    'args+=("${x%x}"); done; exec "${args[@]}"'
)
_DAEMON_ERROR_MARKERS = (
    "error response from daemon",
    "error during connect",
    "cannot connect to the docker daemon",
    "failed to connect to the docker api",
    "is not running",
    "no such container",
)
_KEEP_ALIVE = "trap : TERM INT; while :; do sleep 300; done"


class DockerTaskRuntime(KubernetesTaskRuntime):
    def __init__(
        self,
        task: dict[str, Any],
        config: DockerConfig,
        *,
        run_id: str,
        logger: logging.Logger | None = None,
    ) -> None:
        self.task = task
        self.config = config
        self.logger = logger or logging.getLogger(__name__)
        self.namespace = "docker"
        self._pod_prefix = str(task.get("pod_prefix") or "frognano")
        self._run_id = run_id
        self._recovery_count = 0
        self._verifier_mode = False
        self.pod_name = _pod_name(self._pod_prefix, str(task["instance_id"]), run_id)
        self._network_policy_name = ""
        self._load_clients()
        try:
            self._create_pod()
        except BaseException:
            self.close()
            raise

    # --- transport -------------------------------------------------------

    def _docker(
        self,
        *arguments: str,
        timeout: float,
        input_bytes: bytes | None = None,
    ) -> subprocess.CompletedProcess[bytes]:
        return subprocess.run(
            [self.config.binary, *arguments],
            input=input_bytes,
            stdin=None if input_bytes is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=timeout,
            check=False,
        )

    def _load_clients(self) -> None:
        try:
            result = self._docker(
                "version", "--format", "{{.Server.Version}}", timeout=30
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise RuntimeError(f"Docker CLI unavailable: {exc}") from exc
        if result.returncode != 0:
            raise RuntimeError(
                "Docker daemon unavailable: " + _text(result.stdout)[-2000:]
            )

    def _exec(
        self,
        command: list[str],
        *,
        timeout: float,
        operation: str,
        input_text: str | None = None,
    ) -> tuple[str, int]:
        if timeout <= 0:
            raise ValueError("command timeout must be positive")
        context = f"{operation} in container {self.pod_name}"
        encoded = [base64.b64encode(part.encode("utf-8")).decode() for part in command]
        arguments = ["exec"]
        if input_text is not None:
            arguments.append("-i")
        arguments += [
            self.pod_name,
            "/bin/bash",
            "-c",
            _ARGV_DECODER,
            "frognano-argv",
            *encoded,
        ]
        try:
            result = self._docker(
                *arguments,
                timeout=timeout,
                input_bytes=None if input_text is None else input_text.encode(),
            )
        except subprocess.TimeoutExpired as exc:
            output = _text(exc.output)
            raise CommandTimeoutError(
                f"{context} timed out after {timeout}s; "
                f"{self._pod_status_detail()}\nOutput:\n{output[-2000:]}",
                output=output,
            ) from exc
        except OSError as exc:
            raise PodExecutionError(
                f"{context} transport failed: {type(exc).__name__}: {exc}"
            ) from exc
        output = _text(result.stdout)
        if result.returncode != 0 and _is_daemon_error(output) and not self._running():
            raise PodExecutionError(
                f"{context} transport failed: {output[-2000:]}; "
                f"{self._pod_status_detail()}"
            )
        return output, result.returncode

    # --- lifecycle -------------------------------------------------------

    def _create_pod(self) -> None:
        resources = self.task.get("resources") or {}
        memory = self.config.memory_limit or resources.get("memory_limit")
        memory = memory or resources.get("memory") or "8G"
        cpus = resources.get("cpu_limit", resources.get("cpu") or "0.5")
        arguments = [
            "run",
            "-d",
            "--name",
            self.pod_name,
            "--label",
            "app.kubernetes.io/name=frognano-eval",
            "--label",
            f"frognano-run={_run_label(self.pod_name)}",
            "--memory",
            str(_bytes(str(memory))),
            "--workdir",
            str(self.task["repo_path"]),
            "--entrypoint",
            "/bin/sh",
        ]
        if cpus is not None:
            arguments += ["--cpus", str(_cpus(str(cpus)))]
        for key, value in self.config.labels.items():
            arguments += ["--label", f"{key}={value}"]
        for key, value in dict(self.task.get("environment_env") or {}).items():
            arguments += ["--env", f"{key}={value}"]
        # Host folders shared with the container, as "host:container" (Leaf-Unity
        # shares the Unity project's Assets/ with the Editor on the host).
        for volume in self.task.get("docker_volumes") or ():
            arguments += ["--volume", str(volume)]
        arguments += [str(self.task["docker_image"]), "-c", _KEEP_ALIVE]
        self.logger.info("Creating container %s", self.pod_name)
        try:
            result = self._docker(*arguments, timeout=self.config.start_timeout_sec)
        except subprocess.TimeoutExpired as exc:
            raise TimeoutError(
                f"container {self.pod_name} did not start within "
                f"{self.config.start_timeout_sec}s"
            ) from exc
        if result.returncode != 0:
            raise RuntimeError(
                f"could not start container {self.pod_name}: "
                f"{_text(result.stdout)[-2000:]}"
            )
        if not self._running():
            raise RuntimeError(
                f"container {self.pod_name} is not running: {self._pod_status_detail()}"
            )
        self._bootstrap_executor()
        self._initialize()
        if self.task.get("agent_network_mode") == "no-network":
            self._enable_network_isolation()

    def _running(self) -> bool:
        try:
            result = self._docker(
                "inspect", "-f", "{{.State.Running}}", self.pod_name, timeout=30
            )
        except (OSError, subprocess.TimeoutExpired):
            return False
        return result.returncode == 0 and _text(result.stdout).strip() == "true"

    def _pod_status_detail(self) -> str:
        try:
            result = self._docker(
                "inspect",
                "-f",
                "status={{.State.Status}} exit={{.State.ExitCode}} "
                "oom={{.State.OOMKilled}} error={{.State.Error}}",
                self.pod_name,
                timeout=10,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return f"container status unavailable: {type(exc).__name__}: {exc}"
        text = _text(result.stdout).strip()
        if result.returncode != 0:
            return f"container status unavailable: {text[-500:]}"
        return text

    def _enable_network_isolation(self) -> None:
        result = self._docker(
            "inspect",
            "-f",
            "{{range $name, $_ := .NetworkSettings.Networks}}{{println $name}}{{end}}",
            self.pod_name,
            timeout=30,
        )
        if result.returncode != 0:
            raise RuntimeError(
                f"could not inspect networks of {self.pod_name}: "
                f"{_text(result.stdout)[-2000:]}"
            )
        for network in _text(result.stdout).split():
            disconnect = self._docker(
                "network", "disconnect", "--force", network, self.pod_name, timeout=60
            )
            if disconnect.returncode != 0:
                raise RuntimeError(
                    f"could not disconnect {self.pod_name} from {network}: "
                    f"{_text(disconnect.stdout)[-2000:]}"
                )

    def copy_from_container(
        self,
        source: str,
        destination: str | Path,
        *,
        timeout: int = 300,
    ) -> None:
        """Copy a file or folder out of the container to a new host path.

        `destination` must not exist: given an existing folder, `docker cp`
        would put the copy inside it instead of in its place.
        """
        source_path = PurePosixPath(source)
        if not source_path.is_absolute() or ".." in source_path.parts:
            raise ValueError("copy source must be an absolute path")
        target = Path(destination).absolute()
        if target.exists():
            raise FileExistsError(f"copy destination already exists: {target}")
        target.parent.mkdir(parents=True, exist_ok=True)
        # An absolute host path: `docker cp` reads `C:\...` as a local path, not
        # as a container named "C".
        try:
            result = self._docker(
                "cp", f"{self.pod_name}:{source_path}", str(target), timeout=timeout
            )
        except subprocess.TimeoutExpired as exc:
            raise TimeoutError(
                f"copy of {source} out of {self.pod_name} timed out after {timeout}s"
            ) from exc
        if result.returncode != 0:
            raise RuntimeError(
                f"could not copy {source} out of {self.pod_name}: "
                f"{_text(result.stdout)[-2000:]}"
            )

    def recreate(self, *, verifier: bool = False) -> None:
        self._delete_resources()
        self._recovery_count += 1
        self.pod_name = _pod_name(
            self._pod_prefix,
            str(self.task["instance_id"]),
            f"{self._run_id}-recovery-{self._recovery_count}",
        )
        self._verifier_mode = verifier
        self._create_pod()

    def close(self) -> None:
        if self.config.keep_containers:
            self.logger.info("Keeping container %s", self.pod_name)
            return
        self._delete_resources()

    def _delete_resources(self, *, grace_period_seconds: int = 0) -> None:
        try:
            result = self._docker("rm", "-f", self.pod_name, timeout=120)
        except (OSError, subprocess.TimeoutExpired) as exc:
            self.logger.warning("Failed to delete container: %s", exc)
            return
        output = _text(result.stdout)
        if result.returncode != 0 and "no such container" not in output.lower():
            self.logger.warning("Failed to delete container: %s", output[-500:])


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)


def _is_daemon_error(output: str) -> bool:
    lowered = output.lower()
    return any(marker in lowered for marker in _DAEMON_ERROR_MARKERS)


def _bytes(quantity: str) -> int:
    from kubernetes.utils.quantity import parse_quantity

    from frognano.runtimes.kubernetes import _quantity

    return int(parse_quantity(_quantity(quantity)))


def _cpus(quantity: str) -> str:
    from kubernetes.utils.quantity import parse_quantity

    value = parse_quantity(quantity)
    if value <= 0:
        raise ValueError("cpu must be positive")
    return format(value.normalize(), "f")
