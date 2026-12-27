"""vf-hehe (warm start with pretest verification): reuse the running Unity Editor on retry.

Combines v8-clean's fast in-place Assets/ restore with strict byte-content verification and
a mandatory pretest check on the next attempt. If anything does not match the initial state,
raises `ColdStartNeeded` so the runner falls back to a clean Editor start.
"""

from __future__ import annotations

import logging
import os
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

FROZEN = ("Packages", "ProjectSettings")
SCRIPTS = (".cs", ".asmdef", ".asmref")
MAX_KEPT_BYTES = 64_000_000
WRITE_TRIES = 10
PASSES = 5
RESET_MAX_SEC = 240.0


class ColdStartNeeded(RuntimeError):
    """The running Editor cannot be safely reused for the next attempt."""


def _walk(root: Path) -> dict[str, tuple[int, int]]:
    out = {}
    for folder, _, names in os.walk(root):
        for name in names:
            if name.startswith("InitTestScene"):
                continue
            path = Path(folder) / name
            stat = path.stat()
            out[path.relative_to(root).as_posix()] = (stat.st_size, stat.st_mtime_ns)
    return out


def _folders(root: Path) -> set[str]:
    return {
        (Path(folder) / name).relative_to(root).as_posix()
        for folder, names, _ in os.walk(root)
        for name in names
    }


@dataclass
class StartState:
    project: Path
    source: Path
    files: dict[str, tuple[int, int]]
    folders: set[str]
    kept: dict[str, bytes]
    frozen: dict[str, bytes]

    @classmethod
    def take(cls, project: Path, source: Path) -> "StartState":
        assets, given = project / "Assets", source / "Assets"
        files, before, kept, total = _walk(assets), _walk(given), {}, 0
        for rel, stat in files.items():
            if before.get(rel) != stat:
                kept[rel] = (assets / rel).read_bytes()
                total += len(kept[rel])
                if total > MAX_KEPT_BYTES:
                    raise ColdStartNeeded("Unity has written too many files itself")
        return cls(project, source, files, _folders(assets), kept, cls._frozen(project))

    @staticmethod
    def _frozen(project: Path) -> dict[str, bytes]:
        out = {}
        for name in FROZEN:
            for rel in _walk(project / name) if (project / name).is_dir() else ():
                out[f"{name}/{rel}"] = (project / name / rel).read_bytes()
        return out

    def restore(self, sleep: Callable[[float], None] = time.sleep) -> tuple[int, bool]:
        """Restore every file under Assets/ by content; returns `(files_restored, had_script)`."""
        if self._frozen(self.project) != self.frozen:
            raise ColdStartNeeded("project settings or packages have changed")
        done: set[str] = set()
        found: set[str] = set()
        for attempt in range(PASSES):
            if attempt:
                sleep(0.5)
            found = set()
            try:
                self._pass(found, sleep)
            except OSError:
                done |= found
                continue
            if not found:
                return sum(not rel.endswith("/") for rel in done), any(
                    rel.lower().endswith(SCRIPTS) for rel in done
                )
            done |= found
        raise ColdStartNeeded(
            f"files keep changing: {', '.join(sorted(found)[:3]) or 'not readable'}"
        )

    def _pass(self, done: set[str], sleep: Callable[[float], None]) -> None:
        assets = self.project / "Assets"
        now = _walk(assets)
        for rel in sorted({*now, *self.files}):
            if now.get(rel) == self.files.get(rel):
                continue
            path = assets / rel
            if rel not in self.files:
                self._retry(lambda path=path: path.unlink(missing_ok=True), sleep)
            else:
                data = self.kept[rel] if rel in self.kept else (self.source / "Assets" / rel).read_bytes()
                if rel in now and path.read_bytes() == data:
                    self._remember(path, rel)
                    continue
                path.parent.mkdir(parents=True, exist_ok=True)
                self._retry(lambda path=path, data=data: path.write_bytes(data), sleep)
                self._remember(path, rel, data)
            done.add(rel)
        for rel in sorted(_folders(assets) - self.folders, key=len, reverse=True):
            done.add(rel + "/")
            try:
                (assets / rel).rmdir()
            except OSError:
                continue
        for rel in sorted(self.folders - _folders(assets)):
            (assets / rel).mkdir(parents=True, exist_ok=True)
            done.add(rel + "/")

    def _remember(self, path: Path, rel: str, data: bytes | None = None) -> None:
        stat = path.stat()
        self.files[rel] = (stat.st_size, stat.st_mtime_ns)
        if data is not None:
            self.kept.setdefault(rel, data)

    @staticmethod
    def _retry(action: Callable[[], Any], sleep: Callable[[float], None]) -> None:
        for attempt in range(WRITE_TRIES):
            try:
                action()
                return
            except OSError as exc:
                if attempt == WRITE_TRIES - 1:
                    raise ColdStartNeeded(f"a file could not be put back: {exc}") from exc
                sleep(0.3)


@dataclass
class Handover:
    session: Any
    start: StartState
    first_run: tuple[int, tuple[str, ...]]
    stats: list[dict[str, Any]] = field(default_factory=list)


def first_run(toolbox: Any, mode: str) -> tuple[int, tuple[str, ...]] | None:
    found = (getattr(toolbox, "last_full", None) or {}).get(mode)
    if not found or found.get("failing") is None or not found.get("total"):
        return None
    return int(found["total"]), tuple(found["failing"])
