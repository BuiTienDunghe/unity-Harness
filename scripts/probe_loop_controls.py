"""G4 probe: which loop-control levers a served model really honours.

usage:
  python scripts/probe_loop_controls.py --model TAG [--base-url URL]
         [--checks presence_penalty,reasoning_effort,past_reasoning,tool_choice,speed]
         [--contexts 1000,13000,54000,100000] [--gpu-pause-c 72] [--gpu-resume-c 62]
         [--out FILE]

Runs short requests against one Ollama model (run it once per model) and
reports, with a verdict for each:

presence_penalty   The harness sends `presence_penalty` in extra_body, and an
                   Ollama issue (#14493) reported it silently dropped. Same seed,
                   thinking off, a prompt that invites repetition: penalty 0
                   twice (is the server deterministic?) and penalty 1.5 once.
reasoning_effort   Spark's template has `thinking_effort` low/high, set from
                   `reasoning_effort`. If Ollama passes it on, the system prompt
                   changes, so the prompt token count differs between the two.
past_reasoning     Whether the template shows earlier reasoning, sent as the
                   harness sends it (`reasoning`), as `reasoning_content`, or
                   both: the prompt token count with a long earlier thought,
                   against none (the `native` arm of loop control needs this).
tool_choice        Whether `tool_choice: "required"` makes a model call a tool
                   it would otherwise answer without (a commit that answers in
                   text ends the episode).
speed              Decode and prompt speed at given context sizes, from the
                   native API's eval counts and durations (G2's decode gain);
                   through the Colab proxy, which passes only /v1, from
                   streamed /v1 timings instead.

Every request asks with thinking off except where thinking is the point, and
waits while the GPU is at or above --gpu-pause-c until it is down to
--gpu-resume-c (empty --gpu-pause-c: no hold, for a model served elsewhere).
Runs only on the project owner's word: it loads the model on the GPU.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from frognano.harness.leaf.ollama_client import gpu_temperature  # noqa: E402

Post = Callable[[str, dict[str, Any]], dict[str, Any]]
# A streamed request: (seconds since it was sent, one parsed event) per event.
Stream = Callable[[str, dict[str, Any]], Iterator[tuple[float, dict[str, Any]]]]
CHECKS = (
    "presence_penalty",
    "reasoning_effort",
    "past_reasoning",
    "tool_choice",
    "speed",
)
FILLER = (
    "The runner jumps over a gap, lands on a block, collects a coin and keeps "
    "running while the camera follows it to the right. "
)
TOOL = {
    "type": "function",
    "function": {
        "name": "lookup",
        "description": "Look a word up in the project's glossary.",
        "parameters": {
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
        },
    },
}


def http_post(base_url: str, token: str | None) -> Post:
    root = base_url.rstrip("/").removesuffix("/v1")

    def post(path: str, body: dict[str, Any]) -> dict[str, Any]:
        headers = {"Content-Type": "application/json", "User-Agent": "frognano-probe"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        data = json.dumps(body).encode("utf-8")
        for attempt in range(3):
            request = urllib.request.Request(
                f"{root}{path}", data=data, headers=headers
            )
            try:
                with urllib.request.urlopen(request, timeout=1800) as answer:
                    return json.loads(answer.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", "replace")[:300]
                # A 5xx while the model loads is retried; a refusal (4xx) is
                # an answer and goes back to the check.
                if exc.code < 500 or attempt == 2:
                    raise RuntimeError(f"HTTP {exc.code}: {detail}") from exc
                time.sleep(10)
        raise AssertionError("unreachable")

    return post


def http_stream(base_url: str, token: str | None) -> Stream:
    root = base_url.rstrip("/").removesuffix("/v1")

    def stream(
        path: str, body: dict[str, Any]
    ) -> Iterator[tuple[float, dict[str, Any]]]:
        headers = {"Content-Type": "application/json", "User-Agent": "frognano-probe"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        request = urllib.request.Request(
            f"{root}{path}", data=json.dumps(body).encode("utf-8"), headers=headers
        )
        started = time.monotonic()
        with urllib.request.urlopen(request, timeout=1800) as answer:
            for raw in answer:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                data = line[len("data:") :].strip()
                if data == "[DONE]":
                    break
                yield time.monotonic() - started, json.loads(data)

    return stream


def gpu_hold(pause_c: int | None, resume_c: int | None) -> Callable[[], float]:
    def wait() -> float:
        if pause_c is None:
            return 0.0
        temperature = gpu_temperature()
        if temperature is None or temperature < pause_c:
            return 0.0
        started = time.monotonic()
        while temperature is not None and temperature > (resume_c or pause_c - 10):
            time.sleep(10)
            temperature = gpu_temperature()
        return time.monotonic() - started

    return wait


class Probe:
    def __init__(
        self,
        post: Post,
        model: str,
        wait: Callable[[], float],
        stream: Stream | None = None,
    ) -> None:
        self.post = post
        self.model = model
        self.wait = wait
        self.stream = stream
        self.held_sec = 0.0

    def chat(self, messages: list[dict[str, Any]], **options: Any) -> dict[str, Any]:
        self.held_sec += self.wait()
        body = {"model": self.model, "messages": messages, "stream": False}
        body.update(options)
        return self.post("/v1/chat/completions", body)

    def native(self, body: dict[str, Any]) -> dict[str, Any]:
        self.held_sec += self.wait()
        return self.post("/api/chat", {"model": self.model, "stream": False, **body})

    def timed_stream(
        self, messages: list[dict[str, Any]], **options: Any
    ) -> dict[str, Any]:
        """A streamed /v1 request: time to the first piece, total time, usage."""
        if self.stream is None:
            raise RuntimeError("no streaming transport")
        self.held_sec += self.wait()
        body = {
            "model": self.model,
            "messages": messages,
            "stream": True,
            "stream_options": {"include_usage": True},
            **options,
        }
        first = last = None
        usage: dict[str, Any] = {}
        for elapsed, event in self.stream("/v1/chat/completions", body):
            last = elapsed
            if event.get("usage"):
                usage = event["usage"]
            delta = ((event.get("choices") or [{}])[0]).get("delta") or {}
            if first is None and (
                delta.get("content")
                or delta.get("reasoning")
                or delta.get("tool_calls")
            ):
                first = elapsed
        return {"first_sec": first, "total_sec": last, "usage": usage}


def _message(answer: dict[str, Any]) -> dict[str, Any]:
    return ((answer.get("choices") or [{}])[0]).get("message") or {}


def _prompt_tokens(answer: dict[str, Any]) -> int | None:
    value = (answer.get("usage") or {}).get("prompt_tokens")
    return value if isinstance(value, int) else None


def check_presence_penalty(probe: Probe) -> dict[str, Any]:
    # Not a run of one word: Ollama 0.40.19 aborts a reply that repeats one
    # token too often ("token repeat limit reached", HTTP 500).
    prompt = [
        {
            "role": "user",
            "content": "Write about 80 words describing apples: their colours, "
            "taste and uses.",
        }
    ]

    def ask(penalty: float) -> str:
        answer = probe.chat(
            prompt,
            temperature=0.6,
            max_tokens=160,
            seed=7,
            reasoning_effort="none",
            presence_penalty=penalty,
        )
        return str(_message(answer).get("content") or "")

    first, second, penalised = ask(0.0), ask(0.0), ask(1.5)

    def distinct(text: str) -> float:
        words = text.split()
        return round(len(set(words)) / len(words), 3) if words else 0.0

    if first != second:
        verdict = "inconclusive: the same seed gave different answers"
    elif penalised == first:
        verdict = "ignored"
    else:
        verdict = "honoured"
    return {
        "verdict": verdict,
        "same_seed_identical": first == second,
        "distinct_word_ratio": {
            "penalty_0": distinct(first),
            "penalty_1.5": distinct(penalised),
        },
    }


def check_reasoning_effort(probe: Probe) -> dict[str, Any]:
    prompt = [{"role": "user", "content": "What is 17 times 23? Give the number."}]
    rows = {}
    for effort in ("high", "low"):
        answer = probe.chat(
            prompt, temperature=0.6, max_tokens=1024, seed=7, reasoning_effort=effort
        )
        message = _message(answer)
        rows[effort] = {
            "prompt_tokens": _prompt_tokens(answer),
            "reasoning_chars": len(
                str(message.get("reasoning") or message.get("reasoning_content") or "")
            ),
        }
    high, low = rows["high"]["prompt_tokens"], rows["low"]["prompt_tokens"]
    if high is None or low is None:
        verdict = "inconclusive: no prompt token counts"
    elif high != low:
        verdict = "passed to the template"
    else:
        verdict = "not visible in the prompt"
    return {"verdict": verdict, **rows}


def check_past_reasoning(probe: Probe) -> dict[str, Any]:
    thought = " ".join(f"Step {i}: the coin lies past block {i}." for i in range(120))
    base = [
        {"role": "system", "content": "You are a careful assistant."},
        {"role": "user", "content": "Look up 'coin' with the tool, then reply OK."},
    ]
    call = {
        "id": "call_1",
        "type": "function",
        "function": {"name": "lookup", "arguments": json.dumps({"query": "coin"})},
    }
    # With thinking on and off: a renderer may show earlier reasoning only to
    # a turn that thinks, and P5's turns all thought.
    rows: dict[str, dict[str, int | None]] = {"thinking_on": {}, "thinking_off": {}}
    for mode, effort in (
        ("thinking_on", {}),
        ("thinking_off", {"reasoning_effort": "none"}),
    ):
        for variant, fields in (
            ("none", {}),
            ("reasoning", {"reasoning": thought}),
            ("reasoning_content", {"reasoning_content": thought}),
            ("both", {"reasoning": thought, "reasoning_content": thought}),
        ):
            messages = [
                *base,
                {"role": "assistant", "content": "", "tool_calls": [call], **fields},
                {"role": "tool", "tool_call_id": "call_1", "content": "coin: a token"},
            ]
            answer = probe.chat(
                messages,
                tools=[TOOL],
                temperature=0.6,
                max_tokens=8,
                seed=7,
                **effort,
            )
            rows[mode][variant] = _prompt_tokens(answer)
    shown = {
        mode: {
            variant: (
                tokens is not None
                and counts["none"] is not None
                and tokens - counts["none"] > 200
            )
            for variant, tokens in counts.items()
            if variant != "none"
        }
        for mode, counts in rows.items()
    }
    return {"prompt_tokens": rows, "shown": shown}


def check_tool_choice(probe: Probe) -> dict[str, Any]:
    prompt = [{"role": "user", "content": "Say hello to me in one short sentence."}]
    rows = {}
    for choice in ("auto", "required"):
        try:
            answer = probe.chat(
                prompt,
                tools=[TOOL],
                tool_choice=choice,
                temperature=0.6,
                max_tokens=64,
                seed=7,
                reasoning_effort="none",
            )
            rows[choice] = {"tool_calls": len(_message(answer).get("tool_calls") or [])}
        except Exception as exc:  # noqa: BLE001 - a refusal is the answer
            rows[choice] = {"error": f"{type(exc).__name__}: {exc}"[:200]}
    required = rows.get("required", {})
    if "error" in required:
        verdict = "refused"
    elif required.get("tool_calls"):
        verdict = "honoured" if not rows["auto"].get("tool_calls") else "inconclusive"
    else:
        verdict = "ignored"
    return {"verdict": verdict, **rows}


def _speed_prompt(target: int) -> list[dict[str, Any]]:
    nonce = f"Run {random.randint(0, 10**9)}. "  # no prompt cache across sizes
    filler = (FILLER * (target * 4 // len(FILLER) + 1))[: target * 4]
    return [
        {
            "role": "user",
            "content": f"{nonce}{filler}\n\nCount from 1 to 200, separated by commas.",
        }
    ]


def check_speed(probe: Probe, contexts: list[int]) -> dict[str, Any]:
    """Speeds from the native API's counters; through a proxy that passes only
    /v1 (scripts/colab/ollama_remote.ipynb), from streamed /v1 timings: prompt
    speed is then prompt tokens over the time to the first piece, which also
    holds the tunnel's latency, and decode speed is the output tokens after
    the first over the time after it."""
    rows = []
    api = "native"
    for target in contexts:
        if api == "native":
            try:
                answer = probe.native(
                    {
                        "messages": _speed_prompt(target),
                        "think": False,
                        "options": {"num_predict": 200, "temperature": 0, "seed": 7},
                    }
                )
            except RuntimeError as exc:
                if "HTTP 4" not in str(exc) or probe.stream is None:
                    raise
                api = "v1_stream"
            else:
                prompt_n = answer.get("prompt_eval_count")
                prompt_ns = answer.get("prompt_eval_duration")
                eval_n = answer.get("eval_count")
                eval_ns = answer.get("eval_duration")
                rows.append(
                    {
                        "target_tokens": target,
                        "prompt_tokens": prompt_n,
                        "prompt_tok_per_s": (
                            round(prompt_n / (prompt_ns / 1e9), 1)
                            if prompt_n and prompt_ns
                            else None
                        ),
                        "decode_tokens": eval_n,
                        "decode_tok_per_s": (
                            round(eval_n / (eval_ns / 1e9), 1)
                            if eval_n and eval_ns
                            else None
                        ),
                    }
                )
                continue
        timing = probe.timed_stream(
            _speed_prompt(target),
            max_tokens=200,
            temperature=0,
            seed=7,
            reasoning_effort="none",
        )
        prompt_n = timing["usage"].get("prompt_tokens")
        out_n = timing["usage"].get("completion_tokens")
        first, total = timing["first_sec"], timing["total_sec"]
        rows.append(
            {
                "target_tokens": target,
                "prompt_tokens": prompt_n,
                "prompt_tok_per_s": (
                    round(prompt_n / first, 1) if prompt_n and first else None
                ),
                "decode_tokens": out_n,
                "decode_tok_per_s": (
                    round((out_n - 1) / (total - first), 1)
                    if out_n and first is not None and total and total > first
                    else None
                ),
            }
        )
    return {"api": api, "rows": rows}


def run(probe: Probe, checks: list[str], contexts: list[int]) -> dict[str, Any]:
    report: dict[str, Any] = {"model": probe.model}
    for name in checks:
        started = time.monotonic()
        try:
            if name == "speed":
                result = check_speed(probe, contexts)
            else:
                result = globals()[f"check_{name}"](probe)
        except Exception as exc:  # noqa: BLE001 - one failed check, not the probe
            result = {"verdict": "error", "error": f"{type(exc).__name__}: {exc}"[:300]}
        result["sec"] = round(time.monotonic() - started, 1)
        report[name] = result
    report["gpu_hold_sec"] = round(probe.held_sec, 1)
    return report


def main(
    argv: list[str] | None = None,
    post: Post | None = None,
    stream: Stream | None = None,
) -> dict[str, Any]:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", required=True)
    parser.add_argument("--base-url", default="http://localhost:11434")
    parser.add_argument("--checks", default=",".join(CHECKS))
    parser.add_argument("--contexts", default="1000,13000,54000,100000")
    parser.add_argument("--gpu-pause-c", default="72")
    parser.add_argument("--gpu-resume-c", default="62")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)
    checks = [item.strip() for item in args.checks.split(",") if item.strip()]
    unknown = sorted(set(checks) - set(CHECKS))
    if unknown:
        raise SystemExit(f"unknown checks {unknown}; known: {list(CHECKS)}")
    pause = int(args.gpu_pause_c) if str(args.gpu_pause_c).strip() else None
    resume = int(args.gpu_resume_c) if str(args.gpu_resume_c).strip() else None
    token = os.environ.get("OPENAI_API_KEY")
    probe = Probe(
        post or http_post(args.base_url, token),
        args.model,
        gpu_hold(pause, resume),
        stream=stream or (None if post else http_stream(args.base_url, token)),
    )
    contexts = [int(item) for item in args.contexts.split(",") if item.strip()]
    report = run(probe, checks, contexts)
    text = json.dumps(report, indent=1, ensure_ascii=False)
    if args.out:
        args.out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return report


if __name__ == "__main__":
    main()
