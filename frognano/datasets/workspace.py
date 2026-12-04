"""Task workspaces: a task's own `workspace/`, or a shared base project plus an overlay.

A local Harbor task gives its agent a project folder. A small task carries all
of it in `workspace/` (the coin-arena tasks). A task on a large project names a
base project instead, in `workspace.json` beside `workspace/`:

    {
      "base": "games/redrunner",
      "deleted": ["Assets/Scripts/Old.cs", "Assets/Scripts/Old.cs.meta"],
      "project": "redrunner"
    }

base      the base project folder: an absolute path, or a path relative to the
          repository (it is looked up in each folder above the task, nearest first)
deleted   optional: files or folders of the base that the task does not have
project   optional: the project's name, `{project}` in Library seed paths
          (default: the name of the base folder)

`workspace/` then holds only the files that differ from the base, and may be
absent. `task_workspace` builds the full folder (the base, minus `deleted`, plus
`workspace/`) once, in a cache keyed by a hash of all three, and every consumer
reads that folder: the container, the Leaf-Unity session, the Unity evaluator and
the reference solution. Folders that Unity, an IDE or Git generate (Library,
Temp, Logs, obj, UserSettings, .git, ...) are never taken from the base.

The cache is $FROGNANO_WORKSPACE_CACHE, by default ~/.cache/frognano/workspaces.
A task with a full `workspace/` and no `workspace.json` is used as it is.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import threading
import time
import uuid
from collections.abc import Collection, Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

WORKSPACE_FILE = "workspace.json"
OVERLAY_DIR = "workspace"
CACHE_ENV = "FROGNANO_WORKSPACE_CACHE"
DEFAULT_CACHE = "~/.cache/frognano/workspaces"
MANIFEST = "manifest.json"
PROJECT_PLACEHOLDER = "{project}"

_FORMAT = 1
_KEYS = frozenset({"base", "deleted", "project"})
# Made by Unity, an IDE or Git at the top of a project; never part of a base.
GENERATED = frozenset(
    {"Library", "Temp", "Logs", "obj", "UserSettings", ".git", ".vs", ".idea"}
)
_GENERATED_SUFFIXES = (".csproj", ".sln")
_ANYWHERE = frozenset({"__pycache__"})
_PROJECT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")

_digests: dict[tuple[str, str], str] = {}
_digests_lock = threading.Lock()


class WorkspaceError(ValueError):
    """A task's workspace.json is malformed or names something that is not there."""


@dataclass(frozen=True)
class WorkspaceSpec:
    """What a task's workspace.json says."""

    base: Path
    deleted: tuple[str, ...]
    project: str
    overlay: Path


@dataclass(frozen=True)
class TaskWorkspace:
    """The full workspace of a task.

    key is the content hash of base, overlay and deletions; None for a task
    that carries its whole workspace/ (it is then `path` itself).
    """

    path: Path
    key: str | None
    project: str

    @property
    def based(self) -> bool:
        return self.key is not None


def workspace_spec(task_dir: Path) -> WorkspaceSpec | None:
    """The task's workspace.json, checked; None if the task has none."""
    task_dir = Path(task_dir)
    path = task_dir / WORKSPACE_FILE
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise WorkspaceError(f"{path}: {exc}") from exc
    if not isinstance(data, dict):
        raise WorkspaceError(f"{path}: expected a JSON object")
    unknown = sorted(set(data) - _KEYS)
    if unknown:
        raise WorkspaceError(f"{path}: unknown keys {unknown}; known: {sorted(_KEYS)}")
    base_value = data.get("base")
    if not isinstance(base_value, str) or not base_value.strip():
        raise WorkspaceError(f"{path}: 'base' must name the base project folder")
    base = _find_base(task_dir, base_value.strip(), path)
    deleted_value = data.get("deleted") or []
    if not isinstance(deleted_value, list) or not all(
        isinstance(item, str) for item in deleted_value
    ):
        raise WorkspaceError(f"{path}: 'deleted' must be a list of paths")
    deleted = tuple(sorted({relative_path(item, path) for item in deleted_value}))
    for item in deleted:
        if item.split("/", 1)[0] in GENERATED or not (base / item).exists():
            raise WorkspaceError(
                f"{path}: deleted path is not in the base project: {item}"
            )
    project = data.get("project") or base.name
    if not isinstance(project, str) or not _PROJECT_NAME.fullmatch(project):
        raise WorkspaceError(f"{path}: 'project' must be a plain name, got {project!r}")
    return WorkspaceSpec(
        base=base, deleted=deleted, project=project, overlay=task_dir / OVERLAY_DIR
    )


def task_workspace(task_dir: Path, *, cache_root: Path | None = None) -> TaskWorkspace:
    """The task's full workspace folder, built and cached if it has a base."""
    task_dir = Path(task_dir)
    spec = workspace_spec(task_dir)
    if spec is None:
        return TaskWorkspace(task_dir / OVERLAY_DIR, None, _set_name(task_dir))
    key = _key(spec)
    root = Path(cache_root or os.environ.get(CACHE_ENV) or DEFAULT_CACHE).expanduser()
    folder = root / f"{spec.project}-{key[:20]}"
    if not (folder / MANIFEST).is_file():
        _build(spec, key, folder)
    return TaskWorkspace(folder / OVERLAY_DIR, key, spec.project)


def project_name(task_dir: Path) -> str:
    """`{project}` for this task: its base project's name, or for a task with
    its own full workspace/, the name of the task set (the parent folder)."""
    spec = workspace_spec(Path(task_dir))
    return spec.project if spec is not None else _set_name(Path(task_dir))


# Library/Bee is Unity's script build state: the build graph of the project that
# made the seed, with that project's absolute paths. Reused in another folder, it
# lets Unity rebuild the assembly of a changed script without its MonoScripts, so
# every component of that script loads as "missing" (found 2026-12-04: one comment
# line added to RedRunner's Saw.cs left all 37 saws without their script; Library
# copied without Bee, or opened once in its new folder first, did not). Without Bee
# the first Editor run does a full script build, about 6 s for RedRunner.
SEED_SKIP = frozenset({"Bee"})


def copy_library_seed(source: Path, dest: Path) -> None:
    """Copy a Library to or from a seed, leaving out the top-level `Bee` folder."""
    root = Path(source).resolve()

    def ignore(folder: str, names: list[str]) -> list[str]:
        if Path(folder).resolve() != root:
            return []
        return [name for name in names if name in SEED_SKIP]

    shutil.copytree(source, dest, ignore=ignore)


def library_seed_for(seed: Path | None, task_dir: Path) -> Path | None:
    """A configured Library seed path with `{project}` filled in for this task."""
    if seed is None or PROJECT_PLACEHOLDER not in str(seed):
        return seed
    return Path(str(seed).replace(PROJECT_PLACEHOLDER, project_name(task_dir)))


def workspace_bytes(folder: Path) -> int:
    """Total size of the files a workspace would ship."""
    return sum(
        (folder / relative).stat().st_size
        for relative, is_dir in walk_tree(folder, skip_anywhere=_ANYWHERE)
        if not is_dir
    )


# --- trees ---------------------------------------------------------------------


def walk_tree(
    root: Path,
    *,
    skip_top: Collection[str] = (),
    skip_suffixes: tuple[str, ...] = (),
    skip_anywhere: Collection[str] = (),
) -> Iterator[tuple[str, bool]]:
    """(posix path relative to root, is a folder) of everything under root,
    sorted, parents before children. Symbolic links to folders are not entered."""
    for current, dirs, files in os.walk(root):
        here = Path(current).relative_to(root)
        top = here == Path(".")

        def skipped(name: str) -> bool:
            return name in skip_anywhere or (
                top and (name in skip_top or name.endswith(skip_suffixes))
            )

        dirs[:] = sorted(name for name in dirs if not skipped(name))
        for name in dirs:
            yield (here / name).as_posix(), True
        for name in sorted(files):
            if not skipped(name):
                yield (here / name).as_posix(), False


def apply_overlay(
    dest: Path,
    overlay: Path | None,
    *,
    deleted: Iterable[str] = (),
    skip_top: Collection[str] = (),
) -> None:
    """Remove `deleted` (paths relative to dest) from dest, then copy every
    file of `overlay` over it. A file replaces a folder of the same name and
    the other way round."""
    for relative in deleted:
        delete(dest / relative_path(relative, dest))
    if overlay is None or not overlay.is_dir():
        return
    for relative, is_dir in walk_tree(
        overlay, skip_top=skip_top, skip_anywhere=_ANYWHERE
    ):
        target = dest / relative
        if is_dir:
            if target.exists() and not target.is_dir():
                target.unlink()
            target.mkdir(parents=True, exist_ok=True)
            continue
        if target.is_dir() and not target.is_symlink():
            shutil.rmtree(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(overlay / relative, target)


def delete(path: Path) -> None:
    """Remove a file or folder; nothing there is fine."""
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    elif path.exists() or path.is_symlink():
        path.unlink()


def relative_path(value: str, where: object = "") -> str:
    """A safe relative path in posix form, or WorkspaceError."""
    path = PurePosixPath(str(value).replace("\\", "/"))
    if (
        not str(value).strip()
        or path.is_absolute()
        or ":" in path.parts[0]
        or any(part in ("..", ".") for part in path.parts)
    ):
        raise WorkspaceError(
            f"{where}: not a relative path inside the project: {value!r}"
        )
    return path.as_posix()


# --- building ------------------------------------------------------------------


def _set_name(task_dir: Path) -> str:
    return task_dir.resolve().parent.name


def _find_base(task_dir: Path, value: str, where: Path) -> Path:
    candidate = Path(value).expanduser()
    if candidate.is_absolute():
        options = [candidate]
    else:
        options = [folder / candidate for folder in task_dir.resolve().parents]
    for option in options:
        if option.is_dir():
            return option.resolve()
    raise WorkspaceError(
        f"{where}: base project {value!r} not found "
        f"(looked in every folder above {task_dir})"
    )


def _project_files(root: Path) -> Iterator[tuple[str, bool]]:
    return walk_tree(
        root,
        skip_top=GENERATED,
        skip_suffixes=_GENERATED_SUFFIXES,
        skip_anywhere=_ANYWHERE,
    )


def _tree_digest(root: Path) -> str | None:
    """Content hash of a project tree; computed once per process while the
    files' sizes and modification times stay the same."""
    if not root.is_dir():
        return None
    entries = list(_project_files(root))
    stamp = hashlib.sha256()
    for relative, is_dir in entries:
        if not is_dir:
            info = (root / relative).stat()
            stamp.update(f"{relative}\0{info.st_size}\0{info.st_mtime_ns}\n".encode())
        else:
            stamp.update(f"{relative}/\n".encode())
    memo = (str(root.resolve()), stamp.hexdigest())
    with _digests_lock:
        known = _digests.get(memo)
    if known is not None:
        return known
    digest = hashlib.sha256()
    for relative, is_dir in entries:
        if is_dir:
            digest.update(f"D {relative}\n".encode())
        else:
            digest.update(f"F {relative} {_file_digest(root / relative)}\n".encode())
    value = digest.hexdigest()
    with _digests_lock:
        _digests[memo] = value
    return value


def _file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _key(spec: WorkspaceSpec) -> str:
    payload = {
        "format": _FORMAT,
        "base": _tree_digest(spec.base),
        "overlay": _tree_digest(spec.overlay),
        "deleted": list(spec.deleted),
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def _build(spec: WorkspaceSpec, key: str, folder: Path) -> None:
    """Build in a private folder beside the cache entry, then move it in.

    The manifest is written last, so an entry with a manifest is complete. Two
    builders of the same entry (threads or processes) both build; the second to
    finish finds the entry there and drops its own copy.
    """
    folder.parent.mkdir(parents=True, exist_ok=True)
    stage = folder.parent / f".{folder.name}.{uuid.uuid4().hex[:8]}.tmp"
    try:
        workspace = stage / OVERLAY_DIR
        workspace.mkdir(parents=True)
        for relative, is_dir in _project_files(spec.base):
            if is_dir:
                (workspace / relative).mkdir()
            else:
                shutil.copy2(spec.base / relative, workspace / relative)
        apply_overlay(workspace, spec.overlay, deleted=spec.deleted)
        manifest = {
            "format": _FORMAT,
            "key": key,
            "base": str(spec.base),
            "project": spec.project,
            "deleted": list(spec.deleted),
            "overlay": str(spec.overlay) if spec.overlay.is_dir() else None,
        }
        (stage / MANIFEST).write_text(
            json.dumps(manifest, indent=1) + "\n", encoding="utf-8", newline="\n"
        )
        _publish(stage, folder)
    finally:
        if stage.exists():
            shutil.rmtree(stage, ignore_errors=True)


def _publish(stage: Path, folder: Path, attempts: int = 5) -> None:
    for attempt in range(attempts):
        try:
            stage.rename(folder)
            return
        except OSError:
            if (folder / MANIFEST).is_file():
                return  # built by someone else meanwhile
            if folder.exists():
                shutil.rmtree(folder, ignore_errors=True)  # an incomplete entry
            if attempt == attempts - 1:
                raise
            time.sleep(0.2)  # Windows: a scanner may still hold a new file
