"""v61-peer flags (unity.referenced_duplicate_filter, unity.peer_component_template,
unity.compensation_note): which are on for the episodes of this process.

The three flags change code that the toolbox reaches deep inside (the F4 graph, the checks,
the run notes). Instead of a new keyword argument through every constructor, the extension
sets them here once per episode (``configure``), from the run's config; every episode of a
run has the same config, so the module-level values are the same for all its threads.
With no call to ``configure`` every flag is off.
"""

from __future__ import annotations

from typing import Any

NAMES = (
    "referenced_duplicate_filter",
    "peer_component_template",
    "compensation_note",
)

_ACTIVE: dict[str, bool] = {}


def configure(unity: Any) -> None:
    """Set the flags from a UnityConfig (or anything with those attributes)."""
    for name in NAMES:
        _ACTIVE[name] = bool(getattr(unity, name, False))


def enabled(name: str) -> bool:
    return _ACTIVE.get(name, False)


def reset() -> None:
    _ACTIVE.clear()
