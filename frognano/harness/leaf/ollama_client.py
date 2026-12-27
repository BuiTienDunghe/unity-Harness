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
``max_thinking_cutoffs`` caps how many turns an episode may rescue this way, so a
stuck episode cannot burn ``max_tokens_per_turn`` on every step. With
``abort_thinking_loop`` or ``thinking_budget_chars`` set, thinking turns are
streamed and closed early as soon as a degenerate repetition spiral or the
character budget is reached, before ``max_tokens_per_turn`` tokens are spent.

Request log (2026-12-10, for loop control): every request is kept in
``requests`` with its turn, whether it thought, whether it streamed, its
seconds at the server (prompt processing and generation together) and the
token counts the server reported (``prompt_tokens`` is the whole prompt, not
the part that missed the prompt cache). A streamed request also has
``first_token_sec``, the time to its first streamed piece, which is mostly
prompt processing. P5 kept only each episode's total model time, so the cost
of a thinking token at a given context length could only be fitted across
episodes; per-request points make that fit much tighter. The log changes
nothing that is sent.

Turn plans (2026-12-10, loop control G1): `complete` may be given a
``TurnPlan`` for the turn (frognano/harness/leaf_unity/thinking_policy.py). It
then asks with thinking off, or streams the thinking with the plan's character
budget and loop detector; a turn whose thinking is stopped or cut is asked once
more with thinking off and with the model's own notes so far added to the last
tool result (``commit_on_cut``), and is kept in ``commits``, not in
``thinking_cutoffs``. Without a plan nothing changes.

Repeat check (2026-12-11, after the Qwen loop pilot): in the pilot's cap arm,
12 of the 18 commits after a loop stop repeated a call already made since the
project last changed (3.6% of ordinary turns did). A plan with ``avoid_calls``
asks such a commit once more, thinking off, to make another call, and keeps
the second answer when it has a tool call.

Two v2 changes (2026-12-13, after the Qwen3.5 floor probe):

* Token-repeat aborts. Ollama stops a generation that repeats itself with HTTP
  500 "prediction aborted, token repeat limit reached". The SDK retried that
  up to ``max_retries`` times, and LeafAgent then ended the episode as
  ``llm_query_error``, which the runner retried as a new attempt: in the floor
  probe FrogNano-4B's c1-spike-normal was solved on attempt 2, a success the
  first attempt never had. With ``repeat_abort_as_cut`` the request is sent
  without the SDK's retries, and an abort is returned as a turn cut while
  thinking (finish_reason "length", ``early_abort`` "token_repeat_limit"), with
  whatever reasoning had streamed. A plan's ``commit_on_cut`` then rescues it
  like any cut; without one Leaf ends the episode as ``max_tokens_per_turn``.
  Other errors the SDK would retry are sent again with its retries.
* Token counts of streams closed early. A stream stopped by a budget or the
  loop detector is closed before the server sends usage, so its request had
  no ``completion_tokens`` (107 of Qwen3.5-4B's and 236 of Spark's requests in
  the loop pilot's cap arm). Such a record now has ``completion_tokens_est``,
  the generated text counted with the run's tokenizer (``FROGNANO_TOKENIZER``,
  else bytes/4), and ``completion_tokens_source``; ``completion_tokens`` stays
  what the server reported.
"""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import threading
import time
from collections import Counter
from dataclasses import dataclass, replace
from types import SimpleNamespace
from typing import Any, Callable

from frognano.harness.leaf.agent import (
    LeafConfig,
    OpenAIChatClient,
    _is_length_finish,
    _load_huggingface_tokenizer,
)

_OLLAMA_OVERFLOW_MARKERS = (
    "the prompt is longer than the context length",
    "exceeds the available context size",
)
_OLLAMA_REPEAT_ABORT_MARKER = "token repeat limit"
REPEAT_ABORT = "token_repeat_limit"


class ContextLengthExceededError(RuntimeError):
    """The serving endpoint rejected the prompt for exceeding its context."""


logger = logging.getLogger(__name__)
_gates: dict[int, threading.Semaphore] = {}
_gates_lock = threading.Lock()
_THERMAL_POLL_SEC = 10.0
_STREAM_CHECK_STEP_CHARS = 512
_BACKTRACK_RE = re.compile(
    r"\b(?:wait(?=[,.\s])|actually(?=[,.\s])|hmm+\b|let me reconsider\b|no,\s*wait\b)",
    re.IGNORECASE,
)
# Scheduled rests, shared by every client of the process: when the current
# working period began (None until the first request).
_duty_lock = threading.Lock()
_duty = {"since": None}


@dataclass(frozen=True)
class LoopDetector:
    """Thresholds of `detect_thinking_loop`; the defaults are the P5 calibration.

    Thresholds were calibrated on the 2,205 normal turns and 36 pure-thinking
    cut-off turns of P5 (0.25-0.30% false-positive rate on normal turns; catches
    87.5% of Qwen cut-offs with 68% token savings and 40% of Spark cut-offs early):
    1. Exact duplicate paragraph (>= 50 chars) repeated >= 6 times in the last 8k chars.
    2. Sliding 60-char n-gram uniqueness < 45% across the trailing 3k chars.
    3. Severe self-doubt spiral: >= 90 backtrack markers after 16k chars.
    """

    min_chars: int = 6000
    duplicate_lines: int = 6
    ngram_unique_below: float = 0.45
    backtrack_markers: int = 90
    backtrack_min_chars: int = 16000

    def detect(self, text: str) -> str | None:
        length = len(text)
        if length < self.min_chars:
            return None
        tail_paras = [
            line.strip()
            for line in text[-8000:].splitlines()
            if len(line.strip()) >= 50
        ]
        if (
            tail_paras
            and Counter(tail_paras).most_common(1)[0][1] >= self.duplicate_lines
        ):
            return "duplicate_paragraph"
        tail_window = text[-3000:]
        if len(tail_window) >= 2400:
            windows = [
                tail_window[index : index + 60]
                for index in range(0, len(tail_window) - 60, 20)
            ]
            if windows and len(set(windows)) / len(windows) < self.ngram_unique_below:
                return "ngram_loop"
        if (
            length >= self.backtrack_min_chars
            and len(_BACKTRACK_RE.findall(text)) >= self.backtrack_markers
        ):
            return "backtrack_spiral"
        return None


DEFAULT_LOOP_DETECTOR = LoopDetector()


def detect_thinking_loop(text: str) -> str | None:
    """Identify a degenerate thinking loop from its accumulated reasoning text
    (P5 thresholds, `LoopDetector`)."""
    return DEFAULT_LOOP_DETECTOR.detect(text)


@dataclass(frozen=True)
class TurnPlan:
    """How one turn is asked, decided by loop control before the request.

    - `think`: False asks with thinking off (`reasoning_effort: "none"`).
    - `budget_chars`: the turn's thinking is streamed and stopped at this many
      characters; None leaves only max_tokens_per_turn.
    - `loop_detector`: stop the thinking as soon as it loops (None: do not look).
    - `commit_on_cut`: when the thinking is stopped or cut, ask once more with
      thinking off, giving the model its own notes so far, so the turn still
      ends in an action. A stopped turn without this would end the episode.
    - `avoid_calls`: the calls (`canonical_call`) already made since the
      project last changed. When given, a commit that repeats one of them is
      asked once more to make a different call (None: do not check).
    """

    phase: str = ""
    think: bool = True
    budget_chars: int | None = None
    loop_detector: LoopDetector | None = None
    commit_on_cut: bool = False
    avoid_calls: frozenset[tuple[str, str]] | None = None


def canonical_call(name: Any, arguments: Any) -> tuple[str, str]:
    """A tool call as (name, arguments with sorted keys), so two calls that
    would do the same thing compare equal whatever their key order or spacing."""
    text = arguments if isinstance(arguments, str) else json.dumps(arguments or {})
    try:
        parsed = json.loads(text or "{}")
    except (TypeError, ValueError):
        return str(name or ""), str(text or "").strip()
    return str(name or ""), json.dumps(parsed, sort_keys=True, ensure_ascii=False)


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
    max_thinking_cutoffs: int | None = None
    abort_thinking_loop: bool = False
    thinking_budget_chars: int | None = None
    repeat_abort_as_cut: bool = False
    # v8, set by its chat client: stop a turn's thinking after this many seconds, and end a request
    # at once when the harness has nothing more to ask (raises StoppedByHarness).
    think_sec: float | None = None
    stop_when: Any = None
    # A callable that returns True when somebody outside has cancelled the run
    # (raises RunCancelled, not StoppedByHarness).
    cancelled: Any = None
    # A LiveText (live_text.py): gets the text of the turn while it streams. Read-only.
    live: Any = None
    turns: int = 0
    # A tuple here, so no list is shared between clients; each client gets its own.
    thinking_cutoffs: tuple[dict[str, Any], ...] | list[dict[str, Any]] = ()
    # One record per request sent (turn, seconds, tokens); see _request_record.
    requests: tuple[dict[str, Any], ...] | list[dict[str, Any]] = ()
    # Turns of a TurnPlan whose thinking was stopped or cut and that were asked
    # again with thinking off (commit_on_cut); kept apart from thinking_cutoffs.
    commits: tuple[dict[str, Any], ...] | list[dict[str, Any]] = ()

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
        max_thinking_cutoffs: int | None = None,
        abort_thinking_loop: bool = False,
        thinking_budget_chars: int | None = None,
        repeat_abort_as_cut: bool = False,
    ) -> None:
        super().__init__(config)
        self.repeat_abort_as_cut = bool(repeat_abort_as_cut)
        self.rest_every_min = rest_every_min
        self.rest_min = rest_min
        self.retry_thinking_cutoff = bool(retry_thinking_cutoff)
        self.max_thinking_cutoffs = max_thinking_cutoffs
        self.abort_thinking_loop = bool(abort_thinking_loop)
        self.thinking_budget_chars = thinking_budget_chars
        self.turns = 0
        self.thinking_cutoffs = []
        self.requests = []
        self.commits = []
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

    def _can_retry_cutoff(self) -> bool:
        if not self.retry_thinking_cutoff:
            return False
        if self.max_thinking_cutoffs is None:
            return True
        return len(self.thinking_cutoffs) < self.max_thinking_cutoffs

    def complete(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]],
        plan: TurnPlan | None = None,
    ) -> Any:
        self.turns += 1
        if plan is not None:
            return self._complete_planned(messages, tools, plan)
        can_retry = self._can_retry_cutoff()
        response, early_abort = self._request(
            messages,
            tools,
            budget_chars=self.thinking_budget_chars if can_retry else None,
            loop_detector=DEFAULT_LOOP_DETECTOR if self.abort_thinking_loop else None,
        )
        if not can_retry or (
            early_abort is None and not self._cut_while_thinking(response)
        ):
            return response
        return self._retry_without_thinking(messages, tools, response, early_abort)

    def _complete_planned(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]], plan: Any
    ) -> Any:
        """A turn asked as loop control planned it (see TurnPlan).

        Every response returned here that has an action carries usage, so
        LeafAgent's context count follows what was sent, not the full history
        (loop control may send a shorter view of it).
        """
        if not plan.think:
            response, _ = self._request(messages, tools, thinking=False)
            return ensure_usage(response, messages)
        response, early_abort = self._request(
            messages,
            tools,
            budget_chars=plan.budget_chars,
            loop_detector=plan.loop_detector,
        )
        if early_abort is None and not self._cut_while_thinking(response):
            return ensure_usage(response, messages)
        if plan.commit_on_cut:
            reasoning = _reasoning_text(response)
            noted = with_plan_note(messages, reasoning)
            answer, _ = self._request(noted, tools, thinking=False, purpose="commit")
            record = _commit_record(
                self.turns, plan, response, answer, early_abort=early_abort
            )
            sent, kept = noted, answer
            if plan.avoid_calls is not None:
                sent, kept = self._avoid_repeat(noted, tools, plan, answer, record)
            self.commits = [*self.commits, record]
            logger.warning(
                "Turn %d (%s): thinking stopped after %d chars (%s); asked to act "
                "with thinking off: %d tool call(s)%s",
                self.turns,
                plan.phase,
                record["reasoning_chars"],
                record["reason"],
                record["commit_tool_calls"],
                ", a repeat: asked again" if record.get("reasked") else "",
            )
            return ensure_usage(kept, sent)
        if self._can_retry_cutoff():
            return self._retry_without_thinking(messages, tools, response, early_abort)
        return response

    def _avoid_repeat(
        self,
        noted: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        plan: Any,
        answer: Any,
        record: dict[str, Any],
    ) -> tuple[list[dict[str, Any]], Any]:
        """A commit that repeats a call made since the project last changed is
        asked once more, thinking off, to make another call (its result is
        already above and would be the same). The second answer is kept only
        if it has a tool call: a commit without one would end the episode.
        Returns what was sent for the answer kept, and that answer."""
        repeats = _repeated_calls(answer, plan.avoid_calls)
        record["repeat"] = bool(repeats)
        record["reasked"] = False
        if not repeats:
            return noted, answer
        again = _with_note(noted, repeat_note(repeats[0]))
        second, _ = self._request(again, tools, thinking=False, purpose="commit_reask")
        calls = _tool_calls_of(second)
        record.update(
            reasked=True,
            reask_tool_calls=len(calls),
            reask_repeat=bool(_repeated_calls(second, plan.avoid_calls)),
            kept="reask" if calls else "first",
        )
        return (again, second) if calls else (noted, answer)

    def _retry_without_thinking(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        cut: Any,
        early_abort: str | None,
    ) -> Any:
        response, _ = self._request(messages, tools, thinking=False, purpose="retry")
        record = _cutoff_record(self.turns, cut, response, early_abort=early_abort)
        self.thinking_cutoffs = [*self.thinking_cutoffs, record]
        logger.warning(
            "Turn %d spent %s tokens thinking (%d chars%s) with no answer; "
            "asked again with thinking off: %d tool call(s)%s",
            self.turns,
            record["completion_tokens"],
            record["reasoning_chars"],
            f", aborted: {early_abort}" if early_abort else "",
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

    @staticmethod
    def _should_stream(
        *,
        thinking: bool,
        budget_chars: int | None,
        loop_detector: LoopDetector | None,
    ) -> bool:
        return thinking and (loop_detector is not None or bool(budget_chars))

    def _create_stream(
        self, messages: list[dict[str, Any]], *, tools: list[dict[str, Any]]
    ) -> Any:
        kwargs: dict[str, Any] = {
            "model": self.config.model,
            "messages": messages,
            "tools": tools,
            "tool_choice": "auto",
            "temperature": self.config.temperature,
            "parallel_tool_calls": self.config.parallel_tool_calls,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if self.config.max_tokens_per_turn is not None:
            kwargs["max_completion_tokens"] = self.config.max_tokens_per_turn
        if self.config.extra_body:
            kwargs["extra_body"] = self.config.extra_body
        return self._call(lambda: self.client.chat.completions.create(**kwargs))

    def _call(self, call: Callable[[], Any]) -> Any:
        """Run `call`, which sends a request with `self.client`.

        With `repeat_abort_as_cut` the first try goes without the SDK's
        retries, so a token-repeat abort is not generated again up to
        max_retries times; another error the SDK would retry is sent again
        with its usual retries.
        """
        if not self.repeat_abort_as_cut:
            return call()
        retrying = self.client
        self.client = retrying.with_options(max_retries=0)
        try:
            return call()
        except Exception as exc:  # noqa: BLE001
            if is_ollama_repeat_abort(exc) or not _sdk_would_retry(exc):
                raise
        finally:
            self.client = retrying
        return call()

    def _complete_stream(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]],
        budget_chars: int | None,
        loop_detector: LoopDetector | None,
    ) -> tuple[Any, str | None]:
        asked = time.monotonic()
        first_piece: float | None = None
        stream = self._create_stream(messages, tools=tools)
        reasoning_parts: list[str] = []
        content_parts: list[str] = []
        tool_calls_by_index: dict[int, dict[str, str]] = {}
        finish_reason: str | None = None
        usage: Any = None
        reasoning_len = 0
        next_check = _STREAM_CHECK_STEP_CHARS
        early_abort: str | None = None
        budget = budget_chars or None

        try:
            for chunk in stream:
                if self.stop_when is not None and self.stop_when():
                    raise StoppedByHarness
                if self.cancelled is not None and self.cancelled():
                    raise RunCancelled
                chunk_usage = getattr(chunk, "usage", None)
                if chunk_usage is not None:
                    usage = chunk_usage
                choices = getattr(chunk, "choices", None) or []
                if not choices:
                    continue
                choice = choices[0]
                if getattr(choice, "finish_reason", None):
                    finish_reason = choice.finish_reason
                delta = getattr(choice, "delta", None)
                if delta is None:
                    continue
                piece_reasoning = getattr(delta, "reasoning_content", None) or getattr(
                    delta, "reasoning", None
                )
                if first_piece is None and (
                    piece_reasoning
                    or getattr(delta, "content", None)
                    or getattr(delta, "tool_calls", None)
                ):
                    first_piece = time.monotonic() - asked
                if piece_reasoning:
                    text = str(piece_reasoning)
                    reasoning_parts.append(text)
                    reasoning_len += len(text)
                piece_content = getattr(delta, "content", None)
                if piece_content:
                    content_parts.append(str(piece_content))
                for call_delta in getattr(delta, "tool_calls", None) or []:
                    idx = int(getattr(call_delta, "index", 0) or 0)
                    slot = tool_calls_by_index.setdefault(
                        idx, {"id": "", "name": "", "arguments": ""}
                    )
                    if getattr(call_delta, "id", None):
                        slot["id"] += str(call_delta.id)
                    fn = getattr(call_delta, "function", None)
                    if fn is not None:
                        if getattr(fn, "name", None):
                            slot["name"] += str(fn.name)
                        if getattr(fn, "arguments", None):
                            slot["arguments"] += str(fn.arguments)
                self._show_live(reasoning_parts, content_parts, tool_calls_by_index)

                if not content_parts and not tool_calls_by_index:
                    if budget is not None and reasoning_len >= budget:
                        early_abort = "thinking_budget"
                        finish_reason = "length"
                        break
                    if (
                        self.think_sec
                        and first_piece is not None
                        and time.monotonic() - asked - first_piece >= self.think_sec
                    ):
                        early_abort = "thinking_time"
                        finish_reason = "length"
                        break
                    if loop_detector is not None and reasoning_len >= next_check:
                        next_check = reasoning_len + _STREAM_CHECK_STEP_CHARS
                        reason = loop_detector.detect("".join(reasoning_parts))
                        if reason is not None:
                            early_abort = reason
                            finish_reason = "length"
                            break
        except Exception as exc:  # noqa: BLE001
            if not (self.repeat_abort_as_cut and is_ollama_repeat_abort(exc)):
                raise
            early_abort = REPEAT_ABORT
            finish_reason = "length"
        finally:
            close_fn = getattr(stream, "close", None)
            if callable(close_fn):
                try:
                    close_fn()
                except Exception:  # noqa: BLE001
                    pass

        assembled_calls = [
            SimpleNamespace(
                id=slot["id"] or f"call_{idx}",
                type="function",
                function=SimpleNamespace(
                    name=slot["name"], arguments=slot["arguments"]
                ),
            )
            for idx, slot in sorted(tool_calls_by_index.items())
            if slot["name"]
        ]
        reasoning_text = "".join(reasoning_parts)
        message = SimpleNamespace(
            role="assistant",
            content="".join(content_parts),
            reasoning=reasoning_text or None,
            reasoning_content=reasoning_text or None,
            tool_calls=assembled_calls or None,
        )
        # If aborted early before completion_tokens reached max_tokens_per_turn,
        # keep usage=None on the cut response so LeafAgent._length_exit_reason
        # classifies an un-retried cut as max_tokens_per_turn rather than
        # max_context_len.
        effective_usage = None if early_abort is not None else usage
        response = SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=message,
                    finish_reason=finish_reason or "stop",
                )
            ],
            usage=effective_usage,
            # What the server reported, for the request log only.
            usage_seen=usage,
            first_token_sec=first_piece,
        )
        return response, early_abort

    def _show_live(
        self,
        reasoning_parts: list[str],
        content_parts: list[str],
        tool_calls_by_index: dict[int, dict[str, str]],
    ) -> None:
        """Hand the text so far to self.live, at most when it is due. Never raises."""
        live = self.live
        if live is None:
            return
        try:
            if live.due():
                tool = tool_calls_by_index[max(tool_calls_by_index)]["name"] if tool_calls_by_index else ""
                live.update(self.turns, "".join(reasoning_parts), "".join(content_parts), tool)
        except Exception:  # noqa: BLE001
            logger.debug("live text failed", exc_info=True)

    def _request(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        *,
        thinking: bool = True,
        budget_chars: int | None = None,
        loop_detector: LoopDetector | None = None,
        purpose: str = "turn",
    ) -> tuple[Any, str | None]:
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
        early_abort: str | None = None
        streamed = False
        elapsed = 0.0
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
            outgoing = _outgoing(messages)
            if (thinking and self.think_sec) or self._should_stream(
                thinking=thinking,
                budget_chars=budget_chars,
                loop_detector=loop_detector,
            ):
                streamed = True
                response, early_abort = self._complete_stream(
                    outgoing,
                    tools=tools,
                    budget_chars=budget_chars,
                    loop_detector=loop_detector,
                )
            else:
                response = self._call(
                    lambda: OpenAIChatClient.complete(self, outgoing, tools=tools)
                )
        except Exception as exc:
            if is_ollama_context_overflow(exc):
                raise ContextLengthExceededError(
                    f"context_length_exceeded: {exc}"
                ) from exc
            if not (self.repeat_abort_as_cut and is_ollama_repeat_abort(exc)):
                raise
            response, early_abort = _cut_response(), REPEAT_ABORT
        finally:
            if config is not None:
                self.config = config
            elapsed = time.monotonic() - started
            self.llm_sec += elapsed
            if self._gate is not None:
                self._gate.release()
        if early_abort == REPEAT_ABORT:
            logger.warning(
                "Turn %d: Ollama aborted the generation (token repeat limit); "
                "kept as a turn cut while thinking",
                self.turns,
            )
        for choice in getattr(response, "choices", None) or []:
            message = getattr(choice, "message", None)
            if message is None or getattr(message, "reasoning_content", None):
                continue
            reasoning = getattr(message, "reasoning", None)
            if reasoning:
                setattr(message, "reasoning_content", reasoning)
        self.requests = [
            *self.requests,
            _request_record(
                self.turns,
                response,
                thinking=thinking,
                streamed=streamed,
                sec=elapsed,
                early_abort=early_abort,
                purpose=purpose,
            ),
        ]
        return response, early_abort


class StoppedByHarness(Exception):
    """The harness ended a request on purpose (OllamaChatClient.stop_when)."""


class RunCancelled(Exception):
    """Somebody outside cancelled the run (OllamaChatClient.cancelled).

    Not a StoppedByHarness: v8 turns that one into "every visible test passes".
    """


PLAN_NOTE_CHARS = 1000
PLAN_NOTE_HEADER = (
    "[harness] Your thinking for this turn was stopped before it reached an "
    "action. Your notes so far:"
)
PLAN_NOTE_FOOTER = (
    "Now make the single most useful next tool call, without thinking further."
)


def plan_note(reasoning: str, limit: int = PLAN_NOTE_CHARS) -> str:
    """The end of a stopped turn's thinking, each line once, at most `limit`
    characters: what the model meant to do next, without its repetitions."""
    seen: set[str] = set()
    lines: list[str] = []
    for line in str(reasoning or "").splitlines():
        text = line.strip()
        if text and text not in seen:
            seen.add(text)
            lines.append(text)
    note = "\n".join(lines)
    return note[-limit:] if len(note) > limit else note


def with_plan_note(
    messages: list[dict[str, Any]], reasoning: str
) -> list[dict[str, Any]]:
    """`messages` with the stopped turn's notes added to the last message.

    The notes go into the last tool result (or the task, on the first turn),
    never into a new user message: Qwen3.5's template keeps earlier reasoning
    only after the last user message, so a new one would change the whole
    prompt. The dicts given are not changed; the note is sent once and never
    enters the agent's history.
    """
    body = "\n".join(
        part
        for part in (PLAN_NOTE_HEADER, plan_note(reasoning), PLAN_NOTE_FOOTER)
        if part
    )
    return _with_note(messages, body)


REPEAT_NOTE_ARGS_CHARS = 200


def repeat_note(call: tuple[str, str]) -> str:
    """What a commit that repeated `call` (`canonical_call`) is told."""
    name, arguments = call
    if len(arguments) > REPEAT_NOTE_ARGS_CHARS:
        arguments = arguments[:REPEAT_NOTE_ARGS_CHARS] + "..."
    return (
        f"[harness] {name} {arguments} repeats a call you already made since the "
        "project last changed: its result is above and would be the same. Make a "
        "different tool call that moves the task forward, without thinking further."
    )


def _with_note(messages: list[dict[str, Any]], body: str) -> list[dict[str, Any]]:
    """`messages` with `body` added to the last message (see with_plan_note)."""
    if not messages:
        return messages
    last = dict(messages[-1])
    last["content"] = f"{str(last.get('content') or '').rstrip()}\n\n{body}"
    return [*messages[:-1], last]


def _tool_calls_of(response: Any) -> list[Any]:
    choices = getattr(response, "choices", None) or []
    message = getattr(choices[0], "message", None) if choices else None
    return list(getattr(message, "tool_calls", None) or [])


def _repeated_calls(
    response: Any, avoid: frozenset[tuple[str, str]] | None
) -> list[tuple[str, str]]:
    """The calls of `response` that are in `avoid`, in order."""
    if not avoid:
        return []
    keys = [
        canonical_call(
            getattr(getattr(call, "function", None), "name", None),
            getattr(getattr(call, "function", None), "arguments", None),
        )
        for call in _tool_calls_of(response)
    ]
    return [key for key in keys if key in avoid]


def _reasoning_text(response: Any) -> str:
    choices = getattr(response, "choices", None) or []
    message = getattr(choices[0], "message", None) if choices else None
    return str(
        getattr(message, "reasoning_content", None)
        or getattr(message, "reasoning", None)
        or ""
    )


def ensure_usage(response: Any, sent: list[dict[str, Any]]) -> Any:
    """A response that has an action, with usage even if the server sent none.

    LeafAgent counts the whole history when a response has no usage. With
    loop control the history may be longer than what was sent, so an estimate
    of what was sent (4 characters a token) stands in. A response with no
    action keeps usage None: LeafAgent then reads it as a per-turn cut.
    """
    if getattr(response, "usage", None) is not None:
        return response
    choices = getattr(response, "choices", None) or []
    message = getattr(choices[0], "message", None) if choices else None
    if (
        not getattr(message, "tool_calls", None)
        and not str(getattr(message, "content", None) or "").strip()
    ):
        return response
    prompt = sum(len(json.dumps(item, ensure_ascii=False)) for item in sent) // 4
    completion = (
        len(_reasoning_text(response)) + len(str(getattr(message, "content", "") or ""))
    ) // 4
    try:
        response.usage = SimpleNamespace(
            prompt_tokens=prompt,
            completion_tokens=completion,
            total_tokens=prompt + completion,
            estimated=True,
        )
    except AttributeError:  # an immutable response object: leave it as it is
        pass
    return response


def _commit_record(
    turn: int, plan: Any, stopped: Any, answer: Any, *, early_abort: str | None
) -> dict[str, Any]:
    """A planned turn whose thinking was stopped, and what asking to act gave."""
    choices = getattr(answer, "choices", None) or []
    message = getattr(choices[0], "message", None) if choices else None
    return {
        "turn": turn,
        "phase": getattr(plan, "phase", ""),
        "reason": early_abort or "max_tokens_per_turn",
        "budget_chars": getattr(plan, "budget_chars", None),
        "reasoning_chars": len(_reasoning_text(stopped)),
        # The whole text: the cut answer never enters the history, so this is its only copy.
        "reasoning": _reasoning_text(stopped),
        "commit_tool_calls": len(getattr(message, "tool_calls", None) or []),
        "commit_content_chars": len(str(getattr(message, "content", None) or "")),
        "commit_cut": bool(choices) and _is_length_finish(choices[0]),
    }


def _request_record(
    turn: int,
    response: Any,
    *,
    thinking: bool,
    streamed: bool,
    sec: float,
    early_abort: str | None,
    purpose: str = "turn",
) -> dict[str, Any]:
    """One model request: its turn, time and tokens (`OllamaChatClient.requests`).

    `sec` is the time the request took at the model server (prompt processing
    and generation), without the wait for a turn or for the GPU to cool; a
    streamed request also has `first_token_sec`. Token counts are the
    server's, when it reported them (a stream closed early may have none).
    """
    choices = getattr(response, "choices", None) or []
    choice = choices[0] if choices else None
    message = getattr(choice, "message", None)
    usage = getattr(response, "usage_seen", None) or getattr(response, "usage", None)
    record: dict[str, Any] = {
        "turn": turn,
        "purpose": purpose,
        "thinking": thinking,
        "streamed": streamed,
        "sec": round(sec, 3),
        "prompt_tokens": _int_or_none(getattr(usage, "prompt_tokens", None)),
        "completion_tokens": _int_or_none(getattr(usage, "completion_tokens", None)),
        "reasoning_chars": len(
            str(
                getattr(message, "reasoning_content", None)
                or getattr(message, "reasoning", None)
                or ""
            )
        ),
        "content_chars": len(str(getattr(message, "content", None) or "")),
        "tool_calls": len(getattr(message, "tool_calls", None) or []),
        "finish_reason": getattr(choice, "finish_reason", None),
    }
    if record["completion_tokens"] is None:
        record["completion_tokens_est"], record["completion_tokens_source"] = (
            estimate_tokens(_generated_text(message))
        )
    first = getattr(response, "first_token_sec", None)
    if isinstance(first, (int, float)):
        record["first_token_sec"] = round(float(first), 3)
    if early_abort is not None:
        record["early_abort"] = early_abort
    return record


def _generated_text(message: Any) -> str:
    """What a response generated: reasoning, text and tool calls."""
    reasoning = getattr(message, "reasoning_content", None) or getattr(
        message, "reasoning", None
    )
    parts = [str(reasoning or ""), str(getattr(message, "content", None) or "")]
    for call in getattr(message, "tool_calls", None) or []:
        function = getattr(call, "function", None)
        parts.append(str(getattr(function, "name", None) or ""))
        parts.append(str(getattr(function, "arguments", None) or ""))
    return "".join(parts)


def estimate_tokens(text: str) -> tuple[int, str]:
    """`text` counted with the run's tokenizer (FROGNANO_TOKENIZER, as Leaf's
    context count), else bytes/4; and which of the two counted it."""
    if not text:
        return 0, "empty"
    tokenizer_id = os.environ.get("FROGNANO_TOKENIZER", "").strip()
    tokenizer = _load_huggingface_tokenizer(tokenizer_id) if tokenizer_id else None
    if tokenizer is not None:
        try:
            return len(tokenizer.encode(text, add_special_tokens=False)), (
                f"huggingface:{tokenizer_id}"
            )
        except Exception:  # noqa: BLE001
            pass
    return (len(text.encode("utf-8")) + 3) // 4, "bytes/4"


def _cut_response(reasoning: str = "") -> Any:
    """A turn cut while thinking: no text, no tool call, finish_reason length,
    and no usage, so LeafAgent reads it as a per-turn cut."""
    message = SimpleNamespace(
        role="assistant",
        content="",
        reasoning=reasoning or None,
        reasoning_content=reasoning or None,
        tool_calls=None,
    )
    return SimpleNamespace(
        choices=[SimpleNamespace(message=message, finish_reason="length")],
        usage=None,
        usage_seen=None,
    )


def _int_or_none(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _cutoff_record(
    turn: int, cut: Any, retry: Any, *, early_abort: str | None = None
) -> dict[str, Any]:
    """What a thinking cut-off cost and what asking again gave."""
    reasoning = _reasoning_text(cut)
    retry_choices = getattr(retry, "choices", None) or []
    retry_message = (
        getattr(retry_choices[0], "message", None) if retry_choices else None
    )
    record: dict[str, Any] = {
        "turn": turn,
        "completion_tokens": getattr(
            getattr(cut, "usage", None), "completion_tokens", None
        ),
        "reasoning_chars": len(reasoning),
        "reasoning": reasoning,
        "retry_tool_calls": len(getattr(retry_message, "tool_calls", None) or []),
        "retry_content_chars": len(str(getattr(retry_message, "content", None) or "")),
        "retry_cut": bool(retry_choices) and _is_length_finish(retry_choices[0]),
    }
    if early_abort is not None:
        record["early_abort"] = early_abort
    return record


def is_ollama_context_overflow(error: Exception) -> bool:
    message = str(error).lower()
    return any(marker in message for marker in _OLLAMA_OVERFLOW_MARKERS)


def is_ollama_repeat_abort(error: Exception) -> bool:
    """Ollama stopped the generation because it kept repeating tokens."""
    return _OLLAMA_REPEAT_ABORT_MARKER in str(error).lower()


def _sdk_would_retry(error: Exception) -> bool:
    """Whether the OpenAI SDK retries this error (connection problems, 408,
    409, 429 and 5xx), as it would with max_retries > 0."""
    try:
        import openai
    except ImportError:  # pragma: no cover - openai is a dependency
        return False
    if isinstance(error, openai.APIConnectionError):
        return True
    status = getattr(error, "status_code", None)
    return isinstance(status, int) and (status in (408, 409, 429) or status >= 500)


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
