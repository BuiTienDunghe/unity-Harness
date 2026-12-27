"""Token speed of Nanbeige at 3 chat lengths for several server settings. Runs on the VM. usage: bench.py [test]
Results: /content/bench.jsonl, one line per setting; the last line is {"final": true}."""
import glob, json, os, subprocess, sys, threading, time, urllib.request

TEST = "test" in sys.argv
OUT = "/content/bench_test.jsonl" if TEST else "/content/bench.jsonl"
BIN, PORT = "/usr/local/lib/ollama/llama-server", 18099
MODEL = max(glob.glob("/root/.ollama/models/blobs/sha256-*"), key=os.path.getsize)
Q8 = "-ctk q8_0 -ctv q8_0 -fa on"
BASE = f"-c 131072 -b 2048 -ub 2048 {Q8}"
DR = "-md /content/dflash2.gguf --spec-type draft-dflash2 --spec-draft-n-max 7"
SETS = [("as in the batch", BASE), ("draft model Dflash2", f"-c 45056 -b 2048 -ub 2048 {Q8} {DR} -ngld 99"), ("draft model Dflash2, KV f16", f"-c 45056 -b 2048 -ub 2048 -ctk f16 -ctv f16 -fa on {DR} -ngld 99"),
        ("n-gram guess", f"-c 45056 -b 2048 -ub 2048 {Q8} --spec-type ngram-mod"), ("KV f16", "-c 45056 -b 2048 -ub 2048 -ctk f16 -ctv f16 -fa on"), ("chat limit 45k", f"-c 45056 -b 2048 -ub 2048 {Q8}"),
        ("KV q4_0", "-c 45056 -b 2048 -ub 2048 -ctk q4_0 -ctv q4_0 -fa on"), ("KV f16, flash attention off", "-c 45056 -b 2048 -ub 2048 -ctk f16 -ctv f16 -fa off"),
        ("ubatch 512", f"-c 45056 -b 2048 -ub 512 {Q8}"), ("1 CPU thread", f"-c 45056 -b 2048 -ub 2048 {Q8} -t 1"), ("as in the batch, again", BASE)]
DEPTHS, GEN = (2000, 14000, 38000), 200
if TEST:
    SETS, DEPTHS, GEN = [("cpu test", "-c 1024 -t 4 -ctk q8_0 -ctv q8_0 -fa on"), ("cpu test, draft", f"-c 1024 -t 4 {Q8} {DR} -ngld 0")], (200,), 16


def post(path, body, t=600):
    r = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", json.dumps(body).encode(), {"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(r, timeout=t))


def smi():
    s = subprocess.run("nvidia-smi --query-gpu=clocks.sm,utilization.memory,power.draw,memory.used --format=csv,noheader,nounits", shell=True, capture_output=True, text=True).stdout
    return [float(x) for x in s.split(",")]


out = open(OUT, "w", buffering=1)
text = open("/content/bench_prompt.txt", encoding="utf-8").read()
if not TEST:  # free the memory of the batch's model; ollama itself stays up
    urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:11434/api/generate", json.dumps({"model": "nanbeige4.3-3b-q4-128k", "keep_alive": 0}).encode()), timeout=60).read()
    for _ in range(40):  # until the memory of the GPU is free
        if smi()[3] < 600: break
        time.sleep(0.5)
for name, opts in SETS:
    env = dict(os.environ, LD_LIBRARY_PATH="/usr/local/lib/ollama:/usr/local/lib/ollama/cuda_v13:/usr/lib64-nvidia", GGML_BACKEND_PATH="/usr/local/lib/ollama/cuda_v13/libggml-cuda.so")
    if TEST:
        env.update(CUDA_VISIBLE_DEVICES=""); env.pop("GGML_BACKEND_PATH")
    p = subprocess.Popen([BIN, "--model", MODEL, "--port", str(PORT), "--host", "127.0.0.1", "--offline", "-np", "1", "-ngl", "0" if TEST else "99", *opts.split()],
                         env=env, stdout=open("/content/bench_server.log", "w"), stderr=subprocess.STDOUT)
    row = {"name": name, "opts": opts, "points": []}
    try:
        for _ in range(180):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health", timeout=2); break
            except Exception:
                if p.poll() is not None: raise RuntimeError("server ended")
                time.sleep(1)
        if not TEST and "no usable GPU" in open("/content/bench_server.log", errors="replace").read(): raise RuntimeError("server runs on the CPU")
        ids = post("/tokenize", {"content": text})["tokens"]
        for d in DEPTHS:
            seen, stop = [], threading.Event()
            def watch():
                while not stop.wait(0.7): seen.append(smi())
            post("/completion", {"prompt": ids[:d], "n_predict": 1, "cache_prompt": True, "temperature": 0})  # read the chat first
            if not TEST: threading.Thread(target=watch, daemon=True).start()
            t = post("/completion", {"prompt": ids[:d], "n_predict": GEN, "cache_prompt": True, "temperature": 0, "ignore_eos": True})["timings"]; stop.set()
            mid = seen[len(seen) // 2] if seen else None
            row["points"].append({"chat": d, "ms_per_token": round(t["predicted_per_token_ms"], 2), "n": t["predicted_n"], "drafted": t.get("draft_n"), "accepted": t.get("draft_n_accepted"), "sm_mhz_memutil_w_mib": mid})
    except Exception as e:
        row["error"] = repr(e)[:200]; row["log"] = open("/content/bench_server.log", errors="replace").read()[-600:]
    p.kill(); p.wait(); out.write(json.dumps(row) + "\n"); time.sleep(3)
out.write(json.dumps({"final": True}) + "\n")
