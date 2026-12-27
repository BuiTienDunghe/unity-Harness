"""What the model did in a run, turn by turn, and the grades. usage: python3 ops/gemini/watch.py NAME [TASK] [--think]"""
import glob, json, os, re, sys

args = [a for a in sys.argv[1:] if not a.startswith("--")]
root = f"/mnt/c/Users/vha72/uw/runs/{args[0]}/"
one = lambda s: " ".join(str(s).split())  # noqa: E731
for path in sorted(glob.glob(root + "*/trajectories/*/trajectory*.json"), key=os.path.getmtime):
    task = path.split("/")[-2]
    if len(args) > 1 and task != args[1]:
        continue
    try:
        run = json.load(open(path, encoding="utf-8"))
    except ValueError:
        continue  # being written
    print(f"\n##### {task} {os.path.basename(path)}  exit={run.get('exit_reason')} turns={run.get('n_steps')} sec={round(run.get('elapsed_sec') or 0)}")
    v8 = (run.get("leaf_extension") or {}).get("v8") or {}
    if v8:
        print("  ", {k: v8.get(k) for k in ("green_sec", "refusals_shortened", "saved_value_notes", "failing_first", "failing_best", "total")})
    turn, refused, sent, again = 0, 0, set(), 0
    for m in run.get("messages") or []:
        if m["role"] == "assistant":
            turn += 1
            think = str(m.get("reasoning_content") or "")
            for c in m.get("tool_calls") or []:
                name, a = c["function"]["name"], c["function"]["arguments"]
                try:
                    a = json.loads(a) if isinstance(a, str) else a
                except ValueError:
                    a = {}
                if name == "Edit":
                    extra = "".join(f" {k}={a[k]}" for k in ("line", "replace_all") if a.get(k))
                    print(f"  [{turn}] think {len(think)} Edit {str(a.get('file_path')).split('/')[-1]}{extra}: {one(a.get('old_string'))[-110:]!r} => {one(a.get('new_string'))[-140:]!r}")
                    key = (a.get("file_path"), one(a.get("old_string")), a.get("line"))
                    last = key
                else:
                    print(f"  [{turn}] think {len(think)} {name} {one(a.get('file_path') or a.get('query') or '')[-90:]}")
            if "--think" in sys.argv and think:
                print("        ...", one(think)[-500:])
            if not m.get("tool_calls"):
                print(f"  [{turn}] STOPS: {one(m.get('content'))[:500]}")
        elif m["role"] == "tool":
            s = str(m["content"])
            if not s.startswith("Edited ") and ("old_string was not found" in s or "nothing was changed in" in s or "old_string matched" in s):
                refused += 1
                again += last in sent
                sent.add(last)
            for hit in re.findall(r"\d+/\d+ visible tests pass[^\n]{0,200}|ValueError[^\n]{0,90}|ERROR[^\n]{0,160}|Edited [^\n]{0,90}", s)[:2]:
                print("        <<", hit)
    print(f"  refused edits: {refused}, the same one sent again: {again}")
for path in glob.glob(root + "*/trajectories/*/trajectory_seed-0.json"):
    run = json.load(open(path, encoding="utf-8"))
    print("GRADE (hidden tests)", path.split("/")[-2], "reward", run.get("reward"), one(run.get("test_output"))[:420])
