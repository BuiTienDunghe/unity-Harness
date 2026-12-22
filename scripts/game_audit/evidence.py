"""Common finding record for every game_audit layer (static, runtime, ui) and the fusion step.

Every detector, whatever its layer, emits `Finding` rows. Fusion groups them by `Anchor.key()`
(the place in the project the finding points at), so detectors must fill the anchor as precisely
as they can: an asset finding names the file and the YAML document (file_id), a code finding names
the script file and line, a runtime finding names the GameObject (and, when known, its prefab).

Detectors are reference-free: they only see the Assets folder under audit (and, for the
before/after comparison, the Assets folder before the edit). They never read games/redrunner as
"the correct game" at detection time; the clean game is only used to measure false alarms.

Files: one JSONL per layer run, one Finding per line (`write_jsonl` / `read_jsonl`).
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Iterable, Literal

Layer = Literal["static", "runtime", "ui", "fuse"]
Severity = Literal["error", "warning", "info"]
# error   : certain defect (compile error, missing script, exception, NaN, dead button with no listener)
# warning : rule violation that is very likely a defect (trigger callback on a non-trigger collider)
# info    : weak / statistical signal (peer outlier, empty reference that may be intended);
#           fusion only promotes it when another, independent detector points at the same anchor.


@dataclass(frozen=True)
class Anchor:
    """Where a finding points. Paths are relative to the project root and start with 'Assets/'."""

    file: str | None = None        # e.g. "Assets/Prefabs/Blocks/Middle_14.prefab" or a .cs file
    file_id: str | None = None     # YAML document id inside an asset file
    object: str | None = None      # GameObject name, e.g. "Water (28)"
    component: str | None = None   # component type, e.g. "BoxCollider2D", "Chest"
    field: str | None = None       # serialized field, e.g. "m_IsTrigger"
    script: str | None = None      # C# class name, e.g. "Chest"
    method: str | None = None      # C# method, e.g. "OnTriggerEnter2D"
    line: int | None = None        # 1-based line in `file` (code findings)

    def key(self) -> tuple:
        """Coarse location used to group findings: the object (or script) and its file."""
        return (self.file or "", self.object or self.script or "")


@dataclass
class Finding:
    detector: str                  # stable id of the check, e.g. "static.trigger_callback_mismatch"
    layer: Layer
    severity: Severity
    anchor: Anchor
    message: str                   # one short English sentence a 4B model can act on
    evidence: dict = field(default_factory=dict)   # raw facts behind the message (values, frames, stack)
    confidence: float | None = None                # filled by calibration / fusion, not by detectors

    def to_json(self) -> dict:
        d = asdict(self)
        d["anchor"] = {k: v for k, v in d["anchor"].items() if v is not None}
        return d

    @classmethod
    def from_json(cls, d: dict) -> "Finding":
        return cls(
            detector=d["detector"], layer=d["layer"], severity=d["severity"],
            anchor=Anchor(**d.get("anchor", {})), message=d["message"],
            evidence=d.get("evidence", {}), confidence=d.get("confidence"),
        )


def write_jsonl(findings: Iterable[Finding], path: Path) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with path.open("w", encoding="utf-8") as f:
        for x in findings:
            f.write(json.dumps(x.to_json(), ensure_ascii=False) + "\n")
            n += 1
    return n


def read_jsonl(path: Path) -> list[Finding]:
    if not path.exists():
        return []
    return [Finding.from_json(json.loads(l)) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
