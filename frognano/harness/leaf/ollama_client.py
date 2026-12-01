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
"""

from __future__ import annotations

from typing import Any

from frognano.harness.leaf.agent import OpenAIChatClient

_OLLAMA_OVERFLOW_MARKERS = (
    "the prompt is longer than the context length",
    "exceeds the available context size",
)


class ContextLengthExceededError(RuntimeError):
    """The serving endpoint rejected the prompt for exceeding its context."""


class OllamaChatClient(OpenAIChatClient):
    def complete(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]],
    ) -> Any:
        try:
            response = super().complete(_outgoing(messages), tools=tools)
        except Exception as exc:
            if is_ollama_context_overflow(exc):
                raise ContextLengthExceededError(
                    f"context_length_exceeded: {exc}"
                ) from exc
            raise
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
