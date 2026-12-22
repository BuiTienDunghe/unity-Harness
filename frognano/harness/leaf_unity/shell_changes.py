"""v6 (unity.track_shell_changes): files under Assets/ that a Bash call changed.

`ChangeLog` (edit_guidance.py) sees Edit, Write and manage_* calls only; a script run by
Bash (python content.replace(...)) changes files unseen. The tracker keeps (mtime, size)
of every file under the host project's Assets/ (Assets/Tests is protected elsewhere and
left out) and the text of the YAML and C# files; after a Bash call it reports the files
that changed. A call that changes one key in many places gets a warning line.
"""

from __future__ import annotations

import logging
import os
from collections import Counter
from pathlib import Path

logger = logging.getLogger(__name__)

TEXT_SUFFIXES = frozenset(
    {".prefab", ".unity", ".asset", ".cs", ".anim", ".mat", ".controller"}
)
SKIP_SUFFIXES = frozenset({".meta"})
MAX_TEXT_BYTES = 8_000_000
MASS_MIN = 10  # lines of one key changed in one file by one call


def _key(line: str) -> str:
    head, sep, _ = line.partition(":")
    return head.strip() if sep else ""


class ShellChangeTracker:
    def __init__(self, project: Path) -> None:
        self.root = Path(project) / "Assets"
        self.stats = {"calls_with_changes": 0, "files": 0, "mass_warnings": 0}
        self._stat: dict[str, tuple[int, int]] = {}
        self._text: dict[str, str] = {}
        self._ready = False

    # --- scanning ----------------------------------------------------------

    def _scan(self) -> dict[str, tuple[int, int]]:
        out: dict[str, tuple[int, int]] = {}
        tests = os.path.normcase(str(self.root / "Tests"))
        for base, dirs, files in os.walk(self.root):
            if os.path.normcase(base) == tests:
                dirs.clear()
                continue
            for name in files:
                if os.path.splitext(name)[1].lower() in SKIP_SUFFIXES:
                    continue
                full = os.path.join(base, name)
                try:
                    st = os.stat(full)
                except OSError:
                    continue
                rel = Path(full).relative_to(self.root).as_posix()
                out[rel] = (st.st_mtime_ns, st.st_size)
        return out

    def _read(self, rel: str) -> str | None:
        path = self.root / rel
        if path.suffix.lower() not in TEXT_SUFFIXES:
            return None
        try:
            if path.stat().st_size > MAX_TEXT_BYTES:
                return None
            return path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None

    def baseline(self) -> None:
        """Take the first snapshot (called lazily, before the first tool call)."""
        if self._ready or not self.root.is_dir():
            return
        self._stat = self._scan()
        for rel in self._stat:
            text = self._read(rel)
            if text is not None:
                self._text[rel] = text
        self._ready = True

    def refresh(self) -> None:
        """Accept every change since the last snapshot as not made by Bash."""
        self.collect()

    # --- Bash --------------------------------------------------------------

    def collect(self) -> list[tuple[str, int, str]]:
        """Changes since the last snapshot: (file, changed lines, mass-change text or "")."""
        if not self._ready:
            self.baseline()
            return []
        now = self._scan()
        found: list[tuple[str, int, str]] = []
        for rel, sig in now.items():
            if self._stat.get(rel) == sig:
                continue
            before = self._text.get(rel)
            after = self._read(rel)
            if after is None:
                self._text.pop(rel, None)
                found.append((rel, 0, ""))
                continue
            self._text[rel] = after
            if before is None:
                found.append((rel, len(after.splitlines()), ""))
                continue
            lines, mass = _compare(before, after)
            if lines:
                found.append((rel, lines, mass))
        for rel in set(self._stat) - set(now):
            self._text.pop(rel, None)
            found.append((rel, 0, ""))
        self._stat = now
        return sorted(found)

    def after_bash(self) -> tuple[list[str], str]:
        """(descriptions for the change log, the line for the Bash result or "")."""
        found = self.collect()
        if not found:
            return [], ""
        self.stats["calls_with_changes"] += 1
        self.stats["files"] += len(found)
        descriptions = [
            f"Bash changed {rel}: {lines} lines" if lines else f"Bash changed {rel}"
            for rel, lines, _ in found
        ]
        warning = ""
        mass = [(rel, lines, text) for rel, lines, text in found if text]
        if mass:
            rel, _, text = max(mass, key=lambda item: item[1])
            count = text.rsplit("x", 1)[-1] if " x" in text else ""
            warning = (
                f"[harness] This command changed {count or 'many'} places in {Path(rel).name} "
                f"({text.replace(' x', ' ×')}). Mass replaces often break other objects; "
                "check that only the intended object changed."
            )
            self.stats["mass_warnings"] += 1
        return descriptions, warning


def _compare(before: str, after: str) -> tuple[int, str]:
    """(number of changed lines, "key old→new xN" for the most repeated change or "")."""
    old = Counter(before.splitlines())
    new = Counter(after.splitlines())
    removed = old - new
    added = new - old
    lines = max(sum(removed.values()), sum(added.values()))
    if lines < MASS_MIN:
        return lines, ""
    by_key_removed: dict[str, Counter[str]] = {}
    by_key_added: dict[str, Counter[str]] = {}
    for line, n in removed.items():
        by_key_removed.setdefault(_key(line), Counter())[line.partition(":")[2].strip()] += n
    for line, n in added.items():
        by_key_added.setdefault(_key(line), Counter())[line.partition(":")[2].strip()] += n
    best: tuple[int, str] = (0, "")
    for key, olds in by_key_removed.items():
        news = by_key_added.get(key)
        if not key or not news:
            continue
        count = min(sum(olds.values()), sum(news.values()))
        if count > best[0]:
            old_value = olds.most_common(1)[0][0]
            new_value = news.most_common(1)[0][0]
            best = (count, f"{key} {old_value}→{new_value} x{count}")
    if best[0] >= MASS_MIN:
        return lines, best[1]
    return lines, ""
