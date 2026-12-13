"""Multi-turn context management for small (<6B) coding agents.

Applied inside `ExtendedChatClient.complete` right before sending `messages` to
the model endpoint, without mutating the underlying trajectory recorded by
`LeafAgent`. Three complementary NLP mechanisms keep context flat across
20-50 tool turns:

1. Sliding-window observation masking: keeps full tool outputs for the most
   recent `mask_window_turns` turns and replaces older bulky tool outputs with
   a compact single-line placeholder carrying the tool name, target, and size.
2. Old-reasoning pruning: strips `reasoning` / `reasoning_content` from older
   assistant messages so stale chains-of-thought are not re-prefilled every turn.
3. Working-memory pinning: keeps the latest `run_tests` result unmasked even if
   older than the window, and optionally injects a concise summary of edited
   files when history has been masked.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

_MUTATING_TOOL_NAMES = frozenset(
    {"Write", "Edit", "manage_prefabs", "manage_components"}
)


@dataclass(frozen=True)
class ContextManagerConfig:
    enabled: bool = False
    mask_window_turns: int = 4
    min_mask_chars: int = 300
    prune_old_reasoning: bool = True
    pin_latest_test: bool = True
    inject_working_memory: bool = True


class ContextManager:
    """Stateless-per-call message compactor with cumulative episode telemetry."""

    def __init__(self, config: ContextManagerConfig) -> None:
        self.config = config
        self.calls: int = 0
        self.total_chars_before: int = 0
        self.total_chars_after: int = 0
        self.peak_chars_before: int = 0
        self.peak_chars_after: int = 0
        self.masked_chars_saved: int = 0
        self.reasoning_chars_pruned: int = 0
        self.masked_obs_count: int = 0
        self.turn_history: list[dict[str, int]] = []

    def transform(self, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Return a compacted copy of `messages` without mutating the caller's list."""
        chars_before = _messages_chars(messages)
        self.calls += 1
        self.total_chars_before += chars_before
        if chars_before > self.peak_chars_before:
            self.peak_chars_before = chars_before

        if not self.config.enabled:
            self.total_chars_after += chars_before
            if chars_before > self.peak_chars_after:
                self.peak_chars_after = chars_before
            self.turn_history.append(
                {
                    "call": self.calls,
                    "chars_before": chars_before,
                    "chars_after": chars_before,
                    "masked_obs": 0,
                }
            )
            return messages

        # Map each assistant turn index and tool_call_id -> (tool_name, args, turn_idx)
        turn_of_msg: list[int] = []
        call_meta: dict[str, tuple[str, dict[str, Any], int]] = {}
        edited_targets: list[str] = []
        current_turn = 0
        for msg in messages:
            role = msg.get("role")
            if role == "assistant":
                current_turn += 1
                turn_of_msg.append(current_turn)
                for call in msg.get("tool_calls") or ():
                    fn = call.get("function") or {}
                    cname = str(fn.get("name") or "tool")
                    cargs = _parse_args(fn.get("arguments"))
                    cid = str(call.get("id") or "")
                    if cid:
                        call_meta[cid] = (cname, cargs, current_turn)
                    if cname in _MUTATING_TOOL_NAMES:
                        target = _brief_target(cname, cargs)
                        if target and target not in edited_targets:
                            edited_targets.append(target)
            else:
                turn_of_msg.append(current_turn)

        total_turns = current_turn
        cutoff_turn = max(0, total_turns - max(1, self.config.mask_window_turns))

        # Find the latest `run_tests` tool observation index so we can pin it.
        latest_test_idx: int | None = None
        if self.config.pin_latest_test:
            for idx, msg in enumerate(messages):
                if msg.get("role") != "tool":
                    continue
                cid = str(msg.get("tool_call_id") or "")
                meta = call_meta.get(cid)
                if meta and meta[0] == "run_tests":
                    latest_test_idx = idx

        compacted: list[dict[str, Any]] = []
        call_masked_obs = 0
        call_masked_chars = 0
        call_pruned_reasoning = 0

        for idx, msg in enumerate(messages):
            role = msg.get("role")
            msg_turn = turn_of_msg[idx]
            is_old = msg_turn > 0 and msg_turn <= cutoff_turn

            if role == "assistant" and is_old and self.config.prune_old_reasoning:
                r1 = str(msg.get("reasoning_content") or "")
                r2 = str(msg.get("reasoning") or "")
                pruned = max(len(r1), len(r2))
                if pruned > 0:
                    copied = {
                        k: v
                        for k, v in msg.items()
                        if k not in ("reasoning_content", "reasoning")
                    }
                    call_pruned_reasoning += pruned
                    compacted.append(copied)
                    continue

            if role == "tool" and is_old and idx != latest_test_idx:
                content = str(msg.get("content") or "")
                if len(content) >= self.config.min_mask_chars:
                    cid = str(msg.get("tool_call_id") or "")
                    cname, cargs, t_idx = call_meta.get(cid, ("tool", {}, msg_turn))
                    target = _brief_target(cname, cargs)
                    n_lines = content.count("\n") + 1
                    placeholder = _format_placeholder(
                        turn=t_idx,
                        tool=cname,
                        target=target,
                        n_lines=n_lines,
                        n_chars=len(content),
                    )
                    saved = max(0, len(content) - len(placeholder))
                    call_masked_obs += 1
                    call_masked_chars += saved
                    compacted.append({**msg, "content": placeholder})
                    continue

            compacted.append(msg)

        if (
            self.config.inject_working_memory
            and call_masked_obs > 0
            and edited_targets
            and compacted
        ):
            # Append to the tail (latest tool/user message) rather than mutating
            # compacted[0] (system prompt), preserving KV prefix caching on vLLM/Ollama.
            mem_note = (
                "\n\n[WORKING MEMORY — older tool outputs were masked to save context]\n"
                f"Files/assets modified so far: {', '.join(edited_targets[-12:])}"
            )
            target_idx: int | None = None
            for rev_idx in range(len(compacted) - 1, 0, -1):
                if compacted[rev_idx].get("role") in ("tool", "user"):
                    target_idx = rev_idx
                    break
            if target_idx is not None:
                compacted[target_idx] = {
                    **compacted[target_idx],
                    "content": str(compacted[target_idx].get("content") or "")
                    + mem_note,
                }

        chars_after = _messages_chars(compacted)
        self.total_chars_after += chars_after
        if chars_after > self.peak_chars_after:
            self.peak_chars_after = chars_after
        self.masked_obs_count += call_masked_obs
        self.masked_chars_saved += call_masked_chars
        self.reasoning_chars_pruned += call_pruned_reasoning
        self.turn_history.append(
            {
                "call": self.calls,
                "chars_before": chars_before,
                "chars_after": chars_after,
                "masked_obs": call_masked_obs,
            }
        )
        return compacted

    def summary(self) -> dict[str, Any]:
        ratio = (
            round(1.0 - (self.total_chars_after / self.total_chars_before), 4)
            if self.total_chars_before > 0
            else 0.0
        )
        return {
            "enabled": self.config.enabled,
            "mask_window_turns": self.config.mask_window_turns,
            "prune_old_reasoning": self.config.prune_old_reasoning,
            "pin_latest_test": self.config.pin_latest_test,
            "calls": self.calls,
            "total_chars_before": self.total_chars_before,
            "total_chars_after": self.total_chars_after,
            "peak_chars_before": self.peak_chars_before,
            "peak_chars_after": self.peak_chars_after,
            "masked_chars_saved": self.masked_chars_saved,
            "reasoning_chars_pruned": self.reasoning_chars_pruned,
            "masked_obs_count": self.masked_obs_count,
            "prompt_char_reduction_ratio": ratio,
        }


def simulate_trajectory_savings(
    trajectory: dict[str, Any],
    config: ContextManagerConfig,
) -> dict[str, Any]:
    """Offline replay of a saved Leaf trajectory through `ContextManager`.

    Reconstructs the turn-by-turn `messages` prefix as `LeafAgent` builds it
    and measures exact prompt-character savings without invoking any LLM.
    """
    mgr = ContextManager(config)
    raw_messages = list(trajectory.get("messages") or [])
    if not raw_messages:
        # Fallback: rebuild minimal messages from `steps` if `messages` was omitted.
        raw_messages = [
            {"role": "system", "content": ""},
            {"role": "user", "content": str(trajectory.get("instruction") or "")},
        ]
        for step in trajectory.get("steps") or ():
            assistant = step.get("assistant") or {}
            raw_messages.append({"role": "assistant", **assistant})
            calls = assistant.get("tool_calls") or ()
            for idx, obs in enumerate(step.get("observations") or ()):
                cid = (
                    str(calls[idx].get("id") or f"call_{idx}")
                    if idx < len(calls)
                    else f"call_{idx}"
                )
                raw_messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": cid,
                        "content": str(obs.get("observation") or ""),
                    }
                )

    prefix: list[dict[str, Any]] = []
    for msg in raw_messages:
        if msg.get("role") == "assistant" and prefix:
            mgr.transform(prefix)
        prefix.append(msg)
    out = mgr.summary()
    out["turn_history"] = list(mgr.turn_history)
    return out


def analyze_edit_dependency_coverage(
    trajectory: dict[str, Any],
    *,
    mask_window_turns: int = 4,
) -> dict[str, Any]:
    """Measure how often an Edit/Write targets a file whose last Read was inside window W.

    Helps tune `mask_window_turns` on real trajectories (e.g. P5) before spending GPU.
    """
    raw_messages = list(trajectory.get("messages") or [])
    last_read_turn: dict[str, int] = {}
    turn = 0
    total_edits = 0
    covered_edits = 0
    stale_edits = 0
    unread_edits = 0

    for msg in raw_messages:
        if msg.get("role") != "assistant":
            continue
        turn += 1
        for call in msg.get("tool_calls") or ():
            fn = call.get("function") or {}
            cname = str(fn.get("name") or "")
            cargs = _parse_args(fn.get("arguments"))
            target = _brief_target(cname, cargs)
            if not target:
                continue
            if cname == "Read":
                last_read_turn[target] = turn
            elif cname in ("Edit", "Write"):
                total_edits += 1
                prev = last_read_turn.get(target)
                if prev is None:
                    unread_edits += 1
                elif (turn - prev) <= mask_window_turns:
                    covered_edits += 1
                else:
                    stale_edits += 1

    with_prior_read = covered_edits + stale_edits
    cov_ratio = (
        round(covered_edits / with_prior_read, 4) if with_prior_read > 0 else 1.0
    )
    return {
        "mask_window_turns": mask_window_turns,
        "total_edits": total_edits,
        "covered_edits": covered_edits,
        "stale_edits": stale_edits,
        "unread_edits": unread_edits,
        "edit_read_coverage": cov_ratio,
    }


def _parse_args(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if not isinstance(raw, str) or not raw.strip():
        return {}
    try:
        parsed = json.loads(raw)
    except ValueError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _brief_target(tool: str, args: dict[str, Any]) -> str:
    for key in (
        "file_path",
        "prefab_path",
        "path",
        "pattern",
        "target",
        "search_term",
        "command",
        "action",
        "mode",
    ):
        val = args.get(key)
        if val:
            text = str(val).strip().replace("\n", " ")
            return text if len(text) <= 64 else text[:61] + "..."
    return ""


def _format_placeholder(
    *,
    turn: int,
    tool: str,
    target: str,
    n_lines: int,
    n_chars: int,
) -> str:
    label = f"{tool}({target})" if target else tool
    return (
        f"[Turn {turn} | {label} -> {n_lines} lines, {n_chars} chars masked "
        "to save context; re-read if needed]"
    )


def _messages_chars(messages: list[dict[str, Any]]) -> int:
    total = 0
    for msg in messages:
        total += len(str(msg.get("content") or ""))
        total += len(str(msg.get("reasoning_content") or ""))
        if msg.get("reasoning") and not msg.get("reasoning_content"):
            total += len(str(msg.get("reasoning") or ""))
        for call in msg.get("tool_calls") or ():
            fn = call.get("function") or {}
            total += len(str(fn.get("name") or ""))
            total += len(str(fn.get("arguments") or ""))
    return total
