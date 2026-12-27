"""Tables of the Nanbeige runs, made again each minute from the raw logs.
  metrics/turns.csv    one line per turn: tokens read, written, thought; seconds; tokens per second; draft hits; VRAM, GPU use, watts
  metrics/tasks.csv    one line per chat: totals, average speed, result
  chats/*.json         a copy of every chat, also of one that was lost and played again (the harness writes over it)
usage: python3 ops/colab/metrics.py"""
import csv, datetime as dt, glob, json, os, re, shutil

D, R = "/mnt/c/Users/vha72/uw/logs/nanbeige-v8-20261227", "/mnt/c/Users/vha72/uw/runs/"
DFLASH_START = dt.datetime(2026, 12, 26, 20, 44, 7)  # UTC, start of the llama-server with the draft model
for x in ("metrics", "chats"): os.makedirs(f"{D}/{x}", exist_ok=True)
try:
    from tokenizers import Tokenizer
    _t = Tokenizer.from_file(os.path.expanduser("~/lfm3-probe/tok-nanbeige/tokenizer.json")); count = lambda s: len(_t.encode(s).ids)
except Exception: count = lambda s: ""


def gpu():
    rows = []
    for name in ("gpu.csv", "gpu2.csv"):
        for r in csv.reader(open(f"{D}/server/{name}")) if os.path.exists(f"{D}/server/{name}") else []:
            try: rows.append((dt.datetime.strptime(r[0], "%Y/%m/%d %H:%M:%S.%f"), *(float(x.split()[0]) for x in r[1:4]), float(r[4].split()[0]) if len(r) > 4 else None))
            except (ValueError, IndexError): pass
    return sorted(rows, key=lambda r: r[0])


def requests():
    """Every request of the two servers: end time, prompt, written, seconds, draft hits."""
    out = []
    p = f"{D}/server/dflash.log"
    cur = {}
    for l in open(p, errors="replace") if os.path.exists(p) else []:
        if not (m := re.match(r"(\d+)\.(\d+)\.(\d+)\.\d+ .*?task (\d+) \| (.*)", l)): continue
        c = cur.setdefault(m[4], {"server": "dflash", "task": m[4]}); s = m[5]
        if x := re.search(r"prompt eval time =\s+([\d.]+) ms /\s+(\d+)", s): c.update(read_s=float(x[1]) / 1e3, read_new=int(x[2]))
        elif x := re.search(r"eval time =\s+([\d.]+) ms /\s+(\d+)", s): c.update(write_s=float(x[1]) / 1e3, out=int(x[2]))
        elif x := re.search(r"\(\s*(\d+) accepted /\s*(\d+) generated", s): c.update(hit=int(x[1]), drafted=int(x[2]))
        elif "stop processing" in s and "out" in c: c["end"] = DFLASH_START + dt.timedelta(minutes=int(m[1]), seconds=int(m[2])); out.append(c)
    p, c = f"{D}/server/ollama.log", {}
    for l in open(p, errors="replace") if os.path.exists(p) else []:
        if x := re.search(r"prompt eval time =\s+([\d.]+) ms /\s+(\d+)", l): c = {"server": "ollama", "read_s": float(x[1]) / 1e3, "read_new": int(x[2])}
        elif x := re.search(r"  eval time =\s+([\d.]+) ms /\s+(\d+)", l): c.update(write_s=float(x[1]) / 1e3, out=int(x[2]))
        elif (x := re.match(r"\[GIN\] (\S+) - (\S+) .*chat/completions", l)) and "out" in c: c["end"] = dt.datetime.strptime(x[1] + x[2], "%Y/%m/%d%H:%M:%S"); out.append(c); c = {}
    return out


G, Q = gpu(), requests(); turns, tasks = [], []
for p in sorted(glob.glob(R + "nanbeige-v8*/*/trajectories/*/trajectory*.json"), key=os.path.getmtime):
    try: d = json.load(open(p, encoding="utf-8"))
    except ValueError: continue
    run, task = p.split("/")[-5], p.split("/")[-2]; keep = f"{D}/chats/{run}__{task}__{str(d.get('trajectory_id'))[:8]}.json"
    if d.get("n_steps") and (not os.path.exists(keep) or os.path.getmtime(p) > os.path.getmtime(keep)): shutil.copy2(p, keep)
at, server = {"ollama": 0, "dflash": 0}, lambda run: "dflash" if "-df-" in run else "ollama"
for p in sorted(glob.glob(f"{D}/chats/*.json"), key=os.path.getmtime):
    run, task, chat = os.path.basename(p)[:-5].split("__"); d = json.load(open(p, encoding="utf-8")); mine = []
    ext = (d.get("leaf_extension") or {}).get("model_requests") or []; pool = [q for q in Q if q["server"] == server(run)]
    A = [m for m in d["messages"] if m["role"] == "assistant"]
    for i, a in enumerate(A, 1):
        r = next((x for x in ext if x.get("turn") == i), {}); text = a.get("content") or ""; m = re.search(r"<think>(.*?)(?:</think>|$)", text, re.S)
        q, k = None, at[server(run)]
        if r.get("completion_tokens"):  # the same request in the server's log: same number of tokens, in order
            j = next((j for j in range(k, len(pool)) if abs(pool[j]["out"] - r["completion_tokens"]) <= 1), None)
            if j is not None: q = pool[j]; at[server(run)] = j + 1
        w = q["write_s"] if q else (r["sec"] - (r.get("first_token_sec") or 0) if r.get("sec") else None); o = r.get("completion_tokens")
        g = [x for x in G if q and q["end"] - dt.timedelta(seconds=w + 8) <= x[0] <= q["end"] + dt.timedelta(seconds=8)]; av = lambda n: round(sum(v) / len(v), 1) if (v := [x[n] for x in g if x[n] is not None]) else ""
        mine.append({"run": run, "task": task, "chat": chat, "turn": i, "end_utc": q["end"].strftime("%H:%M:%S") if q else "", "prompt_tokens": r.get("prompt_tokens", ""), "newly_read_tokens": q["read_new"] if q else "", "written_tokens": o or "",
            "thinking_tokens": count(m[1]) if m else 0, "answer_tokens": count(re.sub(r"<think>.*?(</think>|$)", "", text, flags=re.S).strip()), "tool_calls": len(a.get("tool_calls") or []),
            "first_token_s": r.get("first_token_sec", ""), "write_s": round(w, 2) if w else "", "tok_per_s": round(o / w, 1) if o and w else "", "draft_hit": q.get("hit", "") if q else "", "drafted": q.get("drafted", "") if q else "",
            "vram_mib": int(max(x[2] for x in g)) if g else "", "gpu_util": av(1), "watt": av(3), "sm_mhz": av(4), "finish": r.get("finish_reason", "")})
    turns += mine; S = lambda k: sum(x[k] for x in mine if x[k] != ""); w = S("write_s")
    v = (d.get("leaf_extension") or {}).get("v8") or {}
    tasks.append({"run": run, "task": task, "chat": chat, "turns": len(A), "elapsed_s": round(d.get("elapsed_sec") or 0), "exit": d.get("exit_reason"), "hidden_grade": d.get("reward"), "tests_failing_first": v.get("failing_first"), "tests_failing_best": v.get("failing_best"), "tests": v.get("total"),
        "written_tokens": S("written_tokens"), "thinking_tokens": S("thinking_tokens"), "newly_read_tokens": S("newly_read_tokens"), "final_chat_tokens": d.get("context_tokens"), "write_s": round(w, 1), "tok_per_s": round(S("written_tokens") / w, 1) if w else "",
        "draft_hit_share": round(S("draft_hit") / S("drafted"), 3) if S("drafted") else "", "vram_max_mib": max([x["vram_mib"] for x in mine if x["vram_mib"] != ""], default=""), "complete": bool(ext)})
for name, rows in (("turns", turns), ("tasks", tasks)):
    if rows:
        with open(f"{D}/metrics/{name}.csv", "w", newline="") as f: c = csv.DictWriter(f, rows[0]); c.writeheader(); c.writerows(rows)
print("turns", len(turns), "chats", len(tasks), "requests in server logs", len(Q), "gpu samples", len(G))
