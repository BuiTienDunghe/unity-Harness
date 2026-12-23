"""unity.special_values (v7): values of an asset that the code treats as a case of their own.

A field of a settings asset can hold -1 or 0 on purpose: the code tests `Limit <= 0` and then
goes on without a limit. To a small model such a value looks broken. On the development faults
(2026-12-23) 9 of 56 failed attempts, on 6 faults, "repaired" one that was right and then
looked no further.

With the flag on, a Read of a .asset, .prefab or .unity file marks the line of such a field with
the place in the code that tests it, and a successful Edit that replaces the value says so once.
Both state only what the source says; they do not say that the value is right. Nothing here
knows a game. Off by default.
"""

from __future__ import annotations

import re
from pathlib import Path

ASSETS = (".asset", ".prefab", ".unity")
_COMPARE = re.compile(r"(?<![\w.])((?:[A-Za-z_]\w*\s*\.\s*)*)([A-Za-z_]\w*)\s*(<=|<|==)\s*(-1|0)f?(?![\w.])")
_GETTER = re.compile(r"\b(\w+)\s*\{\s*get\s*\{\s*return\s+(\w+)\s*;")
_FIELD = re.compile(
    r"(?m)^\s*(?:\[[^\]\n]*\]\s*)*(?:(?:public|protected|private|internal|readonly)\s+)*(?:int|float|long|double)\s+(\w+)\s*(?:=[^=;]*)?;"
)
_ROW = re.compile(r"^(\s*(?:\d+[.:]\s?)?\s*)(\w+):\s*(-?\d+(?:\.\d+)?)\s*$")


def _holds(value: float, op: str, bound: float) -> bool:
    return value <= bound if op == "<=" else value < bound if op == "<" else value == bound


class SpecialValues:
    """Field name -> the tests of the code against -1 or 0; read from the sources at each use
    of a new state of the project (`stamp`)."""

    def __init__(self, project: Path) -> None:
        self.project = Path(project)
        self._stamp: tuple | None = None
        self._tests: dict[str, dict] = {}
        self.lines = 0
        self.edits = 0

    def _scripts(self) -> list[Path]:
        root = self.project / "Assets"
        return sorted(p for p in root.rglob("*.cs") if "Tests" not in p.relative_to(root).parts)

    def tests(self) -> dict[str, dict]:
        """{field: {"guid", "tests": [(place, name, op, bound, enough)]}} for number fields declared in
        exactly one script of the project."""
        scripts = self._scripts()
        stamp = tuple((str(p), p.stat().st_mtime_ns, p.stat().st_size) for p in scripts)
        if stamp == self._stamp:
            return self._tests
        texts = {p: p.read_text(encoding="utf-8-sig", errors="replace") for p in scripts}
        owners: dict[str, list[Path]] = {}
        alias: dict[str, set[str]] = {}
        for path, text in texts.items():
            for name in set(_FIELD.findall(text)):
                owners.setdefault(name, []).append(path)
            for prop, field in _GETTER.findall(" ".join(text.split())):
                alias.setdefault(prop, set()).add(field)
        out: dict[str, dict] = {}
        for path, text in texts.items():
            for number, row in enumerate(text.splitlines(), 1):
                code = row.split("//", 1)[0]
                if not re.search(r"\b(?:if|while)\s*\(|\?", code):
                    continue
                for _, name, op, bound in _COMPARE.findall(code):
                    # A limit with an exception: the same name is also compared with something else here.
                    if len(re.findall(rf"\b{re.escape(name)}\b", code)) < 2:
                        continue
                    fields = {name} if name in owners else alias.get(name, set())
                    for field in fields:
                        home = owners.get(field) or []
                        if len(home) != 1:
                            continue
                        guid = self._guid(home[0])
                        if guid is None:
                            continue
                        entry = out.setdefault(field, {"guid": guid, "tests": []})
                        entry["tests"].append((f"{path.name}:{number}", name, op, int(bound), self._enough(code)))
        self._stamp, self._tests = stamp, out
        return out

    @staticmethod
    def _enough(code: str) -> bool:
        """The row is an `if` whose parts are all joined by `||`, so one of them makes it true."""
        found = re.search(r"\bif\s*\((.*)\)\s*\{?\s*$", code)
        return bool(found) and "||" in found.group(1) and "&&" not in found.group(1) and "!(" not in found.group(1).replace(" ", "")

    @staticmethod
    def _guid(script: Path) -> str | None:
        try:
            meta = Path(str(script) + ".meta").read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None
        found = re.search(r"^guid:\s*([0-9a-f]{32})", meta, re.M)
        return found.group(1) if found else None

    @staticmethod
    def _about(tests: dict[str, dict], field: str, value: str, asset_text: str) -> str | None:
        entry = tests.get(field)
        if entry is None or entry["guid"] not in asset_text:
            return None
        for place, name, op, bound, enough in entry["tests"]:
            if _holds(float(value), op, bound):
                said = f"{value} may be meant: {place} has a case of its own for `{name} {op} {bound}`"
                return said + (", which alone makes that condition true" if enough else "")
        return None

    def annotate(self, observation: str, asset_text: str) -> str:
        """The numbered lines of a Read, marked where the code has a case for the value."""
        tests = self.tests()
        if not tests:
            return observation
        rows, marked = observation.split("\n"), 0
        for index, row in enumerate(rows):
            found = _ROW.match(row)
            note = self._about(tests, found.group(2), found.group(3), asset_text) if found else None
            if note:
                rows[index] = f"{row.rstrip()}  # [harness] {note}"
                marked += 1
        self.lines += marked
        return "\n".join(rows) if marked else observation

    def after_edit(self, before: str, after: str) -> str | None:
        """A line for an Edit that replaced such a value, or None."""
        tests = self.tests()
        old, new = before.splitlines(), set(after.splitlines())
        for row in old:
            found = _ROW.match(row)
            if not found or row in new:
                continue
            note = self._about(tests, found.group(2), found.group(3), before)
            if note:
                self.edits += 1
                return (
                    f"[harness] The value you replaced, {found.group(2)}: {found.group(3)}, may not be the fault: {note}. "
                    "If the tests do not get better, put it back and look for the fault elsewhere, also at that line."
                )
        return None

    @property
    def stats(self) -> dict[str, int]:
        return {"lines": self.lines, "edits": self.edits}
