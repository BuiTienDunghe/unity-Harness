import json, sys
for l in sys.stdin:
    try: d = json.loads(l)
    except ValueError: continue
    if "name" not in d: print("FINAL"); continue
    print(f"{d['name']:32s}", " | ".join(f"{p['chat']//1000}k: {1000/p['ms_per_token']:5.1f} tok/s" + (f" ({p['accepted']}/{p['drafted']})" if p.get("drafted") else "") + (f" {int(p['sm_mhz_memutil_w_mib'][0])}MHz {p['sm_mhz_memutil_w_mib'][3]/1000:.1f}GB" if p.get('sm_mhz_memutil_w_mib') else "") for p in d["points"]), d.get("error", ""), (d.get("log") or "")[-200:])
