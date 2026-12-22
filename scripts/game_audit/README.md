# game_audit: reference-free bug detection for the RedRunner Unity project

Finds defects in a Unity project **without an original correct version** of the game. Layers:

| Layer | Folder | Needs Unity | What it checks |
|---|---|---|---|
| static | `static/` | no (Roslyn via `dotnet` and YAML parsing) | compile/parse coverage, missing scripts, dangling GUIDs/fileIDs, UnityEvent targets, code <-> asset contracts (trigger/collision, tags, layers, Animator parameters, null serialized fields read on start), peer deviance |
| runtime | `runtime/` | yes (batchmode PlayMode) | per-frame state probe, generic invariants (exceptions, NaN, out of bounds, stuck, score/coin, death -> end screen), metamorphic pairs (same seed twice, restart == fresh boot, 30 vs 120 FPS), state injection, runtime peer deviance, before/after comparison |
| ui | `ui/` | yes (batchmode PlayMode) | uGUI geometry at several resolutions, overlap, text overflow, missing sprite/font, raycast blocking, buttons with no listener, displayed value vs game value, screen graph dead ends |
| fuse | `fuse.py` | no | groups findings by anchor, gates single weak signals, ranks, writes bug cards |

## Contract every layer follows

- Entry point: `python scripts/game_audit/<layer>/run.py --assets <Assets dir> --out <findings.jsonl> [--before <Assets dir>]`.
- Output: `Finding` rows from `evidence.py`, one JSON per line. Anchors as precise as possible.
- Severity: `error` = certain defect, `warning` = very likely, `info` = weak signal (fusion decides).
- Reference-free: only the audited Assets folder (and `--before`) is read at detection time.
- The clean game (`games/redrunner/Assets`) is used only to count false alarms.
- Mutants for development: `phase0/runs/mutation-2026-12-19/manifest.json` (apply with
  `scripts/mutation_coverage.py:apply`). The 2026-12-20 manifest is the held-out evaluation set:
  layers must not be tuned on it.
