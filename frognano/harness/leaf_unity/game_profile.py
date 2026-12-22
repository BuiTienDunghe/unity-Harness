"""The one place for what the harness knows about a particular game (unity.game_profile).

Everything else in leaf_unity must hold for any Unity project: the checks compare a project with
itself, and hints are read from its files. What is left are a few words of a game's own language
that help to match a test message with a script or prefab. They live here, one entry per game.

A profile may hold vocabulary: how the game's tests and code name things. It must never hold an
answer: no object, file, field value or fault of the game, nothing learned from a task. A new game
starts with GENERIC; whether a profile is worth writing is measured by running the same tasks with
``game_profile: generic`` (phase0/runs/game-profile-2026-12-22).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import cached_property
from typing import Any


@dataclass(frozen=True)
class GameProfile:
    name: str
    # word -> the word the game's code uses for it (compared after stemming)
    synonyms: dict[str, str] = field(default_factory=dict)
    # words that say nothing in this game, for example the parts of its title
    stopwords: frozenset[str] = frozenset()
    # parts of field names that hold a reference which must not be empty
    reference_words: tuple[str, ...] = ()
    # what the tests call the prefab an object belongs to: "the coin in block Middle_3"
    containers: tuple[str, ...] = ("prefab",)

    @cached_property
    def container_hint(self) -> re.Pattern[str]:
        """The name after "<container> of", "<container>" or "in" (code_asset_graph.py)."""
        words = "|".join(rf"{re.escape(w)}(?:\s+of)?" for w in self.containers)
        return re.compile(rf"\b(?:{words}|in)\s+([A-Z][A-Za-z0-9_]*)\b")

    @cached_property
    def container_name(self) -> re.Pattern[str]:
        """"block of X", "in block X", "on block X" or "the X block" (consistency.py)."""
        w = "(?:" + "|".join(map(re.escape, self.containers)) + ")"
        return re.compile(rf"\b(?:{w} of|in {w}|on {w})\s+([A-Za-z_]\w*)|\bthe ([A-Z]\w*) {w}\b")


GENERIC = GameProfile("generic")

REDRUNNER = GameProfile(
    "redrunner",
    synonyms={
        "rise": "jump",
        "airborne": "ground",
        "grounded": "ground",
        "land": "ground",
        "landed": "ground",
        "ahead": "generate",
    },
    stopwords=frozenset({"red", "runner", "character"}),
    reference_words=("coin",),
    containers=("block",),
)

PROFILES = {p.name: p for p in (GENERIC, REDRUNNER)}
# The profile every measured version (A2 ... v6.1) used without naming it.
DEFAULT = REDRUNNER.name

_active = PROFILES[DEFAULT]


def active() -> GameProfile:
    return _active


def use(name: str) -> None:
    """Set the profile of this process; every episode of a run has the same config."""
    global _active
    if name not in PROFILES:
        raise ValueError(f"unity.game_profile must be one of {sorted(PROFILES)}, got {name!r}")
    _active = PROFILES[name]


def configure(unity: Any) -> None:
    use(getattr(unity, "game_profile", DEFAULT))
