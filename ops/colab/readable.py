"""Readable logs, one Markdown file per task: thinking, calls and results in full, plus what the harness did in each turn.
usage: python3 ops/colab/readable.py [RUN_GLOB] [OUT]"""
import glob, json, os, re, sys

G = sys.argv[1] if len(sys.argv) > 1 else "/mnt/c/Users/vha72/uw/runs/nanbeige-v8*"
OUT = sys.argv[2] if len(sys.argv) > 2 else "/mnt/c/Users/vha72/uw/logs/nanbeige-v8-20261227/readable"


def fence(s, kind="text"):
    s = s if isinstance(s, str) else json.dumps(s, ensure_ascii=False, indent=1)
    n = max([2] + [len(m) for m in re.findall(r"`{3,}", s)]) + 1
    return "`" * n + kind + "\n" + s.rstrip() + "\n" + "`" * n + "\n"


def order(p):
    m = re.search(r"attempt(\d+)", p)
    return (0, int(m[1])) if m else (1, "partial" in p)


for task in sorted(glob.glob(G + "/*/trajectories/*")):
    run, name = task.split("/")[-4], task.split("/")[-1]
    files = sorted(glob.glob(task + "/trajectory_seed-0*.json"), key=order)
    if any(f.endswith("seed-0.json") for f in files):
        files = [f for f in files if "partial" not in f]
    md, last = [f"# {name} ({run})\n"], None
    for f in files:
        try:
            d = json.load(open(f, encoding="utf-8"))
        except ValueError:
            continue  # being written
        last = d; ext = d.get("leaf_extension") or {}; v8 = ext.get("v8") or {}
        md.append(f"## {os.path.basename(f)}: {d.get('n_steps')} turns, {round(d.get('elapsed_sec') or 0)} s, exit `{d.get('exit_reason')}`, hidden-test grade {d.get('reward')}\n")
        md.append("<details><summary>What the model was given</summary>\n")
        md += [f"**{m['role']}**\n\n" + fence(m["content"]) for m in d["messages"][:2]] + ["</details>\n"]
        req = {}
        for r in ext.get("model_requests") or []:
            req.setdefault(r.get("turn"), []).append(r)
        state = {}
        for s in v8.get("state_log") or []:
            state.setdefault(s.get("step"), []).append(s["text"])
        for i, s in enumerate(d.get("steps") or [], 1):
            a = s["assistant"]; text = a.get("content") or ""; think = a.get("reasoning_content") or ""
            if m := re.match(r"\s*<think>(.*?)(?:</think>|$)", text, re.S):
                think, text = think + m[1], text[m.end():]
            md.append(f"### Turn {i}\n")
            for r in req.get(i, []):
                md.append(f"*Request: {r.get('prompt_tokens')} tokens in, {r.get('completion_tokens')} out, {r.get('sec')} s, first token {r.get('first_token_sec')} s, end `{r.get('finish_reason')}`, purpose {r.get('purpose')}*\n")
            md += ["**Harness: state block**\n\n" + fence(t) for t in state.get(i, [])]
            if think.strip(): md.append("**Thinking**\n\n" + fence(think.strip()))
            if text.strip(): md.append("**Answer**\n\n" + fence(text.strip()))
            obs = s.get("observations") or []
            for j, c in enumerate(a.get("tool_calls") or []):
                md.append(f"**Call** `{c['function']['name']}`\n\n" + fence(c["function"]["arguments"], "json"))
                if j < len(obs): md.append("**Result**\n\n" + fence(obs[j].get("observation")))
        md.append("### Harness counters\n\n" + fence({k: v for k, v in ext.items() if k != "model_requests"} | {"v8": {k: v for k, v in v8.items() if k != "state_log"}, "timings": d.get("timings")}, "json"))
        if d.get("test_output"): md.append("### Hidden-test output\n\n" + fence(d["test_output"]))
        if d.get("error"): md.append("### Error\n\n" + fence(d["error"]))
    os.makedirs(f"{OUT}/{run}", exist_ok=True)
    open(f"{OUT}/{run}/{name}.md", "w", encoding="utf-8").write("\n".join(md))
    print(run, name, "chats", len(files), "turns", last and last.get("n_steps"), "grade", last and last.get("reward"))
