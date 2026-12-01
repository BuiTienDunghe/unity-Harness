"""Harbor-format tasks read from a local directory (no Git checkout).

`dataset: local:<path>` loads every subdirectory of <path> that has a task.toml.
Each task is parsed by the upstream Harbor parser. An optional `workspace/`
directory beside `environment/` is shipped into the task's workdir by a setup
command, so small local tasks need no custom image. Local tasks default to no
network and no Git patch.
"""

from __future__ import annotations

import base64
import io
import shlex
import tarfile
from pathlib import Path
from typing import Any

from frognano.datasets.harbor import parse_harbor_task
from frognano.datasets.source import DatasetSource

PREFIX = "local:"


def local_source(root: Path) -> DatasetSource:
    return DatasetSource(
        name=f"{PREFIX}{root}",
        display_name=f"Local Harbor tasks ({root.name})",
        source_url=str(root),
        revision="local",
        subpath=".",
        pod_prefix="local",
        agent_network_mode="no-network",
        verifier_network_mode="no-network",
        require_git_patch=False,
    )


def load_local_harbor(
    name: str,
    *,
    task_ids: tuple[str, ...] = (),
    limit: int | None = None,
) -> list[dict[str, Any]]:
    root = Path(name.removeprefix(PREFIX)).expanduser().resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"local dataset directory does not exist: {root}")
    source = local_source(root)
    selected = set(task_ids)
    tasks: list[dict[str, Any]] = []
    for task_dir in sorted(root.iterdir()):
        if not task_dir.is_dir() or not (task_dir / "task.toml").is_file():
            continue
        if selected and task_dir.name not in selected:
            continue
        task = parse_harbor_task(task_dir, source=source, image_registry=None)
        workspace = task_dir / "workspace"
        if workspace.is_dir():
            task["setup_commands"] = [
                *task["setup_commands"],
                _unpack_command(workspace, str(task["repo_path"])),
            ]
        tasks.append(task)
        if limit is not None and len(tasks) >= limit:
            break
    if selected:
        missing = selected - {task["instance_id"] for task in tasks}
        if missing:
            raise ValueError(f"unknown task IDs: {sorted(missing)}")
    return tasks


def _unpack_command(workspace: Path, repo_path: str) -> str:
    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode="w:gz") as stream:
        for path in sorted(workspace.rglob("*")):
            if "__pycache__" in path.parts:
                continue
            stream.add(
                path, arcname=path.relative_to(workspace).as_posix(), recursive=False
            )
    payload = base64.b64encode(archive.getvalue()).decode()
    repo = shlex.quote(repo_path)
    return (
        f"mkdir -p {repo} && printf %s {shlex.quote(payload)} | base64 -d "
        f"| tar -xzf - --no-same-owner -C {repo}"
    )
