"""Register / update a runtime in ops/colab/state/sessions.json. usage: reg.py NAME key=value ..."""
import json, sys, pathlib, datetime as dt
p = pathlib.Path(__file__).parent / "state/sessions.json"
s = json.loads(p.read_text()) if p.exists() else {}
name, kv = sys.argv[1], dict(a.split("=", 1) for a in sys.argv[2:])
e = s.setdefault(name, {"gpu": "CPU", "workers": 0, "commit": "", "created": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                        "deadline": "", "mode": "attached", "status": "active", "units_before": 0.0, "teardown_by": ""})
# owner Claude session: since 2026-11-26 (user-approved patch) colab_guard.py session-end stops only the runtimes whose
# owner_session is the ending session (or with no owner). Stop hook and reap ignore this field.
import os  # noqa: E402
if os.environ.get("CLAUDE_CODE_SESSION_ID") and "owner_session" not in e:
    e["owner_session"] = os.environ["CLAUDE_CODE_SESSION_ID"]
for k, v in kv.items():
    e[k] = float(v) if k.startswith("units") else (int(v) if k == "workers" else v)
p.write_text(json.dumps(s, indent=2) + "\n"); print(name, e)
