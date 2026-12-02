"""Fault localization from runtime counterexamples.

code_only()        -> F3: locations in C# only (stack frames, rules evaluated, classes in state).
runtime_to_asset() -> F4: Runtime-to-Asset Mapping. Adds serialized locations (prefab/scene,
                     GameObject, component, field, current value) reached through the code-asset
                     index, then the code locations.
The mapping only returns locations; it never edits anything.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .counterexample import Counterexample
from .unity_index import UnityIndex

MISSING_COMP = re.compile(r"There is no '(?P<comp>\w+)' attached to the \"(?P<obj>[^\"]+)\" game object")
UNASSIGNED = re.compile(r"The variable (?P<field>\w+) of (?P<cls>\w+) has not been assigned")
STATE_KEY = re.compile(r"^(?P<cls>[A-Z]\w*)\.(?P<field>\w+)(?:@(?P<obj>\w+))?$")


@dataclass
class Location:
    kind: str                 # code | asset
    file: str
    symbol: str | None = None
    line: int | None = None
    object: str | None = None
    component: str | None = None
    field: str | None = None
    value: str | None = None
    why: str = ""

    def key(self) -> tuple:
        return (self.kind, self.file, self.symbol, self.object, self.component, self.field)

    def render(self) -> str:
        if self.kind == "code":
            where = f"{self.file}:{self.line}" if self.line else self.file
            return f"{where} {self.symbol or ''} ({self.why})".replace("  ", " ")
        tail = f".{self.field} = {self.value}" if self.field else ""
        return f"{self.file} > GameObject '{self.object}' > {self.component}{tail} ({self.why})"

    def to_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items() if v not in (None, "")}


def _dedupe(locs: list[Location]) -> list[Location]:
    seen, out = set(), []
    for l in locs:
        if l.key() not in seen:
            seen.add(l.key())
            out.append(l)
    return out


def _method_line(ws: Path, rel: str, method: str) -> int | None:
    p = ws / rel
    if not p.exists():
        return None
    rx = re.compile(rf"\b{re.escape(method)}\s*\(")
    for i, line in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        if rx.search(line) and re.search(r"\b(public|private|protected|internal|static)\b", line):
            return i
    return None


def _score_sort(scored: list[tuple[float, int, Location]], k: int) -> list[Location]:
    best: dict[tuple, tuple[float, int, Location]] = {}
    for sc, order, loc in scored:
        cur = best.get(loc.key())
        if cur is None:
            best[loc.key()] = (sc, order, loc)
        else:  # repeated evidence across counterexamples raises confidence
            best[loc.key()] = (max(cur[0], sc) + 0.5, min(cur[1], order), cur[2])
    ranked = sorted(best.values(), key=lambda t: (-t[0], t[1]))
    return [loc for _, _, loc in ranked[:k]]


def _code_evidence(ces: list[Counterexample], ws: Path, idx: UnityIndex) -> list[tuple[float, int, Location]]:
    out: list[tuple[float, int, Location]] = []
    n = 0
    for ce in ces:
        for f in ce.frames:
            if f.file.startswith("Assets/") and "/Tests/" not in f.file:
                parts = f.symbol.split(".")
                sym = ".".join(parts[-2:]) if len(parts) >= 2 else f.symbol
                out.append((8, n, Location("code", f.file, sym, f.line, why="in stack trace")))
                n += 1
        for r in ce.rules:
            cls, _, meth = r.partition(".")
            s = idx.script_for_class(cls)
            if s:
                out.append((4, n, Location("code", s.path, r, _method_line(ws, s.path, meth) if meth else None,
                                           why="rule evaluated in the failing scenario")))
                n += 1
        for key in ce.state:
            m = STATE_KEY.match(key)
            if m:
                s = idx.script_for_class(m.group("cls"))
                if s:
                    out.append((1, n, Location("code", s.path, f"{m.group('cls')}.{m.group('field')}",
                                               why=f"declares observed state {key}")))
                    n += 1
    return out


def code_only(ces: list[Counterexample], ws: Path, idx: UnityIndex, k: int = 5) -> list[Location]:
    return _score_sort(_code_evidence(ces, ws, idx), k)


def runtime_to_asset(ces: list[Counterexample], ws: Path, idx: UnityIndex, k: int = 5) -> list[Location]:
    """Scores: missing/unassigned evidence from an exception 10, stack frame 8, serialized value that
    equals an observed wrong value 6, rule 4, other serialized source of observed state 2, declaring
    script 1. Ties keep evidence order."""
    scored = _code_evidence(ces, ws, idx)
    n = len(scored)
    for ce in ces:
        text = f"{ce.actual}\n{ce.message}"
        for m in MISSING_COMP.finditer(text):
            comp, obj = m.group("comp"), m.group("obj")
            for asset, comps in idx.objects_named(obj):
                has = [c.component for c in comps]
                scored.append((10, n, Location("asset", asset, object=obj, component=comp,
                                               why=f"'{obj}' has {has}, no {comp}")))
                n += 1
        for m in UNASSIGNED.finditer(text):
            fld, cls = m.group("field"), m.group("cls")
            for u in idx.uses_of(cls):
                if "fileID: 0}" in u.fields.get(fld, ""):
                    scored.append((10, n, Location("asset", u.asset, object=u.object, component=cls, field=fld,
                                                   value="None", why="reference is unassigned")))
                    n += 1
        for key, observed in ce.state.items():
            m = STATE_KEY.match(key)
            if not m:
                continue
            cls, fld, obj = m.group("cls"), m.group("field"), m.group("obj")
            for u in idx.uses_of(cls):
                if (obj and u.object != obj) or fld not in u.fields:
                    continue
                val = u.fields[fld]
                suspicious = val == str(ce.actual) or "fileID: 0}" in val
                scored.append((6 if suspicious else 2, n, Location(
                    "asset", u.asset, object=u.object, component=cls, field=fld, value=val,
                    why=f"serialized source of runtime {key}={observed}"
                        + ("; equals the wrong observed value" if suspicious else ""))))
                n += 1
    return _score_sort(scored, k)
