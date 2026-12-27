import json, re, sys
for d in re.findall(r'\{"name".*?\]\s*(?:, "error": ".*?")?(?:, "done": true)?\}', sys.stdin.read(), re.S):
    d = json.loads(d); print(d["name"], "DONE" if d.get("done") else "", d.get("error", ""))
    for t in d["turns"]: print(f"   chat {t['chat']:6d}: wall {t['wall']:5.1f} s = read {t['read_s']:5.1f} + write {t['write_s']:5.1f} | write {300/max(t['write_s'],.01):6.1f} tok/s" + (f" | hit {t['accepted']}/{t['drafted']}" if t.get("drafted") else ""))
