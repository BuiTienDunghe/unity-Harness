"""Agent-like test: the chat grows turn by turn, 300 tokens are written each turn; wall time of every turn. usage: turns.py NAME OPTIONS... ; adds a line to /content/turns.jsonl"""
import glob, json, os, subprocess, sys, time, urllib.request
name, opts = sys.argv[1], sys.argv[2:]; PORT = 18097
MODEL = max(glob.glob("/root/.ollama/models/blobs/sha256-*"), key=os.path.getsize); L = "/usr/local/lib/ollama"
env = dict(os.environ, LD_LIBRARY_PATH=f"{L}:{L}/cuda_v13:/usr/lib64-nvidia", GGML_BACKEND_PATH=f"{L}/cuda_v13/libggml-cuda.so")
log = f"/content/turns_{name}.log"
p = subprocess.Popen([L + "/llama-server", "--model", MODEL, "--port", str(PORT), "--host", "127.0.0.1", "--offline", "-np", "1", "-ngl", "99", "-b", "2048", "-ub", "2048", "-fa", "on", *opts], env=env, stdout=open(log, "w"), stderr=subprocess.STDOUT)
def post(path, body):
    return json.load(urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", json.dumps(body).encode(), {"Content-Type": "application/json"}), timeout=200))
row = {"name": name, "turns": []}
try:
    for _ in range(120):
        try: urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health", timeout=2); break
        except Exception:
            if p.poll() is not None: raise RuntimeError("server ended")
            time.sleep(0.5)
    ids = post("/tokenize", {"content": open("/content/bench_prompt.txt", encoding="utf-8").read()})["tokens"]
    for d in (3000, 6000, 10000, 14000, 19000, 24000, 30000, 38000):
        t0 = time.time(); t = post("/completion", {"prompt": ids[:d], "n_predict": 300, "cache_prompt": True, "temperature": 0.6, "top_k": 20, "top_p": 0.95, "min_p": 0, "ignore_eos": True, "seed": 1})["timings"]
        row["turns"].append({"chat": d, "wall": round(time.time() - t0, 1), "read_s": round(t["prompt_ms"] / 1000, 1), "write_s": round(t["predicted_ms"] / 1000, 1), "drafted": t.get("draft_n"), "accepted": t.get("draft_n_accepted")})
        json.dump(row, open(f"/content/turns_{name}.json", "w"))
except Exception as e: row["error"] = repr(e)[:200]
row["done"] = True; json.dump(row, open(f"/content/turns_{name}.json", "w")); p.kill(); p.wait()
