"""v61 (unity.green_minimality): changes that the green visible tests do not need.

The v6 held-out run left earlier C# hacks in place after the real fix; the visible tests went
green, the pass note said "finish", and the hidden suite failed. With the flag on, the first
full run in which every visible test passes and at least two files differ from the episode's
start is followed (on the host workspace, no new tool) by one extra run per changed file F
(at most three, C# first) with F's original text put back. Where the tests still pass, F's
edits are not needed and the run's result says so.

The originals are a snapshot of the text files under Assets/ taken when the toolbox is
prepared, so Edit, Write, Bash and manage_* changes are all seen. Whatever happens, every file
ends exactly as the agent left it (bytes compared on restore).
"""

from __future__ import annotations

import logging
import os
import time
from collections.abc import Callable
from pathlib import Path

logger = logging.getLogger(__name__)

TEXT_SUFFIXES = frozenset(
    {
        ".cs",
        ".prefab",
        ".unity",
        ".asset",
        ".anim",
        ".mat",
        ".controller",
        ".overridecontroller",
        ".shader",
        ".cginc",
        ".asmdef",
        ".json",
        ".txt",
        ".physicsmaterial2d",
        ".physicmaterial",
    }
)
MAX_FILE_BYTES = 8_000_000
MAX_TOTAL_BYTES = 200_000_000
MAX_FILES = 3
BUDGET_SEC = 900.0
MIN_CHANGED = 2


def note_for(files: list[str]) -> str:
    """The line that goes under the run's result (files: project-relative paths)."""
    names = [Path(f).name for f in files]
    if len(names) == 1:
        return (
            f"[harness] The visible tests also pass without your changes to {names[0]}. "
            f"Those changes are not needed: undo them (restore the original {names[0]}) "
            "before you finish."
        )
    listed = ", ".join(names)
    return (
        f"[harness] The visible tests also pass without your changes to each of these files "
        f"(tried one at a time): {listed}. Those changes are not needed: undo them (restore "
        "the original files) before you finish."
    )


class GreenMinimality:
    def __init__(
        self,
        project: Path,
        probe: Callable[[str], bool],
        resync: Callable[[], None],
        *,
        max_files: int = MAX_FILES,
        budget_sec: float = BUDGET_SEC,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.project = Path(project)
        self.root = self.project / "Assets"
        self.probe = probe  # mode -> True when every visible test passes
        self.resync = resync  # make the Editor import the files as they are now
        self.max_files = max_files
        self.budget_sec = budget_sec
        self.clock = clock
        self.originals: dict[str, bytes] | None = None
        self.done = False
        self.stats: dict[str, object] = {
            "checked": False,
            "changed_files": 0,
            "probes": 0,
            "unneeded": [],
            "errors": 0,
        }

    # --- snapshot ----------------------------------------------------------------

    def _files(self) -> dict[str, Path]:
        out: dict[str, Path] = {}
        if not self.root.is_dir():
            return out
        tests = os.path.normcase(str(self.root / "Tests"))
        for base, dirs, names in os.walk(self.root):
            if os.path.normcase(base) == tests:
                dirs.clear()
                continue
            for name in names:
                if os.path.splitext(name)[1].lower() in TEXT_SUFFIXES:
                    full = Path(base) / name
                    out[full.relative_to(self.project).as_posix()] = full
        return out

    def snapshot(self) -> None:
        """Remember the text of the project's files now (the faulted project, before the agent)."""
        if self.originals is not None:
            return
        taken: dict[str, bytes] = {}
        total = 0
        try:
            for rel, path in self._files().items():
                try:
                    if path.stat().st_size > MAX_FILE_BYTES:
                        continue
                    data = path.read_bytes()
                except OSError:
                    continue
                total += len(data)
                if total > MAX_TOTAL_BYTES:
                    logger.warning("green_minimality: snapshot over the size limit, off")
                    taken = {}
                    break
                taken[rel] = data
        except Exception:  # noqa: BLE001 - a hint must never break the episode
            logger.warning("green_minimality: snapshot failed", exc_info=True)
            taken = {}
        self.originals = taken

    def changed(self) -> dict[str, tuple[bytes | None, bytes | None]]:
        """rel -> (original, current); None = created (no original) or deleted (no current)."""
        if not self.originals:
            return {}
        now = self._files()
        out: dict[str, tuple[bytes | None, bytes | None]] = {}
        for rel, path in now.items():
            original = self.originals.get(rel)
            try:
                if original is None:
                    if path.stat().st_size <= MAX_FILE_BYTES:
                        out[rel] = (None, path.read_bytes())
                    continue
                current = path.read_bytes()
            except OSError:
                continue
            if current != original:
                out[rel] = (original, current)
        for rel, original in self.originals.items():
            if rel not in now:
                out[rel] = (original, None)
        return out

    # --- the check ---------------------------------------------------------------

    def check(self, mode: str) -> list[str]:
        """Files whose edits are not needed for the green run, or []. Runs at most once, at the
        first green run with at least two changed files."""
        if self.done or self.originals is None:
            return []
        try:
            changed = self.changed()
        except Exception:  # noqa: BLE001
            logger.warning("green_minimality: could not list changes", exc_info=True)
            return []
        if len(changed) < MIN_CHANGED:
            return []
        self.done = True
        self.stats["checked"] = True
        self.stats["changed_files"] = len(changed)
        candidates = sorted(
            (rel for rel, (old, new) in changed.items() if old is not None and new is not None),
            key=lambda rel: (not rel.lower().endswith(".cs"), rel),
        )[: self.max_files]
        unneeded: list[str] = []
        started = self.clock()
        try:
            for rel in candidates:
                if self.stats["probes"] and self.clock() - started > self.budget_sec:
                    break
                original, current = changed[rel]
                assert original is not None and current is not None
                path = self.project / rel
                try:
                    self.stats["probes"] = int(self.stats["probes"]) + 1  # type: ignore[call-overload]
                    path.write_bytes(original)
                    self.resync()
                    if self.probe(mode):
                        unneeded.append(rel)
                except Exception:  # noqa: BLE001 - no note for this file
                    self.stats["errors"] = int(self.stats["errors"]) + 1  # type: ignore[call-overload]
                    logger.warning("green_minimality: probe of %s failed", rel, exc_info=True)
                finally:
                    self._put_back(path, current)
        finally:
            try:
                self.resync()
            except Exception:  # noqa: BLE001
                logger.warning("green_minimality: final resync failed", exc_info=True)
        self.stats["unneeded"] = list(unneeded)
        return unneeded

    @staticmethod
    def _put_back(path: Path, current: bytes) -> None:
        for _ in range(3):
            try:
                path.write_bytes(current)
                if path.read_bytes() == current:
                    return
            except OSError:
                logger.warning("green_minimality: restoring %s failed, retrying", path)
                time.sleep(0.2)
        logger.error("green_minimality: could not restore %s", path)
