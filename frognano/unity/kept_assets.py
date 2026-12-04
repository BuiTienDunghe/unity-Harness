"""The final Assets/ of an episode, kept for grading: all of it, or what changed.

A task with its own full workspace/ (coin-arena) keeps a full copy of Assets/,
as every run so far has. A task on a shared base project
(frognano/datasets/workspace.py) keeps only the files that differ from its
materialized workspace, plus what was deleted, so that thousands of episodes
on a large project do not each store tens of megabytes:

    assets_seed-<n>/
      .frognano-assets-diff.json    the marker: {"format": 1, "workspace": <key>,
                                    "deleted": [...], "added_dirs": [...], ...}
      Scripts/Player.cs             every changed or added file, at its path
                                    under Assets/

Unity ignores names that start with a dot, and nothing reads a kept folder as
a project without `restore_assets`, which gives the full Assets/ back from
either kind. The marker names the workspace it was taken against (the
content hash); rebuilding against a different one is refused, because the
result would not be what the agent left.
"""

from __future__ import annotations

import filecmp
import json
import os
import shutil
import time
import uuid
from pathlib import Path
from typing import Any

from frognano.datasets.workspace import (
    apply_overlay,
    delete,
    relative_path,
    task_workspace,
    walk_tree,
)

MARKER = ".frognano-assets-diff.json"
_FORMAT = 1


def is_diff(kept: Path) -> bool:
    return (kept / MARKER).is_file()


def diff_base(task_dir: Path) -> tuple[Path, str] | None:
    """(materialized Assets/, workspace key) to keep a diff against, or None
    when the task keeps full copies (it has no base project)."""
    workspace = task_workspace(task_dir)
    if workspace.key is None:
        return None
    return workspace.path / "Assets", workspace.key


def keep_assets(
    source: Path,
    dest: Path,
    *,
    base: Path | None = None,
    key: str | None = None,
) -> None:
    """Replace `dest` with the Assets folder `source`: a full copy, or with
    `base` only what differs from it.

    The copy is made beside `dest` and moved into place, so `dest` is either
    whole or absent (an earlier copy is removed first, never left behind as
    if it were this one). Raises on failure.
    """
    if not source.is_dir():
        raise FileNotFoundError(f"no Assets folder to keep: {source}")
    if base is not None and key is None:
        raise ValueError("a diff needs the key of the workspace it is taken against")
    dest.parent.mkdir(parents=True, exist_ok=True)
    delete(dest)
    stage = dest.parent / f".{dest.name}.{uuid.uuid4().hex[:8]}.tmp"
    try:
        if base is None:
            # A marker the agent wrote at the top would make it look like a diff.
            shutil.copytree(source, stage, ignore=_marker_at(source))
        else:
            _write_diff(source, base, stage, key or "")
        _move(stage, dest)
    finally:
        if stage.exists():
            shutil.rmtree(stage, ignore_errors=True)


def restore_assets(
    kept: Path,
    dest: Path,
    *,
    base: Path | None,
    key: str | None,
) -> None:
    """Write the full Assets/ of a kept folder to `dest` (which must not exist).

    A full copy is copied. A diff is applied to `base`, the materialized
    workspace's Assets/, whose `key` must be the one the diff was taken against.
    """
    if dest.exists():
        raise FileExistsError(f"restore destination already exists: {dest}")
    if not is_diff(kept):
        shutil.copytree(kept, dest)
        return
    marker = read_marker(kept)
    if base is None or key is None:
        raise ValueError(
            f"{kept} holds only the files that changed, but its task has no base "
            "project to apply them to"
        )
    if marker.get("workspace") != key:
        raise ValueError(
            f"{kept} was kept against workspace {str(marker.get('workspace'))[:12]}, "
            f"but the task's workspace is now {key[:12]}: the base project or the "
            "task changed since the episode ran"
        )
    shutil.copytree(base, dest)
    apply_overlay(
        dest,
        kept,
        deleted=[relative_path(p, kept) for p in marker.get("deleted") or ()],
        skip_top={MARKER},
    )
    for folder in marker.get("added_dirs") or ():
        (dest / relative_path(folder, kept)).mkdir(parents=True, exist_ok=True)


def restore_task_assets(kept: Path, task_dir: Path, dest: Path) -> None:
    """`restore_assets` against the task's own materialized workspace."""
    workspace = task_workspace(task_dir)
    restore_assets(kept, dest, base=workspace.path / "Assets", key=workspace.key)


def read_marker(kept: Path) -> dict[str, Any]:
    marker = json.loads((kept / MARKER).read_text(encoding="utf-8"))
    if not isinstance(marker, dict) or marker.get("format") != _FORMAT:
        raise ValueError(f"{kept / MARKER}: unknown format")
    return marker


def _move(stage: Path, dest: Path, attempts: int = 5) -> None:
    for attempt in range(attempts):
        try:
            stage.rename(dest)
            return
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(0.2)  # Windows: a scanner may still hold a new file


def _marker_at(top: Path):
    top_path = os.path.normcase(os.path.abspath(top))

    def ignore(folder: str, names: list[str]) -> list[str]:
        if os.path.normcase(os.path.abspath(folder)) == top_path and MARKER in names:
            return [MARKER]
        return []

    return ignore


def _write_diff(final: Path, base: Path, out: Path, key: str) -> None:
    out.mkdir(parents=True)
    changed: list[str] = []
    added_dirs: list[str] = []
    for relative, is_dir in walk_tree(final, skip_top={MARKER}):
        here = base / relative
        if is_dir:
            if not here.is_dir():
                added_dirs.append(relative)
            continue
        if here.is_file() and filecmp.cmp(here, final / relative, shallow=False):
            continue
        target = out / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(final / relative, target)
        changed.append(relative)
    deleted: list[str] = []
    for current, dirs, files in os.walk(base):
        here = Path(current).relative_to(base)
        kept_dirs = []
        for name in sorted(dirs):
            relative = (here / name).as_posix()
            if (final / relative).is_dir():
                kept_dirs.append(name)
            else:
                deleted.append(relative)  # with everything in it
        dirs[:] = kept_dirs
        for name in sorted(files):
            relative = (here / name).as_posix()
            if not (final / relative).is_file():
                deleted.append(relative)
    marker = {
        "format": _FORMAT,
        "workspace": key,
        "changed": len(changed),
        "deleted": sorted(deleted),
        "added_dirs": added_dirs,
    }
    (out / MARKER).write_text(
        json.dumps(marker, indent=1) + "\n", encoding="utf-8", newline="\n"
    )
