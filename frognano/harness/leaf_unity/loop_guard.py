"""Action-level tool-call loop detector for small (<6B) coding agents.

Complements `abort_thinking_loop` (which catches intra-turn reasoning loops)
by detecting inter-turn action loops inside `ExtendedLeafEnvironment.execute`:

1. `exact_repeat`: the agent issues the exact same tool call (same name and
   canonical arguments) and gets the same normalized output `repeat_threshold`
   consecutive times.
2. `stuck_test`: `run_tests` fails with the exact same normalized failure
   fingerprint `stuck_test_threshold` consecutive times across turns.

When triggered, a concise `[LOOP GUARD]` hint is appended to the tool
observation so the agent breaks out of the loop instead of burning turns.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any

_TURNS_LEFT_RE = re.compile(r"\n\[\d+ turns left\]\s*$")
_WHITESPACE_RE = re.compile(r"\s+")
_PASS_MARKERS = (
    "all tests passed",
    "0 failed",
    "status: pass",
    "\npass",
)


@dataclass(frozen=True)
class LoopGuardConfig:
    enabled: bool = False
    repeat_threshold: int = 2
    stuck_test_threshold: int = 3


class ToolLoopGuard:
    """Tracks tool-call history within one episode and flags repetitive loops."""

    def __init__(self, config: LoopGuardConfig) -> None:
        self.config = config
        self.calls: int = 0
        self.events: list[dict[str, Any]] = []
        self._last_sig: tuple[str, str, str] | None = None
        self._repeat_streak: int = 0
        self._last_test_fail_sig: str | None = None
        self._test_fail_streak: int = 0

    def inspect(self, name: str, arguments: dict[str, Any], observation: str) -> str:
        """Inspect one tool execution and append a loop warning if stuck."""
        self.calls += 1
        if not self.config.enabled:
            return observation

        args_sig = _canonical_args(arguments)
        obs_sig = _fingerprint(observation)
        sig = (name, args_sig, obs_sig)

        hints: list[str] = []

        # 1. Exact consecutive repeat detection
        if sig == self._last_sig:
            self._repeat_streak += 1
        else:
            self._last_sig = sig
            self._repeat_streak = 1

        if self._repeat_streak >= max(2, self.config.repeat_threshold):
            self.events.append(
                {
                    "call": self.calls,
                    "kind": "exact_repeat",
                    "tool": name,
                    "streak": self._repeat_streak,
                }
            )
            hints.append(
                f"[LOOP GUARD: exact_repeat] You repeated `{name}` with identical "
                f"arguments and unchanged output ({self._repeat_streak}x). "
                "Do not repeat this call; inspect a different target or change your approach."
            )

        # 2. Repeated identical failing test output across turns
        if name == "run_tests":
            if _looks_like_pass(observation):
                self._last_test_fail_sig = None
                self._test_fail_streak = 0
            else:
                if obs_sig == self._last_test_fail_sig:
                    self._test_fail_streak += 1
                else:
                    self._last_test_fail_sig = obs_sig
                    self._test_fail_streak = 1
                if self._test_fail_streak >= max(2, self.config.stuck_test_threshold):
                    self.events.append(
                        {
                            "call": self.calls,
                            "kind": "stuck_test",
                            "tool": name,
                            "streak": self._test_fail_streak,
                        }
                    )
                    hints.append(
                        f"[LOOP GUARD: stuck_test] `run_tests` failed with the identical "
                        f"result {self._test_fail_streak} times in a row. Your recent edits "
                        "did not address the root cause; re-examine other C# scripts or "
                        "Unity scene/prefab asset bindings."
                    )

        if not hints:
            return observation
        return f"{observation.rstrip()}\n" + "\n".join(hints)

    def summary(self) -> dict[str, Any]:
        exact_count = sum(1 for e in self.events if e["kind"] == "exact_repeat")
        stuck_count = sum(1 for e in self.events if e["kind"] == "stuck_test")
        return {
            "enabled": self.config.enabled,
            "repeat_threshold": self.config.repeat_threshold,
            "stuck_test_threshold": self.config.stuck_test_threshold,
            "total_calls": self.calls,
            "tool_loops_detected": len(self.events),
            "exact_repeat_count": exact_count,
            "stuck_test_count": stuck_count,
            "events": list(self.events),
        }


def _canonical_args(arguments: dict[str, Any]) -> str:
    try:
        return json.dumps(arguments, sort_keys=True, ensure_ascii=False, default=str)
    except TypeError:
        return str(arguments)


def _fingerprint(text: str) -> str:
    cleaned = _TURNS_LEFT_RE.sub("", str(text or ""))
    normalized = _WHITESPACE_RE.sub(" ", cleaned).strip()
    return hashlib.sha256(normalized.encode("utf-8", errors="ignore")).hexdigest()[:16]


def _looks_like_pass(observation: str) -> bool:
    low = str(observation or "").strip().lower()
    if low == "pass" or low.startswith("pass\n") or low.startswith("pass "):
        return True
    if "fail" in low and "0 failed" not in low:
        return False
    return any(marker in low for marker in _PASS_MARKERS)
