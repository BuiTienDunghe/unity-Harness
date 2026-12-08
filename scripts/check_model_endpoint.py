"""Check that a remote Ollama endpoint serves the same model as the PC, before a run uses it.

    python scripts/check_model_endpoint.py --base-url https://<tunnel>/v1 --model spark-x2.6-4b-xht-q4-128k-fn

The token is read from OPENAI_API_KEY (the harness sends it the same way). Compares the tag's manifest
digest, its model blob and its settings with the PC's own Ollama (http://localhost:11434), then times one
short chat completion. Exit code 0 only if everything matches. Added 2026-12-07 with
scripts/colab/ollama_remote.ipynb.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.request

LOCAL = "http://localhost:11434"


def call(url: str, token: str | None, body: dict | None = None, timeout: float = 600) -> dict:
    headers = {"Content-Type": "application/json", "User-Agent": "frognano-check"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None if body is None else json.dumps(body).encode("utf-8")
    request = urllib.request.Request(url, data=data, headers=headers, method="POST" if data else "GET")
    with urllib.request.urlopen(request, timeout=timeout) as answer:
        return json.loads(answer.read().decode("utf-8"))


def describe(root: str, model: str, token: str | None) -> dict:
    tags = {m["name"]: m for m in call(f"{root}/api/tags", token)["models"]}
    entry = tags.get(model) or tags.get(f"{model}:latest")
    if entry is None:
        raise SystemExit(f"{root}: no model {model}; it has {sorted(tags)}")
    show = call(f"{root}/api/show", token, {"model": model})
    blobs = re.findall(r"sha256[-:]([0-9a-f]{64})", show.get("modelfile", ""))
    return {
        "digest": entry["digest"],
        "size": entry["size"],
        "blobs": blobs,
        "parameters": sorted(show.get("parameters", "").split("\n")),
        "template": show.get("template", ""),
        "details": {k: v for k, v in (show.get("details") or {}).items() if k != "parent_model"},
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", required=True, help="the remote OpenAI-compatible URL, ending in /v1")
    parser.add_argument("--model", required=True)
    args = parser.parse_args()
    token = os.environ.get("OPENAI_API_KEY")
    root = args.base_url.rstrip("/").removesuffix("/v1")
    remote = describe(root, args.model, token)
    local = describe(LOCAL, args.model, None)
    ok = True
    for key in ("blobs", "parameters", "template", "details"):
        same = remote[key] == local[key]
        ok &= same
        print(f"{key:10} {'same' if same else 'DIFFERENT'}" + ("" if same else f"\n  PC:     {local[key]}\n  remote: {remote[key]}"))
    print(f"{'digest':10} {'same' if remote['digest'] == local['digest'] else 'different (tag manifest; blobs above decide)'}")
    started = time.monotonic()
    answer = call(
        f"{root}/v1/chat/completions",
        token,
        {
            "model": args.model,
            "messages": [{"role": "user", "content": "Reply with the word OK."}],
            "max_tokens": 256,
            "temperature": 0.6,
        },
    )
    seconds = time.monotonic() - started
    usage = answer.get("usage") or {}
    tokens = usage.get("completion_tokens") or 0
    print(f"chat       {seconds:.1f} s, {tokens} tokens" + (f", {tokens / seconds:.1f} tok/s" if tokens and seconds else ""))
    print("OK" if ok else "MISMATCH: do not use this endpoint for the run")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
