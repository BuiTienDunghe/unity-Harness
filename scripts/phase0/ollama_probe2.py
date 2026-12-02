"""Phase 0 probe 2: per-turn token cap, sampling params, Spark thinking levels on Ollama /v1.

Stdlib only. Usage: python ollama_probe2.py --model qwen3.5-4b-32k
Writes ollama_probe2_<model>.json next to this file.
"""

import argparse
import json
import time
import urllib.request
from pathlib import Path


def post(base_url, payload, timeout=300):
    req = urllib.request.Request(base_url.rstrip("/") + "/chat/completions",
                                 data=json.dumps(payload).encode(), method="POST",
                                 headers={"Content-Type": "application/json",
                                          "Authorization": "Bearer ollama"})
    t = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            j = json.loads(r.read())
        ch = j["choices"][0]
        m = ch["message"]
        return {"ok": True, "sec": round(time.time() - t, 1),
                "finish_reason": ch.get("finish_reason"),
                "completion_tokens": (j.get("usage") or {}).get("completion_tokens"),
                "reasoning_len": len(m.get("reasoning") or m.get("reasoning_content") or ""),
                "content": (m.get("content") or "")[:400]}
    except Exception as e:  # noqa: BLE001
        body = ""
        if hasattr(e, "read"):
            try:
                body = e.read().decode(errors="replace")[:1000]
            except Exception:  # noqa: BLE001
                pass
        return {"ok": False, "sec": round(time.time() - t, 1),
                "error": f"{type(e).__name__}: {e} {body}"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default="http://localhost:11434/v1")
    ap.add_argument("--model", required=True)
    a = ap.parse_args()
    M = a.model
    essay = [{"role": "user", "content": "Write a 500-word essay about frogs."}]
    animals = [{"role": "user", "content": "Name 8 random animals, comma separated, nothing else."}]
    out = {"model": M, "cases": {}}
    c = out["cases"]

    # A. per-turn cap
    c["A1_max_tokens_32_think_off"] = post(a.base_url, {"model": M, "messages": essay, "max_tokens": 32,
                                                         "reasoning_effort": "none"})
    c["A2_max_tokens_200_think_on"] = post(a.base_url, {"model": M, "messages": essay, "max_tokens": 200})
    c["A3_both_fields_32_think_off"] = post(a.base_url, {"model": M, "messages": essay, "max_tokens": 32,
                                                          "max_completion_tokens": 32,
                                                          "reasoning_effort": "none"})

    # B. is request top_k honoured? top_k=1 makes sampling greedy even at high temperature.
    for label, extra in (("B1_top_k_1_temp_1.5", {"top_k": 1}), ("B2_no_top_k_temp_1.5", {})):
        runs = [post(a.base_url, {"model": M, "messages": animals, "temperature": 1.5, "max_tokens": 60,
                                  "reasoning_effort": "none", **extra}) for _ in range(3)]
        c[label] = {"runs": runs,
                    "all_identical": len({r.get("content") for r in runs}) == 1}

    # C. thinking levels (Spark template supports high/low)
    q = [{"role": "user", "content": "Is 391 a prime number? Answer yes or no."}]
    for eff in ("high", "low", "medium"):
        c[f"C_reasoning_effort_{eff}"] = post(a.base_url, {"model": M, "messages": q, "reasoning_effort": eff,
                                                           "max_tokens": 4096})

    path = Path(__file__).with_name(f"ollama_probe2_{M.replace(':', '_').replace('/', '_')}.json")
    path.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(out, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
