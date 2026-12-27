"""Check one endpoint: capabilities, a parsed tool call, thinking on/off, speed. usage: probe.py BASE [--long]"""
import json, sys, time, urllib.request
B, M = sys.argv[1], "nanbeige4.3-3b-q4-128k"
def post(path, body, t=900):
    r = urllib.request.Request(B + path, json.dumps(body).encode(), {"Content-Type": "application/json", "Authorization": "Bearer ollama"})
    return json.loads(urllib.request.urlopen(r, timeout=t).read())
s = post("/api/show", {"model": M}); print("capabilities", s.get("capabilities"), "|", " ".join(s.get("parameters", "").split()))
tools = [{"type": "function", "function": {"name": "Read", "description": "Read a file", "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}}}]
msgs = [{"role": "user", "content": "Use the Read tool to open Assets/Scripts/Player.cs. Call the tool now."}]
def ask(extra, m=msgs, n=600):
    t = time.time(); r = post("/v1/chat/completions", {"model": M, "messages": m, "tools": tools, "max_tokens": n, "temperature": 0.6, "seed": 42, **extra}); dt = time.time() - t
    c = r["choices"][0]; g = c["message"]; u = r["usage"]
    print(f"{extra} finish={c['finish_reason']} think_chars={len(g.get('reasoning') or '')} calls={g.get('tool_calls')} content={(g.get('content') or '')[:120]!r} prompt={u['prompt_tokens']} out={u['completion_tokens']} {dt:.1f}s"); return g
g = ask({"reasoning_effort": "none"}, n=200)
g = ask({})
if g.get("tool_calls"):
    c = g["tool_calls"][0]
    ask({}, msgs + [{"role": "assistant", "content": g.get("content") or "", "reasoning": g.get("reasoning"), "tool_calls": [c]}, {"role": "tool", "tool_call_id": c["id"], "content": "public class Player { public float speed = 0f; }"}, {"role": "user", "content": "What is the value of speed? One short sentence."}])
if "--long" in sys.argv:
    r = post("/api/generate", {"model": M, "prompt": "public float speed = 9f; // line\n" * 2500 + "\nWrite 300 words about this file.", "options": {"num_predict": 400}, "stream": False})
    print("LONG prompt", r["prompt_eval_count"], "tok", round(r["prompt_eval_count"] / (r["prompt_eval_duration"] / 1e9)), "tok/s | gen", r["eval_count"], "tok", round(r["eval_count"] / (r["eval_duration"] / 1e9), 1), "tok/s")
