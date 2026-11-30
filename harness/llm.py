"""Model clients.

OpenAIChat  : any OpenAI-compatible /v1/chat/completions server (Ollama, vLLM, llama.cpp
              server, LM Studio). Used for Qwen3.5-2B/4B and FrogNano-4B served locally.
ScriptedPolicy : replays fixed tool calls. Used to validate the verifier and the pipeline
              (oracle = gold fix, alt = alternative correct fix, null = do nothing).
"""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field

TOOL_CALL_TAG = re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", re.S)
JSON_FENCE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.S)


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict | str


@dataclass
class Reply:
    content: str
    tool_calls: list[ToolCall]
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_s: float = 0.0
    raw: dict = field(default_factory=dict)
    parsed_from_text: bool = False


class LLMError(RuntimeError):
    pass


class OpenAIChat:
    def __init__(self, base_url: str, model: str, temperature: float = 0.2, max_tokens: int = 2048,
                 api_key: str = "none", timeout_s: int = 600, extra: dict | None = None):
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.model = model
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.api_key = api_key
        self.timeout_s = timeout_s
        self.extra = extra or {}

    def chat(self, messages: list[dict], tools: list[dict], seed: int | None = None) -> Reply:
        body = {"model": self.model, "messages": messages, "tools": tools, "tool_choice": "auto",
                "temperature": self.temperature, "max_tokens": self.max_tokens, **self.extra}
        if seed is not None:
            body["seed"] = seed
        req = urllib.request.Request(self.url, data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json",
                                              "Authorization": f"Bearer {self.api_key}"})
        t0 = time.time()
        for attempt in range(3):
            try:
                with urllib.request.urlopen(req, timeout=self.timeout_s) as r:
                    data = json.loads(r.read())
                break
            except (urllib.error.URLError, TimeoutError) as e:
                if attempt == 2:
                    raise LLMError(f"model server unreachable at {self.url}: {e}") from e
                time.sleep(2 * (attempt + 1))
        msg = data["choices"][0]["message"]
        usage = data.get("usage") or {}
        calls = [ToolCall(c.get("id") or f"call_{i}", c["function"]["name"], c["function"].get("arguments") or {})
                 for i, c in enumerate(msg.get("tool_calls") or [])]
        content = msg.get("content") or ""
        parsed = False
        if not calls and content:
            calls = parse_text_tool_calls(content)
            parsed = bool(calls)
        return Reply(content, calls, usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0),
                     time.time() - t0, data, parsed)


def parse_text_tool_calls(text: str) -> list[ToolCall]:
    """Small models often print the call instead of using the API field. Accept the two common shapes."""
    out = []
    blobs = TOOL_CALL_TAG.findall(text) or JSON_FENCE.findall(text)
    for i, b in enumerate(blobs):
        try:
            d = json.loads(b)
        except json.JSONDecodeError:
            continue
        name = d.get("name") or d.get("tool")
        args = d.get("arguments") or d.get("args") or d.get("parameters") or {}
        if name:
            out.append(ToolCall(f"text_{i}", name, args))
    return out


class ScriptedPolicy:
    """Replays a list of {"tool": name, "args": {...}} then finishes."""

    def __init__(self, calls: list[dict], name: str = "scripted", run_tests_first: bool = True):
        self.model = name
        self.calls = ([{"tool": "run_tests", "args": {}}] if run_tests_first else []) + list(calls) + \
                     [{"tool": "run_tests", "args": {}}, {"tool": "finish", "args": {"summary": name}}]
        self.i = 0

    def chat(self, messages: list[dict], tools: list[dict], seed: int | None = None) -> Reply:
        if self.i >= len(self.calls):
            return Reply("done", [])
        c = self.calls[self.i]
        self.i += 1
        return Reply("", [ToolCall(f"s{self.i}", c["tool"], c["args"])])
