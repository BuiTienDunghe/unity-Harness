"""Turn raw test output into runtime counterexamples.

A counterexample has the three fields the plan fixes for F2 (violated condition, expected vs
actual, tick) plus runtime evidence (observed state, rules evaluated, exception, stack frames)
that only the localizers (F3/F4) consume.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from .backends.base import RunResult

MARKER = "KEYPOINT_FAILED "
FRAME_RES = [
    re.compile(r"at (?P<sym>[\w.<>`]+)\s*\([^)]*\)\s*\(at (?P<file>[^:)]+\.cs):(?P<line>\d+)\)"),       # Unity
    re.compile(r"at (?P<sym>[\w.<>`]+)\([^)]*\) in (?P<file>.+?\.cs):line (?P<line>\d+)"),              # .NET
]
EXC_RE = re.compile(r"^(?:System\.|UnityEngine\.)?(?P<type>[\w.]*Exception)\s*:\s*(?P<msg>.+)", re.S)
EXPECTED_RE = re.compile(r"Expected:\s*(?P<exp>.+?)\s+But was:\s*(?P<act>.+?)(?:\n|$)", re.S)


@dataclass
class Frame:
    symbol: str      # Namespace.Class.Method
    file: str        # Assets/... relative when possible
    line: int


@dataclass
class Counterexample:
    test: str
    violated: str
    expected: str
    actual: str
    tick: int | None
    keypoint: str | None = None
    state: dict[str, str] = field(default_factory=dict)
    rules: list[str] = field(default_factory=list)
    exception: str | None = None
    message: str = ""
    frames: list[Frame] = field(default_factory=list)


@dataclass
class CompileFailure:
    file: str
    line: int
    code: str
    message: str


def _rel(path: str) -> str:
    p = path.replace("\\", "/")
    i = p.find("Assets/")
    return p[i:] if i >= 0 else p


def parse_frames(stack: str) -> list[Frame]:
    out = []
    for line in stack.splitlines():
        for rx in FRAME_RES:
            m = rx.search(line)
            if m:
                out.append(Frame(m.group("sym"), _rel(m.group("file")), int(m.group("line"))))
                break
    return out


def extract(run: RunResult) -> tuple[list[Counterexample], list[CompileFailure]]:
    compile_fail = [CompileFailure(e.file, e.line, e.code, e.message) for e in run.compile_errors]
    ces: list[Counterexample] = []
    for t in run.failing():
        msg = t.message or ""
        frames = [f for f in parse_frames(t.stack) if "/Tests/" not in f.file and "Shim/" not in f.file]
        if MARKER in msg:
            raw = msg[msg.index(MARKER) + len(MARKER):].strip().splitlines()[0]
            try:
                d = json.loads(raw)
            except json.JSONDecodeError:
                d = {}
            if d:
                tick = d.get("tick")
                ces.append(Counterexample(t.name, d.get("violated", t.name), d.get("expected", "?"),
                                          d.get("actual", "?"), int(tick) if str(tick).lstrip("-").isdigit() else None,
                                          d.get("keypoint"), d.get("state", {}), d.get("rules", []),
                                          message=msg, frames=frames))
                continue
        m = EXC_RE.match(msg.strip())
        if m:
            etype = m.group("type").split(".")[-1]
            emsg = m.group("msg").strip().splitlines()[0]
            ces.append(Counterexample(t.name, "the scenario runs without a runtime exception", "no exception",
                                      f"{etype}: {emsg}", 0 if frames else None, exception=etype,
                                      message=msg, frames=frames))
            continue
        m = EXPECTED_RE.search(msg)
        if m:
            ces.append(Counterexample(t.name, _humanize(t.name), m.group("exp").strip(), m.group("act").strip(),
                                      None, message=msg, frames=frames))
            continue
        ces.append(Counterexample(t.name, _humanize(t.name), "test passes", msg.strip().splitlines()[0] if msg else "failed",
                                  None, message=msg, frames=frames))
    # identical evidence from several tests is shown once
    uniq, seen = [], set()
    for ce in ces:
        key = (ce.violated, ce.expected, ce.actual)
        if key not in seen:
            seen.add(key)
            uniq.append(ce)
    return uniq, compile_fail


def _humanize(name: str) -> str:
    base = name.split(".")[-1]
    return re.sub(r"(?<!^)(?=[A-Z])", " ", base).lower()
