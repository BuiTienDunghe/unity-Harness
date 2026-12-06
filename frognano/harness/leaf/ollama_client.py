"""OpenAI-compatible client adapted to Ollama's /v1 endpoint.

Leaf's loop is unchanged; this client only smooths two differences measured on
Ollama 0.40.19 (Phase 0 probe, 2026-12-01):

* Ollama returns model thinking as ``message.reasoning``; Leaf records
  ``reasoning_content``. The response field is copied across so trajectories keep
  it, and outgoing history sends it back under ``reasoning`` as well.
* Ollama reports an over-long prompt as HTTP 400 with wording that
  ``agent._is_context_overflow`` does not recognise, so the episode would be
  retried as ``llm_query_error`` instead of ending as ``max_context_len``. Such
  errors are re-raised with the ``context_length_exceeded`` marker.

Two additions for running several episodes at once (decided 2026-12-07):

* ``max_concurrent_requests`` caps how many requests the clients of this
  process have in flight together. Ollama sizes its KV cache when it loads the
  model and queues extra requests itself, so the cap is not about GPU memory:
  it fixes the harness's concurrency whatever Ollama is configured with, and it
  makes the time a request waits for its turn measurable (``queue_wait_sec``),
  so that the agent's time limit can leave it out.
* ``set_sampling_seed`` sends a sampling seed with every request, the same for
  a task's seed index in every condition, so conditions start from the same
  random draws. GPU sampling is not bit-exact, so it does not make a rerun
  identical.
"""

from __future__ import annotations

import threading
import time
from dataclasses import replace
from typing import Any

from frognano.harness.leaf.agent import LeafConfig, OpenAIChatClient

_OLLAMA_OVERFLOW_MARKERS = (
    "the prompt is longer than the context length",
    "exceeds the available context size",
)


class ContextLengthExceededError(RuntimeError):
    """The serving endpoint rejected the prompt for exceeding its context."""


_gates: dict[int, threading.Semaphore] = {}
_gates_lock = threading.Lock()


def _shared_gate(limit: int | None) -> threading.Semaphore | None:
    """One semaphore per limit, shared by every client of the process."""
    if not limit or limit <= 0:
        return None
    with _gates_lock:
        return _gates.setdefault(int(limit), threading.Semaphore(int(limit)))


class OllamaChatClient(OpenAIChatClient):
    # Class defaults, so a client made without __init__ (tests) still works.
    _gate: threading.Semaphore | None = None
    sampling_seed: int | None = None
    queue_wait_sec: float = 0.0
    llm_sec: float = 0.0

    def __init__(
        self, config: LeafConfig, *, max_concurrent_requests: int | None = None
    ) -> None:
        super().__init__(config)
        self._gate = _shared_gate(max_concurrent_requests)
        self.queue_wait_sec = 0.0
        self.llm_sec = 0.0

    def set_sampling_seed(self, seed: int) -> None:
        self.sampling_seed = int(seed)
        self.config = replace(
            self.config, extra_body={**(self.config.extra_body or {}), "seed": seed}
        )

    def complete(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]],
    ) -> Any:
        asked = time.monotonic()
        if self._gate is not None:
            self._gate.acquire()
        started = time.monotonic()
        self.queue_wait_sec += started - asked
        try:
            response = super().complete(_outgoing(messages), tools=tools)
        except Exception as exc:
            if is_ollama_context_overflow(exc):
                raise ContextLengthExceededError(
                    f"context_length_exceeded: {exc}"
                ) from exc
            raise
        finally:
            self.llm_sec += time.monotonic() - started
            if self._gate is not None:
                self._gate.release()
        for choice in getattr(response, "choices", None) or []:
            message = getattr(choice, "message", None)
            if message is None or getattr(message, "reasoning_content", None):
                continue
            reasoning = getattr(message, "reasoning", None)
            if reasoning:
                setattr(message, "reasoning_content", reasoning)
        return response


def is_ollama_context_overflow(error: Exception) -> bool:
    message = str(error).lower()
    return any(marker in message for marker in _OLLAMA_OVERFLOW_MARKERS)


def _outgoing(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    result = []
    for message in messages:
        reasoning = message.get("reasoning_content")
        if (
            message.get("role") == "assistant"
            and reasoning
            and "reasoning" not in message
        ):
            message = {**message, "reasoning": reasoning}
        result.append(message)
    return result
