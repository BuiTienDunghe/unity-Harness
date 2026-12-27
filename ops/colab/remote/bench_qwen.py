"""On the VM: which way of serving Qwen3.5-4B gives the most tokens per second for this work? usage: bench_qwen.py [test]
Ways: Ollama with 1 and 2 requests at once, llama-server with the draft model DFlash2 with 1 and 2. One question per lane: a long
prompt (about 14,000 or 40,000 tokens of C# text) and 400 tokens of answer, thinking on. Result lines go to /content/bench_qwen.jsonl."""
import json, subprocess, sys, threading, time, urllib.request

TEST = "test" in sys.argv
WAYS = [("ollama", 1), ("dflash", 1), ("dflash", 2), ("ollama", 2)] if not TEST else [("dflash", 1)]
SIZES, GEN = ((14000, 40000), 400) if not TEST else ((300,), 24)
CODE = "public void Move(float speed) { if (speed > %d) { velocity.x = speed * Time.deltaTime; } else { Stop(%d); } }\n"


def ask(lane, size, result):
    text = "".join(CODE % (i + lane * 7919, i * 3) for i in range(size // 40))
    body = {"model": "qwen3.5-4b-128k-fn", "stream": True, "stream_options": {"include_usage": True}, "max_tokens": GEN, "temperature": 0.6, "top_p": 0.95, "top_k": 20,
            "messages": [{"role": "user", "content": text + "\nFind the likely fault in this code, explain it and write a corrected version of the class."}]}
    request = urllib.request.Request("http://127.0.0.1:11434/v1/chat/completions", json.dumps(body).encode(), {"Content-Type": "application/json"})
    start, first, usage = time.time(), None, {}
    for line in urllib.request.urlopen(request, timeout=900):
        if line.startswith(b"data: {"):
            data = json.loads(line[6:]); usage = data.get("usage") or usage
            if first is None and data.get("choices"): first = time.time()
    end = time.time()
    result.append({"prompt": usage.get("prompt_tokens"), "out": usage.get("completion_tokens"), "wait": round(first - start, 2), "write": round(end - first, 2)})


out = open("/content/bench_qwen.jsonl", "w", buffering=1)
for way, lanes in WAYS:
    log = subprocess.run(["bash", "/content/serve_qwen.sh", way, str(lanes), *(["2048"] if TEST else [])], capture_output=True, text=True).stdout
    row = {"way": way, "lanes": lanes, "served": "SERVING" in log, "gpu": log.strip().splitlines()[-1] if log.strip() else "", "points": []}
    for size in SIZES if row["served"] else ():
        rows, start = [], time.time()
        threads = [threading.Thread(target=ask, args=(k, size, rows)) for k in range(lanes)]
        [t.start() for t in threads]; [t.join() for t in threads]
        writing = max((r["write"] for r in rows), default=0)
        row["points"].append({"size": size, "tokens_per_sec_all_lanes": round(sum(r["out"] or 0 for r in rows) / writing, 1) if writing else None, "sec": round(time.time() - start, 1), "lanes": rows})
    out.write(json.dumps(row) + "\n"); print(json.dumps(row), flush=True)
out.write('{"final": true}\n'); print("BENCH_DONE", flush=True)
