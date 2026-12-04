"""Harbor-format tasks read from a local directory (no Git checkout).

`dataset: local:<path>` loads every subdirectory of <path> that has a task.toml.
Each task is parsed by the upstream Harbor parser. Local tasks default to no
network and no Git patch.

Workspace. A task's project goes into its workdir before the agent starts: its
own `workspace/` directory beside `environment/`, or the workspace materialized
from a shared base project named in `workspace.json`
(frognano/datasets/workspace.py). So small local tasks need no custom image.
- Up to INLINE_WORKSPACE_BYTES the workspace travels inside a setup command
  (base64 of a tar.gz), as it always has.
- A larger one is copied in by the runtime before the setup commands run, one
  top-level folder at a time (the task's `copy_in` list), into a staging folder
  that a setup command, at the same place in the sequence, merges into the
  workdir. Leaf-Unity leaves Assets/ out of `copy_in`: the container already
  sees it through the bind mount.

Verifier. `[verifier] kind = "unity"` in task.toml (task["verifier_kind"]) makes
the Unity evaluator on the host the task's verifier
(frognano/unity/verifier.py): tests/test.sh is not run, but the Harbor format
still requires the file, so it may be a stub. The default kind is "harbor".
"""

from __future__ import annotations

import base64
import io
import shlex
import tarfile
import tomllib
from pathlib import Path
from typing import Any

from frognano.datasets.harbor import parse_harbor_task
from frognano.datasets.source import DatasetSource
from frognano.datasets.workspace import task_workspace, workspace_bytes

PREFIX = "local:"
VERIFIER_KINDS = ("harbor", "unity")
# Larger workspaces are copied in by the runtime instead of a setup command.
INLINE_WORKSPACE_BYTES = 4 * 1024 * 1024
STAGING = "/tmp/frognano-workspace"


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
        task["verifier_kind"] = verifier_kind(task_dir)
        workspace = task_workspace(task_dir).path
        if workspace.is_dir():
            repo_path = str(task["repo_path"])
            if workspace_bytes(workspace) <= INLINE_WORKSPACE_BYTES:
                command = _unpack_command(workspace, repo_path)
            else:
                task["copy_in"] = _copy_in(workspace)
                command = _merge_command(STAGING, repo_path)
            task["setup_commands"] = [*task["setup_commands"], command]
        tasks.append(task)
        if limit is not None and len(tasks) >= limit:
            break
    if selected:
        missing = selected - {task["instance_id"] for task in tasks}
        if missing:
            raise ValueError(f"unknown task IDs: {sorted(missing)}")
    return tasks


def verifier_kind(task_dir: Path) -> str:
    """`[verifier] kind` of a task.toml: "harbor" (tests/test.sh) or "unity"."""
    with (task_dir / "task.toml").open("rb") as stream:
        verifier = tomllib.load(stream).get("verifier") or {}
    kind = str(verifier.get("kind") or "harbor").strip().lower()
    if kind not in VERIFIER_KINDS:
        raise ValueError(
            f"Harbor task {task_dir.name}: unknown verifier kind {kind!r}; "
            f"known: {list(VERIFIER_KINDS)}"
        )
    return kind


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


def _copy_in(workspace: Path) -> list[dict[str, str]]:
    """One runtime copy per top-level entry, so one can be left out."""
    return [
        {
            "source": str(entry),
            "destination": f"{STAGING}/{entry.name}",
            "workspace_path": entry.name,
        }
        for entry in sorted(workspace.iterdir())
        if entry.name != "__pycache__"
    ]


def _merge_command(staging: str, repo_path: str) -> str:
    """Merge the copied-in workspace into the workdir, as the inline unpack
    would: into what is there (Assets/ may be a bind mount), never replacing it."""
    stage, repo = shlex.quote(staging), shlex.quote(repo_path)
    return (
        f"set -o pipefail && mkdir -p {repo} {stage} && "
        f"tar -C {stage} -cf - . | tar -xf - --no-same-owner -C {repo} && "
        f"rm -rf -- {stage}"
    )
