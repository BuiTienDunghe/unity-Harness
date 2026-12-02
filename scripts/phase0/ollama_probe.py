"""Phase 0 probe: does Ollama accept FrogNano's exact chat request?

Stdlib only. Mirrors frognano/harness/leaf/agent.py OpenAIChatClient.complete()
(upstream commit 880dc674c075d7425908757b334eaca7c9e3185f): the OpenAI SDK merges
`extra_body` into the top-level JSON body, so we send that body directly.
Tool schemas and system prompt are copied verbatim from frognano/harness/leaf/tools.py.

Usage: python ollama_probe.py [--base-url http://localhost:11434/v1] [--model qwen3.5-4b-32k]
Writes ollama_probe_results.json next to this file.
"""

import argparse
import json
import time
import urllib.error
import urllib.request
from pathlib import Path

SYSTEM_PROMPT = (
    "You are a software-engineering agent working in a checked-out repository.\n"
    "Use the available tools to inspect files, make focused edits, and run commands.\n"
    "Solve the task, validate when practical, then give a brief final answer."
)


def _fn(name, desc, props, required):
    return {"type": "function", "function": {"name": name, "description": desc,
            "parameters": {"type": "object", "properties": props, "required": required}}}


S = {"type": "string"}
OPENAI_TOOLS = [
    _fn("Read", "Read a text file. Returns numbered lines.",
        {"file_path": {**S, "description": "Path to the file to read."},
         "offset": {"type": "integer", "description": "Optional 1-based starting line."},
         "limit": {"type": "integer", "description": "Optional maximum number of lines."}},
        ["file_path"]),
    _fn("Write", "Write a complete file, creating parent directories when needed.",
        {"file_path": {**S, "description": "Path to write."},
         "content": {**S, "description": "Full file contents."}},
        ["file_path", "content"]),
    _fn("Edit", "Replace an exact string in a text file.",
        {"file_path": {**S, "description": "Path to edit."},
         "old_string": {**S, "description": "Exact text to replace."},
         "new_string": {**S, "description": "Replacement text."},
         "replace_all": {"type": "boolean",
                         "description": "Replace every occurrence instead of requiring one match."}},
        ["file_path", "old_string", "new_string"]),
    _fn("Glob", "Find files by glob pattern.",
        {"pattern": {**S, "description": "Glob pattern, e.g. **/*.py."},
         "path": {**S, "description": "Optional directory to search from."}},
        ["pattern"]),
    _fn("Bash", "Run a shell command in the repository workdir.",
        {"command": {**S, "description": "Command to run."},
         "description": {**S, "description": "Short description of the command."},
         "timeout": {"type": "number", "description": "Optional timeout in seconds."}},
        ["command"]),
]

# swebench-verified.yaml model block
FROGNANO_EXTRA = {
    "chat_template_kwargs": {"enable_thinking": True},
    "top_p": 0.95, "top_k": 20, "min_p": 0.0,
    "presence_penalty": 0.0, "repetition_penalty": 1.0,
}

TASK = ("The test tests/test_math.py::test_add fails. Find the bug in src/calc.py and fix it. "
        "Start by looking at the files.")


def body(model, messages, max_completion_tokens=8192, extra=FROGNANO_EXTRA, tools=True):
    b = {"model": model, "messages": messages, "temperature": 0.6,
         "parallel_tool_calls": True, "max_completion_tokens": max_completion_tokens}
    if tools:
        b["tools"] = OPENAI_TOOLS
        b["tool_choice"] = "auto"
    b.update(extra or {})
    return b


def post(base_url, payload, timeout=600):
    req = urllib.request.Request(base_url.rstrip("/") + "/chat/completions",
                                 data=json.dumps(payload).encode(), method="POST",
                                 headers={"Content-Type": "application/json",
                                          "Authorization": "Bearer ollama"})
    t = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return {"ok": True, "status": r.status, "sec": round(time.time() - t, 1),
                    "json": json.loads(r.read())}
    except urllib.error.HTTPError as e:
        return {"ok": False, "status": e.code, "sec": round(time.time() - t, 1),
                "error": e.read().decode(errors="replace")[:2000]}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "status": None, "sec": round(time.time() - t, 1),
                "error": f"{type(e).__name__}: {e}"}


def summarize(res):
    if not res["ok"]:
        return {k: res[k] for k in ("ok", "status", "sec", "error")}
    j = res["json"]
    ch = j["choices"][0]
    msg = ch["message"]
    calls = msg.get("tool_calls") or []
    parsed = []
    for c in calls:
        args = c.get("function", {}).get("arguments")
        try:
            ok = isinstance(json.loads(args), dict) if isinstance(args, str) else False
        except Exception:  # noqa: BLE001
            ok = False
        parsed.append({"id": c.get("id"), "name": c.get("function", {}).get("name"),
                       "arguments_type": type(args).__name__, "arguments_json_object": ok,
                       "arguments": args if isinstance(args, str) else repr(args)[:300]})
    content = msg.get("content") or ""
    return {
        "ok": True, "sec": res["sec"], "finish_reason": ch.get("finish_reason"),
        "message_keys": sorted(msg.keys()),
        "has_reasoning_content": bool(msg.get("reasoning_content")),
        "has_reasoning": bool(msg.get("reasoning")),
        "reasoning_len": len(msg.get("reasoning_content") or msg.get("reasoning") or ""),
        "content_has_think_tag": "<think>" in content or "</think>" in content,
        "content_has_tool_call_tag": "<tool_call>" in content or "<function=" in content,
        "content_head": content[:300],
        "tool_calls": parsed, "usage": j.get("usage"),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default="http://localhost:11434/v1")
    ap.add_argument("--model", default="qwen3.5-4b-32k")
    a = ap.parse_args()
    out = {"base_url": a.base_url, "model": a.model, "cases": {}}
    msgs = [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": TASK}]

    # 1. Exact FrogNano request
    r1 = post(a.base_url, body(a.model, msgs))
    out["cases"]["1_frognano_exact"] = summarize(r1)

    # 2. Second turn: echo assistant exactly as agent._message_dict does, add tool results
    if r1["ok"] and (r1["json"]["choices"][0]["message"].get("tool_calls")):
        m = r1["json"]["choices"][0]["message"]
        asst = {"role": "assistant", "content": m.get("content"),
                "tool_calls": [{"id": c["id"], "type": "function",
                                "function": {"name": c["function"]["name"],
                                             "arguments": c["function"]["arguments"]}}
                               for c in m["tool_calls"]]}
        if m.get("reasoning_content"):
            asst["reasoning_content"] = m["reasoning_content"]
        fake = {"Glob": "src/calc.py\ntests/test_math.py",
                "Read": "src/calc.py\n1. def add(a, b):\n2.     return a - b",
                "Bash": "Exit code: 1\nSTDOUT:\nFAILED tests/test_math.py::test_add - assert -1 == 3\nSTDERR:\n"}
        tools_msgs = [{"role": "tool", "tool_call_id": c["id"],
                       "content": fake.get(c["function"]["name"], "src/calc.py\n1. def add(a, b):\n2.     return a - b")}
                      for c in m["tool_calls"]]
        r2 = post(a.base_url, body(a.model, msgs + [asst] + tools_msgs))
        out["cases"]["2_second_turn"] = summarize(r2)
    else:
        out["cases"]["2_second_turn"] = "skipped: case 1 had no tool_calls"

    # 3. Is max_completion_tokens honoured?
    r3 = post(a.base_url, body(a.model, [{"role": "user", "content": "Write a 500-word essay about frogs."}],
                               max_completion_tokens=32, tools=False))
    out["cases"]["3_max_completion_tokens_32"] = summarize(r3)

    # 4. Thinking off variants (to compare field names / behaviour)
    r4 = post(a.base_url, body(a.model, msgs, extra={**FROGNANO_EXTRA,
                                                     "chat_template_kwargs": {"enable_thinking": False}}))
    out["cases"]["4_enable_thinking_false"] = summarize(r4)
    r5 = post(a.base_url, body(a.model, msgs, extra={**FROGNANO_EXTRA, "reasoning_effort": "none"}))
    out["cases"]["5_reasoning_effort_none"] = summarize(r5)

    # 6. Prompt longer than num_ctx: error or silent truncation?
    filler = "def f{0}(x):\n    return x + {0}\n".format
    big = "".join(filler(i) for i in range(6000))  # roughly 60-80k tokens
    r6 = post(a.base_url, body(a.model, [{"role": "system", "content": SYSTEM_PROMPT},
                                         {"role": "user", "content": "Here is a file:\n" + big +
                                          "\nHow many functions are there? Answer briefly."}],
                               max_completion_tokens=64, tools=False), timeout=900)
    out["cases"]["6_over_context"] = summarize(r6)
    out["cases"]["6_over_context"]["approx_prompt_chars"] = len(big)

    path = Path(__file__).with_name("ollama_probe_results.json")
    path.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(out, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
