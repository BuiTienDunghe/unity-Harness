"""The text of the turn being generated, for a viewer that polls a file.

LiveText writes what has streamed so far to one JSON file, at most once per
`every_sec`. It only reads from the stream; it never changes what the model
sees or any result of a run, and no failure here may reach the run.
"""

from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path

logger = logging.getLogger(__name__)

TAIL_CHARS = 6000


class LiveText:
    def __init__(self, path: str | os.PathLike[str], every_sec: float = 0.4) -> None:
        self.path = Path(path)
        self.tmp = self.path.with_name(f".{self.path.name}.tmp")
        self.every_sec = every_sec
        self._last: float | None = None

    def due(self) -> bool:
        """Cheap test: is a write allowed now? Join the parts only when it is true."""
        return self._last is None or time.monotonic() - self._last >= self.every_sec

    def update(self, turn: int, think: str, say: str, tool: str) -> None:
        if not self.due():
            return
        # Count the try even when it fails, so a failing writer is not tried at every chunk.
        self._last = time.monotonic()
        try:
            record = {
                "turn": turn,
                "think": think[-TAIL_CHARS:],
                "say": say[-TAIL_CHARS:],
                "tool": tool,
                "chars": len(think) + len(say),
                "at": time.time(),
            }
            self.tmp.write_text(
                json.dumps(record, ensure_ascii=False), encoding="utf-8", newline="\n"
            )
            # PermissionError on Windows while a reader has the file open: the next update tries again.
            os.replace(self.tmp, self.path)
        except Exception:  # noqa: BLE001
            logger.debug("live text not written: %s", self.path, exc_info=True)

    def clear(self) -> None:
        for path in (self.path, self.tmp):
            try:
                path.unlink(missing_ok=True)
            except Exception:  # noqa: BLE001
                logger.debug("live text not removed: %s", path, exc_info=True)
