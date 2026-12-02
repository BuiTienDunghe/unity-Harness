"""Leaf-Unity agent loop: one model, a fixed tool set, a turn budget.

Small-model adjustments taken from the plan (Hướng B): tool errors are rewritten into short
actionable messages (see tools.py), and the number of remaining turns is injected after every
tool result so the model knows when to stop exploring.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path

from .llm import LLMError, Reply
from .tools import Toolbox

SYSTEM = """You are a coding agent fixing a small Unity game written in C#.
Work in short steps: run_tests to see what fails, look at the relevant files, make one focused change, run_tests again.
Rules:
- Call exactly one tool per turn.
- Never edit tests (Assets/Tests is read-only).
{asset_rule}- Use unity_api before using a Unity API you are not sure exists.
- When run_tests passes, call finish. If you are stuck, call finish with what you found.
The project:
{overview}"""

ASSET_RULE = ("- Prefabs and scenes (.prefab, .unity) are serialized assets. Inspect them with asset_inspect / "
              "find_references and change them only with asset_add_component, asset_set_field or asset_set_reference.\n")


@dataclass
class AgentResult:
    finished: bool
    turns: int
    stop_reason: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    model_time_s: float = 0.0
    tool_time_s: float = 0.0
    events: list[dict] = field(default_factory=list)


def overview(ws: Path) -> str:
    files = sorted(p.relative_to(ws).as_posix() for p in ws.rglob("*")
                   if p.is_file() and p.suffix in (".cs", ".prefab", ".unity") and "Editor/Harness" not in p.as_posix())
    return "\n".join(f"  {f}" for f in files)


class Agent:
    def __init__(self, llm, toolbox: Toolbox, max_turns: int = 30, inject_turns: bool = True, seed: int | None = None,
                 log=None, context_tokens: int = 24000):
        self.llm = llm
        self.tb = toolbox
        self.max_turns = max_turns
        self.inject_turns = inject_turns
        self.seed = seed
        self.log = log or (lambda e: None)
        self.context_tokens = context_tokens

    def _fit_context(self, messages: list[dict]) -> int:
        """Small local servers silently drop the start of the conversation when it exceeds their
        context window (Ollama defaults to 8k), which loses the system prompt. Instead we elide the
        oldest tool outputs ourselves, keeping system, task and the latest results intact."""
        est = lambda: sum(len(m.get("content") or "") for m in messages) // 3 + 200 * len(messages)
        elided = 0
        for m in messages[2:-4]:
            if est() <= self.context_tokens:
                break
            if m.get("role") == "tool" and not (m.get("content") or "").startswith("[elided"):
                m["content"] = f"[elided old {m.get('name')} output to save context]"
                elided += 1
        return elided

    def run(self, task_prompt: str) -> AgentResult:
        sys_prompt = SYSTEM.format(asset_rule=ASSET_RULE if self.tb.toolset == "leaf-unity" else "",
                                   overview=overview(self.tb.ws))
        messages: list[dict] = [{"role": "system", "content": sys_prompt},
                                {"role": "user", "content": task_prompt + f"\n\nYou have {self.max_turns} turns."}]
        res = AgentResult(False, 0, "max_turns")
        self.log({"type": "start", "system": sys_prompt, "task": task_prompt})
        tools = self.tb.schemas()
        for turn in range(1, self.max_turns + 1):
            res.turns = turn
            elided = self._fit_context(messages)
            if elided:
                self.log({"type": "context_elided", "turn": turn, "messages": elided})
            try:
                reply: Reply = self.llm.chat(messages, tools, seed=self.seed)
            except LLMError as e:
                res.stop_reason = "llm_error"
                self.log({"type": "llm_error", "turn": turn, "error": str(e)})
                break
            res.prompt_tokens += reply.prompt_tokens
            res.completion_tokens += reply.completion_tokens
            res.model_time_s += reply.latency_s
            left = self.max_turns - turn
            self.log({"type": "model", "turn": turn, "content": reply.content,
                      "tool_calls": [{"name": c.name, "arguments": c.arguments} for c in reply.tool_calls],
                      "parsed_from_text": reply.parsed_from_text, "prompt_tokens": reply.prompt_tokens,
                      "completion_tokens": reply.completion_tokens, "latency_s": round(reply.latency_s, 3)})
            if not reply.tool_calls:
                messages.append({"role": "assistant", "content": reply.content or ""})
                messages.append({"role": "user", "content": f"Call a tool (or finish). [{left} turns left]"})
                continue
            call = reply.tool_calls[0]  # one tool per turn, as the system prompt says
            args = call.arguments if isinstance(call.arguments, dict) else call.arguments
            messages.append({"role": "assistant", "content": reply.content or "",
                             "tool_calls": [{"id": call.id, "type": "function",
                                             "function": {"name": call.name,
                                                          "arguments": args if isinstance(args, str) else json.dumps(args)}}]})
            ev = self.tb.call(call.name, args)
            res.tool_time_s += ev.duration_s
            out = ev.output
            if self.inject_turns:
                out += f"\n[{left} turns left]" + (" Finish soon." if 0 < left <= 3 else "")
            messages.append({"role": "tool", "tool_call_id": call.id, "name": call.name, "content": out})
            e = {"type": "tool", "turn": turn, "tool": ev.tool, "args": ev.args, "ok": ev.ok, "output": ev.output,
                 "duration_s": round(ev.duration_s, 3), "touched": ev.touched, "flags": ev.flags,
                 "localized": ev.localized, "ignored_calls": len(reply.tool_calls) - 1}
            res.events.append(e)
            self.log(e)
            if self.tb.finished:
                res.finished = True
                res.stop_reason = "finish"
                break
        self.log({"type": "end", "turns": res.turns, "stop_reason": res.stop_reason})
        return res


class Trajectory:
    """Append-only JSONL log of one agent run."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.f = self.path.open("w", encoding="utf-8")

    def __call__(self, event: dict) -> None:
        event = {"t": round(time.time(), 3), **event}
        self.f.write(json.dumps(event, ensure_ascii=False, default=str) + "\n")
        self.f.flush()

    def close(self) -> None:
        self.f.close()
