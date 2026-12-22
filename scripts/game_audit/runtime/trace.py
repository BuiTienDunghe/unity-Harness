"""Reads the JSONL written by the Unity probe into a `Trace` (pure Python, no Unity)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

_PROJECT = re.compile(r"\(at (Assets/[^:()]+):(\d+)\)")


def num(v) -> float:
    """JSON number, or the strings NaN / Infinity / -Infinity the probe writes for non-finite values."""
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        try:
            return float(v.replace("Infinity", "inf"))
        except ValueError:
            return float("nan")
    return float("nan")


@dataclass
class Trace:
    steps: dict[str, list[dict]] = field(default_factory=dict)   # scenario -> frames in order
    errors: list[dict] = field(default_factory=list)
    meas: dict[str, dict[str, object]] = field(default_factory=dict)   # scenario -> key -> value
    inj: list[dict] = field(default_factory=list)
    surf: list[dict] = field(default_factory=list)
    movers: list[dict] = field(default_factory=list)
    drift: list[dict] = field(default_factory=list)
    binfo: list[dict] = field(default_factory=list)
    terrain: list[dict] = field(default_factory=list)
    fps: list[dict] = field(default_factory=list)
    boots: list[dict] = field(default_factory=list)
    phases: dict[str, dict] = field(default_factory=dict)       # name -> {"begin": bool, "end": bool, "wall": s}
    bad_lines: int = 0

    @classmethod
    def load(cls, path: Path | None) -> "Trace":
        t = cls()
        if path is None or not Path(path).exists():
            return t
        for raw in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
            if not raw.strip():
                continue
            try:
                r = json.loads(raw)
            except json.JSONDecodeError:
                t.bad_lines += 1   # the Editor was killed in the middle of a line
                continue
            t.add(r)
        return t

    def add(self, r: dict) -> None:
        k = r.get("k")
        if k == "s":
            self.steps.setdefault(r["sc"], []).append(r)
        elif k == "err":
            self.errors.append(r)
        elif k == "meas":
            self.meas.setdefault(r["sc"], {})[r["key"]] = r["v"]
        elif k == "inj":
            self.inj.append(r)
        elif k == "surf":
            self.surf.append(r)
        elif k == "drift":
            self.drift.append(r)
        elif k == "binfo":
            self.binfo.append(r)
        elif k == "mover":
            self.movers.append(r)
        elif k == "tr":
            self.terrain.append(r)
        elif k == "fps":
            self.fps.append(r)
        elif k == "boot":
            self.boots.append(r)
        elif k == "phase":
            p = self.phases.setdefault(r["name"], {"begin": False, "end": False, "wall": None})
            p[r["ev"]] = True
            if r["ev"] == "end":
                p["wall"] = r.get("wall")


def project_frame(stack: str) -> tuple[str | None, int | None, str | None, str | None]:
    """First stack frame inside the project (Assets/...): (file, line, class, method).
    Frames of the probe assembly (Assets/Tests/AuditRuntime) are skipped."""
    for line in (stack or "").splitlines():
        m = _PROJECT.search(line)
        if not m or "/Tests/AuditRuntime/" in m.group(1):
            continue
        head = line.split(" (", 1)[0].strip()
        parts = head.split(".")
        method = parts[-1] if parts else None
        cls = parts[-2] if len(parts) >= 2 else None
        return m.group(1), int(m.group(2)), cls, method
    return None, None, None, None
