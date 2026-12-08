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

A GPU temperature hold (2026-12-07, after the GPU reached 83 C during P5):
with ``gpu_temp_pause_c`` set, a request is not sent while the hottest GPU
reported by nvidia-smi is at or above it; it waits, holding the request cap,
until the GPU has cooled to ``gpu_temp_resume_c``. The wait counts as queue
time (left out of the agent's time limit) and is also kept as
``thermal_wait_sec``. A request already running is not interrupted.

Scheduled rests (asked for by the project owner on 2026-12-07): with
``rest_every_min`` and ``rest_min`` set, once the clients of the process have
been sending requests for ``rest_every_min`` minutes, no request starts for
the next ``rest_min`` minutes, so the GPU cools down whatever its temperature.
The rest is counted the same way as a temperature hold.

Thinking cut-offs (2026-12-08, after P5): in P5, 16 of Qwen3.5-4B's 22 failed
episodes and 20 of Spark-X2.6-4B's 24 ended because one turn spent all of
``max_tokens_per_turn`` thinking and returned neither text nor a tool call, which
ends Leaf's loop. With ``retry_thinking_cutoff`` set, such a turn is asked once
more with thinking off (``reasoning_effort: "none"``, which Ollama 0.40.19 honours
on /v1 for both models; ``think: false`` is ignored there) and the second answer
is the one Leaf sees. The cut answer is dropped, not added to the history; each
cut-off is kept in ``thinking_cutoffs``. Every other turn, including the next
one, is asked with thinking as configured. A turn cut again is returned as it is.
"""

from __future__ import annotations

import logging
import subprocess
import threading
import time
from dataclasses import replace
from typing import Any

from frognano.harness.leaf.agent import LeafConfig, OpenAIChatClient, _is_length_finish

_OLLAMA_OVERFLOW_MARKERS = (
    "the prompt is longer than the context length",
    "exceeds the available context size",
)


class ContextLengthExceededError(RuntimeError):
    """The serving endpoint rejected the prompt for exceeding its context."""


logger = logging.getLogger(__name__)
_gates: dict[int, threading.Semaphore] = {}
_gates_lock = threading.Lock()
_THERMAL_POLL_SEC = 10.0
# Scheduled rests, shared by every client of the process: when the current
# working period began (None until the first request).
_duty_lock = threading.Lock()
_duty = {"since": None}


def gpu_temperature() -> int | None:
    """The hottest GPU's temperature in C, or None if nvidia-smi cannot say."""
    try:
        out = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=temperature.gpu",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        ).stdout
        values = [int(item) for item in out.split() if item.strip().isdigit()]
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    return max(values) if values else None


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
    thermal_wait_sec: float = 0.0
    gpu_temp_pause_c: int | None = None
    gpu_temp_resume_c: int | None = None
    rest_every_min: float | None = None
    rest_min: float | None = None
    retry_thinking_cutoff: bool = False
    turns: int = 0
    # A tuple here, so no list is shared between clients; each client gets its own.
    thinking_cutoffs: tuple[dict[str, Any], ...] | list[dict[str, Any]] = ()

    def __init__(
        self,
        config: LeafConfig,
        *,
        max_concurrent_requests: int | None = None,
        gpu_temp_pause_c: int | None = None,
        gpu_temp_resume_c: int | None = None,
        rest_every_min: float | None = None,
        rest_min: float | None = None,
        retry_thinking_cutoff: bool = False,
    ) -> None:
        super().__init__(config)
        self.rest_every_min = rest_every_min
        self.rest_min = rest_min
        self.retry_thinking_cutoff = bool(retry_thinking_cutoff)
        self.turns = 0
        self.thinking_cutoffs = []
        self._gate = _shared_gate(max_concurrent_requests)
        self.queue_wait_sec = 0.0
        self.llm_sec = 0.0
        self.thermal_wait_sec = 0.0
        self.gpu_temp_pause_c = gpu_temp_pause_c
        self.gpu_temp_resume_c = (
            gpu_temp_resume_c
            if gpu_temp_resume_c is not None
            else (None if gpu_temp_pause_c is None else gpu_temp_pause_c - 10)
        )

    def _rest(self) -> float:
        """Seconds of scheduled rest taken before this request."""
        if not self.rest_every_min or not self.rest_min:
            return 0.0
        with _duty_lock:
            now = time.monotonic()
            if _duty["since"] is None:
                _duty["since"] = now
                return 0.0
            if now - _duty["since"] < self.rest_every_min * 60:
                return 0.0
            logger.warning(
                "Scheduled rest: no model request for %s min (after %s min of work)",
                self.rest_min,
                self.rest_every_min,
            )
            time.sleep(self.rest_min * 60)
            _duty["since"] = time.monotonic()
            return _duty["since"] - now

    def _cool_down(self) -> float:
        """Seconds spent resting or waiting for the GPU to cool before this request."""
        rested = self._rest()
        if self.gpu_temp_pause_c is None:
            return rested
        temperature = gpu_temperature()
        if temperature is None or temperature < self.gpu_temp_pause_c:
            return rested
        started = time.monotonic()
        logger.warning(
            "GPU at %s C (limit %s C): holding model requests until %s C",
            temperature,
            self.gpu_temp_pause_c,
            self.gpu_temp_resume_c,
        )
        while temperature is not None and temperature > self.gpu_temp_resume_c:
            time.sleep(_THERMAL_POLL_SEC)
            temperature = gpu_temperature()
        waited = time.monotonic() - started
        logger.warning("GPU at %s C after %.0f s: resuming", temperature, waited)
        return rested + waited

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
        self.turns += 1
        response = self._request(messages, tools)
        if not self.retry_thinking_cutoff or not self._cut_while_thinking(response):
            return response
        cut = response
        response = self._request(messages, tools, thinking=False)
        record = _cutoff_record(self.turns, cut, response)
        self.thinking_cutoffs = [*self.thinking_cutoffs, record]
        logger.warning(
            "Turn %d spent %s tokens thinking (%d chars) with no answer; "
            "asked again with thinking off: %d tool call(s)%s",
            self.turns,
            record["completion_tokens"],
            record["reasoning_chars"],
            record["retry_tool_calls"],
            ", cut again" if record["retry_cut"] else "",
        )
        return response

    def _cut_while_thinking(self, response: Any) -> bool:
        """Whether the turn hit max_tokens_per_turn with no text and no tool call.

        Mirrors LeafAgent._length_exit_reason: a cut that reaches the context
        limit is not a per-turn cut, and asking again would not help it.
        """
        cap = int(self.config.max_tokens_per_turn or 0)
        choices = getattr(response, "choices", None) or []
        if not cap or not choices or not _is_length_finish(choices[0]):
            return False
        message = getattr(choices[0], "message", None)
        if getattr(message, "tool_calls", None):
            return False
        if str(getattr(message, "content", None) or "").strip():
            return False
        usage = getattr(response, "usage", None)
        prompt = getattr(usage, "prompt_tokens", None)
        completion = getattr(usage, "completion_tokens", None)
        if isinstance(completion, int):
            if completion < cap:
                return False
            limit = self.config.max_context_tokens
            if isinstance(prompt, int) and limit > 0 and prompt + completion >= limit:
                return False
        return True

    def _request(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        *,
        thinking: bool = True,
    ) -> Any:
        asked = time.monotonic()
        if self._gate is not None:
            self._gate.acquire()
        try:
            self.thermal_wait_sec += self._cool_down()
        except BaseException:
            if self._gate is not None:
                self._gate.release()
            raise
        started = time.monotonic()
        self.queue_wait_sec += started - asked
        config = None
        try:
            if not thinking:
                # For this request only; restored below whatever happens.
                config = self.config
                self.config = replace(
                    config,
                    extra_body={
                        **(config.extra_body or {}),
                        "reasoning_effort": "none",
                    },
                )
            response = super().complete(_outgoing(messages), tools=tools)
        except Exception as exc:
            if is_ollama_context_overflow(exc):
                raise ContextLengthExceededError(
                    f"context_length_exceeded: {exc}"
                ) from exc
            raise
        finally:
            if config is not None:
                self.config = config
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


def _cutoff_record(turn: int, cut: Any, retry: Any) -> dict[str, Any]:
    """What a thinking cut-off cost and what asking again gave."""
    message = cut.choices[0].message
    reasoning = getattr(message, "reasoning_content", None) or ""
    retry_choices = getattr(retry, "choices", None) or []
    retry_message = (
        getattr(retry_choices[0], "message", None) if retry_choices else None
    )
    return {
        "turn": turn,
        "completion_tokens": getattr(
            getattr(cut, "usage", None), "completion_tokens", None
        ),
        "reasoning_chars": len(str(reasoning)),
        "retry_tool_calls": len(getattr(retry_message, "tool_calls", None) or []),
        "retry_content_chars": len(str(getattr(retry_message, "content", None) or "")),
        "retry_cut": bool(retry_choices) and _is_length_finish(retry_choices[0]),
    }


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
