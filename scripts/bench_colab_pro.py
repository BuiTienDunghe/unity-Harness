"""Quick PC -> Colab Pro endpoint benchmark (tool-calling, prefix caching & 2-worker concurrency).

Run on PC after starting scripts/colab/vllm_pro_remote.ipynb:
    python scripts/bench_colab_pro.py
"""

from __future__ import annotations

import concurrent.futures
import json
import os
import sys
import time
import urllib.request


SAMPLE_TOOL = [
    {
        "type": "function",
        "function": {
            "name": "run_tests",
            "description": "Run Unity EditMode or PlayMode tests.",
            "parameters": {
                "type": "object",
                "properties": {
                    "mode": {"type": "string", "enum": ["EditMode", "PlayMode"]},
                    "test_names": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["mode"],
            },
        },
    }
]


def post_chat(base_url: str, api_key: str, model: str, messages: list[dict], max_tokens: int = 512) -> dict:
    payload = json.dumps(
        {
            "model": model,
            "messages": messages,
            "tools": SAMPLE_TOOL,
            "tool_choice": "auto",
            "temperature": 0.6,
            "max_completion_tokens": max_tokens,
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}/chat/completions",
        data=payload,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
    )
    t0 = time.perf_counter()
    with urllib.request.urlopen(req, timeout=300) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    elapsed = time.perf_counter() - t0
    usage = data.get("usage") or {}
    msg = (data.get("choices") or [{}])[0].get("message") or {}
    return {
        "elapsed_sec": elapsed,
        "prompt_tokens": usage.get("prompt_tokens", 0),
        "completion_tokens": usage.get("completion_tokens", 0),
        "tok_per_sec": (usage.get("completion_tokens", 0) / elapsed) if elapsed > 0 else 0.0,
        "tool_calls": len(msg.get("tool_calls") or []),
        "has_reasoning": bool(msg.get("reasoning_content") or msg.get("reasoning")),
    }


def main() -> int:
    base_url = os.environ.get("FROGNANO_MODEL_BASE_URL", "").strip()
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    model = os.environ.get("FROGNANO_MODEL_NAME", "Qwen/Qwen3.5-4B").strip()
    if not base_url or not api_key:
        print("Missing FROGNANO_MODEL_BASE_URL or OPENAI_API_KEY.", file=sys.stderr)
        return 1

    print(f"Benchmarking {model} @ {base_url}\n")

    # 1. Warmup + tool-call & reasoning check
    r0 = post_chat(
        base_url,
        api_key,
        model,
        [
            {"role": "system", "content": "You are a Unity C# debugging agent. Use run_tests first."},
            {"role": "user", "content": "Run PlayMode tests to reproduce the jump bug."},
        ],
    )
    print(
        f"[1] Tool-call check : {r0['elapsed_sec']:.2f}s | "
        f"comp={r0['completion_tokens']} tok ({r0['tok_per_sec']:.1f} tok/s) | "
        f"tool_calls={r0['tool_calls']} | reasoning={r0['has_reasoning']}"
    )

    # 2. Prefix-cache test (~6k-token shared Unity C# context across 2 consecutive turns)
    big_prefix = "// Unity C# context block\n" + ("public void Update() { /* physics tick */ }\n" * 500)
    turn1 = [
        {"role": "system", "content": "You are a Unity debugging agent.\n" + big_prefix},
        {"role": "user", "content": "Call run_tests in PlayMode to inspect the failure."},
    ]
    r1 = post_chat(base_url, api_key, model, turn1, max_tokens=256)
    turn2 = turn1 + [
        {"role": "assistant", "content": "Checking test output."},
        {"role": "user", "content": "Now call run_tests in EditMode as well."},
    ]
    r2 = post_chat(base_url, api_key, model, turn2, max_tokens=256)
    print(
        f"[2] Prefix cache T1 : {r1['elapsed_sec']:.2f}s | prompt={r1['prompt_tokens']} tok | "
        f"comp={r1['completion_tokens']} tok ({r1['tok_per_sec']:.1f} tok/s)"
    )
    print(
        f"[2] Prefix cache T2 : {r2['elapsed_sec']:.2f}s | prompt={r2['prompt_tokens']} tok | "
        f"comp={r2['completion_tokens']} tok ({r2['tok_per_sec']:.1f} tok/s)"
    )

    # 3. 2-worker concurrent batching test (mirrors max_workers: 2)
    t_par = time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(post_chat, base_url, api_key, model, turn2, 256)
        f2 = pool.submit(post_chat, base_url, api_key, model, turn2, 256)
        p1, p2 = f1.result(), f2.result()
    wall_par = time.perf_counter() - t_par
    total_tok = p1["completion_tokens"] + p2["completion_tokens"]
    print(
        f"[3] 2x Concurrent   : wall={wall_par:.2f}s | "
        f"total_comp={total_tok} tok | agg_speed={total_tok / wall_par:.1f} tok/s"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
