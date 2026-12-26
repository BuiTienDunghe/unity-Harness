"""v8-clean (unity.fresh_attempt_warm_reset): fast in-place Assets/ reset between attempts.

In v7, every fresh_attempt tore down the Docker container and stopped/restarted the Unity Editor
(~150 s cold start each time). Most retries only changed a handful of files under Assets/.

`AssetsSnapshot` records the initial state of `workspace / "Assets"` (excluding `Assets/Tests`,
which is read-only) once when the session starts. Between attempts, `restore()` writes back every
modified or deleted file byte-for-byte and removes any files created by the agent, so the running
Unity Editor only needs a fast `refresh_unity` + scene reload (~5-15 s) instead of a 150 s reboot.
"""

from __future__ import annotations

import logging
import os
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_MAX_FILE_BYTES = 16_000_000
_MAX_TOTAL_BYTES = 250_000_000
_SKIP_PARTS = frozenset({"Tests"})


def _is_under_tests(rel: str) -> bool:
    parts = Path(rel).parts
    return len(parts) >= 2 and parts[0] == "Assets" and parts[1] in _SKIP_PARTS


class AssetsSnapshot:
    """In-memory byte snapshot of `Assets/` (excluding `Assets/Tests`) for warm retry resets."""

    def __init__(self, project: Path) -> None:
        self.project = Path(project)
        self.files: dict[str, bytes] = {}
        self.captured = False
        self.overflow = False

    def capture(self) -> bool:
        """Capture all files under Assets/ (excluding Assets/Tests). Returns True on success."""
        assets_dir = self.project / "Assets"
        if not assets_dir.is_dir():
            return False
        files: dict[str, bytes] = {}
        total = 0
        for root, dirs, names in os.walk(assets_dir):
            root_path = Path(root)
            rel_root = root_path.relative_to(self.project).as_posix()
            if rel_root == "Assets":
                dirs[:] = [d for d in dirs if d not in _SKIP_PARTS]
            for name in names:
                full = root_path / name
                rel = full.relative_to(self.project).as_posix()
                if _is_under_tests(rel):
                    continue
                try:
                    size = full.stat().st_size
                except OSError:
                    continue
                if size > _MAX_FILE_BYTES or total + size > _MAX_TOTAL_BYTES:
                    self.overflow = True
                    logger.warning(
                        "warm_reset: Assets/ snapshot exceeded size limit at %s", rel
                    )
                    return False
                try:
                    data = full.read_bytes()
                except OSError:
                    continue
                files[rel] = data
                total += len(data)
        self.files = files
        self.captured = True
        self.overflow = False
        return True

    def restore(self) -> dict[str, Any]:
        """Restore Assets/ in place to the captured snapshot.

        Returns stats: {"ok", "restored", "recreated", "removed", "cs_changed", "sec"}.
        """
        started = time.monotonic()
        if not self.captured:
            return {
                "ok": False,
                "restored": 0,
                "recreated": 0,
                "removed": 0,
                "cs_changed": False,
                "sec": 0.0,
            }
        assets_dir = self.project / "Assets"
        restored = 0
        recreated = 0
        removed = 0
        cs_changed = False

        # 1. Remove files created by the agent under Assets/ (excluding Assets/Tests).
        current_files: set[str] = set()
        for root, dirs, names in os.walk(assets_dir):
            root_path = Path(root)
            rel_root = root_path.relative_to(self.project).as_posix()
            if rel_root == "Assets":
                dirs[:] = [d for d in dirs if d not in _SKIP_PARTS]
            for name in names:
                full = root_path / name
                rel = full.relative_to(self.project).as_posix()
                if _is_under_tests(rel):
                    continue
                current_files.add(rel)
                if rel not in self.files:
                    try:
                        full.unlink()
                        removed += 1
                        if rel.lower().endswith(".cs"):
                            cs_changed = True
                    except OSError:
                        logger.warning("warm_reset: could not remove %s", rel, exc_info=True)
                        return {
                            "ok": False,
                            "restored": restored,
                            "recreated": recreated,
                            "removed": removed,
                            "cs_changed": cs_changed,
                            "sec": round(time.monotonic() - started, 2),
                        }

        # 2. Restore modified files and recreate deleted files.
        for rel, original in self.files.items():
            full = self.project / rel
            if rel not in current_files or not full.is_file():
                try:
                    full.parent.mkdir(parents=True, exist_ok=True)
                    full.write_bytes(original)
                    recreated += 1
                    if rel.lower().endswith(".cs"):
                        cs_changed = True
                except OSError:
                    logger.warning("warm_reset: could not recreate %s", rel, exc_info=True)
                    return {
                        "ok": False,
                        "restored": restored,
                        "recreated": recreated,
                        "removed": removed,
                        "cs_changed": cs_changed,
                        "sec": round(time.monotonic() - started, 2),
                    }
                continue
            try:
                now = full.read_bytes()
            except OSError:
                now = None
            if now != original:
                try:
                    full.write_bytes(original)
                    restored += 1
                    if rel.lower().endswith(".cs"):
                        cs_changed = True
                except OSError:
                    logger.warning("warm_reset: could not restore %s", rel, exc_info=True)
                    return {
                        "ok": False,
                        "restored": restored,
                        "recreated": recreated,
                        "removed": removed,
                        "cs_changed": cs_changed,
                        "sec": round(time.monotonic() - started, 2),
                    }

        return {
            "ok": True,
            "restored": restored,
            "recreated": recreated,
            "removed": removed,
            "cs_changed": cs_changed,
            "sec": round(time.monotonic() - started, 2),
        }
