"""v8-clean (unity.note_budget): priority-tiered budget for [harness] notes.

In v7, a single failing `run_tests` result can accumulate 5-7 simultaneous [harness] notes
(new_failure, undo_refuted, undo_harmful, console_frames, line_runs, consistency, compensation).
For a 4B model, conflicting or verbose advisory notes dilute attention and can steer it away
from simple C# fixes (as seen on the 4 exam-v7 tasks where plain Leaf fixed the root cause
while v7 did not).

With `unity.note_budget: N` (N > 0), notes are ranked by evidence tier and only the top-N
highest-priority notes are emitted per run:
  - Tier 1 (Hard runtime / state action): undo_harmful, undo_refuted, green_minimality,
    pass_note, console_frames
  - Tier 2 (Execution evidence): line_runs, new_failure
  - Tier 3 (Static / advisory): consistency, compensation, idle
"""

from __future__ import annotations

from dataclasses import dataclass, field

TIER_HARD = 1
TIER_EXEC = 2
TIER_ADVISORY = 3

SOURCE_TIER: dict[str, int] = {
    "undo_harmful": TIER_HARD,
    "undo_refuted": TIER_HARD,
    "green_minimality": TIER_HARD,
    "pass_note": TIER_HARD,
    "console_frames": TIER_HARD,
    "line_runs": TIER_EXEC,
    "new_failure": TIER_EXEC,
    "consistency": TIER_ADVISORY,
    "compensation": TIER_ADVISORY,
    "idle": TIER_ADVISORY,
}


@dataclass
class NoteBudget:
    max_notes: int = 0
    kept: int = 0
    dropped: int = 0
    dropped_sources: dict[str, int] = field(default_factory=dict)

    def select(self, tagged: list[tuple[str, str]]) -> list[str]:
        """Filter `(source, text)` pairs to at most `max_notes`, keeping highest-tier first.

        Preserves relative order among kept notes. When `max_notes <= 0`, returns all non-empty notes.
        """
        non_empty = [(src, txt) for src, txt in tagged if txt and txt.strip()]
        if self.max_notes <= 0 or len(non_empty) <= self.max_notes:
            self.kept += len(non_empty)
            return [txt for _, txt in non_empty]

        ranked = sorted(
            enumerate(non_empty),
            key=lambda item: (SOURCE_TIER.get(item[1][0], TIER_ADVISORY), item[0]),
        )
        keep_indices = {idx for idx, _ in ranked[: self.max_notes]}
        out: list[str] = []
        for idx, (src, txt) in enumerate(non_empty):
            if idx in keep_indices:
                out.append(txt)
                self.kept += 1
            else:
                self.dropped += 1
                self.dropped_sources[src] = self.dropped_sources.get(src, 0) + 1
        return out

    @property
    def stats(self) -> dict[str, object]:
        return {
            "max_notes": self.max_notes,
            "kept": self.kept,
            "dropped": self.dropped,
            "dropped_sources": dict(self.dropped_sources),
        }
