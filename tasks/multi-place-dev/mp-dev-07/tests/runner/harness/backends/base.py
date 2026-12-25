from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

COMPILE_ERR = re.compile(r"(?P<file>[^\s(:]+\.cs)\((?P<line>\d+),(?P<col>\d+)\): error (?P<code>CS\d+): (?P<msg>.+?)(?: \[.*\])?$", re.M)


@dataclass
class CompileError:
    file: str
    line: int
    code: str
    message: str


@dataclass
class TestResult:
    name: str          # short name, e.g. VisibleKeypointTests.CoinTouchedByPlayerAddsScore
    outcome: str       # passed | failed | error | skipped
    message: str = ""
    stack: str = ""
    duration_s: float = 0.0


@dataclass
class RunResult:
    backend: str
    compile_errors: list[CompileError] = field(default_factory=list)
    tests: list[TestResult] = field(default_factory=list)
    log: str = ""
    duration_s: float = 0.0
    unity_calls: int = 0
    skipped_note: str = ""

    @property
    def compiled(self) -> bool:
        return not self.compile_errors

    @property
    def passed(self) -> bool:
        return self.compiled and bool(self.tests) and all(t.outcome in ("passed", "skipped") for t in self.tests)

    def failing(self) -> list[TestResult]:
        return [t for t in self.tests if t.outcome in ("failed", "error")]

    def outcome_of(self, name: str) -> str:
        for t in self.tests:
            if t.name == name or t.name.endswith("." + name):
                return t.outcome
        return "missing"

    def to_dict(self) -> dict:
        return asdict(self)


def parse_compile_errors(text: str, root: Path | None = None) -> list[CompileError]:
    seen = set()
    out = []
    for m in COMPILE_ERR.finditer(text):
        f = m.group("file").replace("\\", "/")
        if root is not None:
            r = str(root).replace("\\", "/").rstrip("/") + "/"
            if f.startswith(r):
                f = f[len(r):]
        key = (f, m.group("line"), m.group("code"), m.group("msg"))
        if key in seen:
            continue
        seen.add(key)
        out.append(CompileError(f, int(m.group("line")), m.group("code"), m.group("msg").strip()))
    return out


class Backend:
    """Interface shared by the Unity and headless backends."""

    name = "base"

    def run_tests(self, workspace: Path, suites: list[str]) -> RunResult:  # pragma: no cover
        raise NotImplementedError

    def asset_op(self, workspace: Path, op: dict) -> str:  # pragma: no cover
        raise NotImplementedError

    def prepare(self, workspace: Path) -> None:
        """Called once after a workspace is materialized (e.g. to seed a Library cache)."""
