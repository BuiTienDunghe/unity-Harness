"""vf-hehe (distilled from v8-final): compact live `[state]` diff block (`unity.state_block`).

Pairs with `loop.context_view: mask` so that even when old `Read` outputs are elided, the
agent always sees a concise ground-truth summary of:
  1. Which project files currently differ from the original project (and which line spans).
  2. Which modified or reverted files have changed on disk since the agent last `Read` them.

Emits nothing when no project file differs from original and no read file went stale.
"""

from __future__ import annotations

import difflib
import hashlib
import os
from pathlib import Path

TEXT_SUFFIXES = frozenset({".cs", ".prefab", ".unity", ".asset", ".controller", ".anim", ".mat"})
MAX_FILE_BYTES = 5_000_000
MAX_TOTAL_BYTES = 32_000_000
MAX_SHOWN_FILES = 6
MAX_DIFF_LINES = 20_000


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _line_spans(before: bytes, after: bytes) -> str:
    old = before.decode("utf-8-sig", "replace").splitlines()
    new = after.decode("utf-8-sig", "replace").splitlines()
    if len(old) + len(new) > MAX_DIFF_LINES:
        return "modified"
    spans: list[str] = []
    for tag, _, _, j1, j2 in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if tag != "equal":
            if j2 > j1 + 1:
                spans.append(f"lines {j1 + 1}-{j2}")
            elif j2 > j1:
                spans.append(f"line {j1 + 1}")
            else:
                spans.append(f"near line {j1 + 1}")
    return ", ".join(spans[:4]) or "modified"


def status_now(first_line: str, observation: str) -> str:
    """What the last run says of the files as they are now. The harness may have put files back after the run (undo_harmful,
    undo_refuted, green_minimality): its first line is then about files that are gone."""
    notes = observation[observation.find("[harness]") :] if "[harness]" in observation else ""
    if "every visible test passes" in notes:
        return "every visible test passes now, after the harness put a change back"
    if "back to the text before" in notes or "back at the original text" in notes:
        return f"{first_line} (before the harness put files back, see its note)"
    return first_line


class StateTracker:
    """Tracks original project text, agent's last-read hashes, and renders compact `[state]` blocks."""

    def __init__(self, project: Path) -> None:
        self.project = Path(project).resolve()
        self._origin: dict[str, bytes] | None = None
        self._last_read: dict[str, str] = {}
        self._stale: set[str] = set()  # of the last run_tests: files that somebody else changed after the agent read them
        self._last_edited_order: list[str] = []
        self.stats: dict[str, int] = {"shown": 0, "stale_warnings": 0}

    def snapshot(self) -> None:
        if self._origin is None:
            self._origin = self._scan()

    def _scan(self) -> dict[str, bytes]:
        assets = self.project / "Assets"
        if not assets.is_dir():
            return {}
        out: dict[str, bytes] = {}
        total = 0
        for folder, dirs, names in os.walk(assets):
            dirs[:] = sorted(d for d in dirs if d != "Tests")
            for name in sorted(names):
                path = Path(folder) / name
                if path.suffix.lower() not in TEXT_SUFFIXES:
                    continue
                try:
                    size = path.stat().st_size
                    if size > MAX_FILE_BYTES or total + size > MAX_TOTAL_BYTES:
                        continue
                    data = path.read_bytes()
                except OSError:
                    continue
                rel = path.relative_to(self.project).as_posix()
                out[rel] = data
                total += len(data)
        return out

    def differs(self) -> bool:
        """Whether a text file of the game is not as it was at the start of the attempt."""
        self.snapshot()
        return self._scan() != self._origin

    def _rel(self, raw_path: str | Path | None) -> str | None:
        if not raw_path:
            return None
        text = str(raw_path).replace("\\", "/").strip()
        if text.startswith("/app/"):
            text = text[5:]
        p = Path(text)
        if p.is_absolute():
            try:
                text = p.resolve().relative_to(self.project).as_posix()
            except ValueError:
                return None
        return text.lstrip("/")

    def mark_read(self, raw_path: str | Path | None) -> None:
        rel = self._rel(raw_path)
        if not rel:
            return
        path = self.project / rel
        if path.is_file():
            try:
                self._last_read[rel] = _digest(path.read_bytes())
                self._stale.discard(rel)
            except OSError:
                pass

    def own_changes(self) -> None:
        """What has changed on disk up to now is the agent's own work and no news to it. Called before a test run, during which
        only the harness and Unity change files, and before a block is shown after a change of the agent's. A file that was
        already changed by somebody else stays marked until it is read again."""
        for rel in self._last_read:
            path = self.project / rel
            if rel in self._stale or not path.is_file():
                continue
            try:
                self._last_read[rel] = _digest(path.read_bytes())
            except OSError:
                continue

    def mark_edited(self, raw_path: str | Path | None) -> None:
        rel = self._rel(raw_path)
        if not rel:
            return
        self._last_edited_order = [r for r in self._last_edited_order if r != rel] + [rel]

    @property
    def edit_order(self) -> list[str]:
        """Files modified by the agent, oldest first (most recently edited last)."""
        return list(self._last_edited_order)

    def render(self, *, test_status: str = "") -> str:
        """Return a concise `[state]` block if any file differs from origin or went stale."""
        if self._origin is None:
            self.snapshot()
        assert self._origin is not None
        now = self._scan()

        modified: list[tuple[str, str]] = []
        for rel in sorted(set(self._origin) | set(now)):
            orig = self._origin.get(rel)
            curr = now.get(rel)
            if orig == curr:
                continue
            if orig is None:
                modified.append((rel, "created"))
            elif curr is None:
                modified.append((rel, "deleted"))
            else:
                modified.append((rel, _line_spans(orig, curr)))

        stale: list[str] = []
        for rel, read_hash in sorted(self._last_read.items()):
            curr = now.get(rel)
            if curr is not None and _digest(curr) != read_hash:
                stale.append(rel)
        self._stale = set(stale)

        if not modified and not stale:
            return ""

        lines = ["[state] Project state vs original:"]
        if test_status:
            lines.append(f"- Tests: {test_status}")
        if modified:
            for rel, desc in modified[:MAX_SHOWN_FILES]:
                lines.append(f"- Changed: {rel} ({desc})")
            if len(modified) > MAX_SHOWN_FILES:
                lines.append(f"- ... and {len(modified) - MAX_SHOWN_FILES} more changed file(s)")
        else:
            lines.append("- Changed: none (all files match original)")
        if stale:
            self.stats["stale_warnings"] += 1
            lines.append(f"- Changed since you last read them: {', '.join(stale[:MAX_SHOWN_FILES])}")
        self.stats["shown"] += 1
        return "\n".join(lines)
