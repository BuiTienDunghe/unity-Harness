#!/usr/bin/env bash
# Background watcher of one model-server runtime. It ends the runtime when nobody has used it for IDLE_S seconds.
# usage: setsid nohup bash ops/colab/watch.sh NAME > /dev/null 2>&1 &      log: ops/colab/state/watch_NAME.log
# In use = the batch script runs, or a client is connected to the tunnel, or a run file changed in the last IDLE_S.
# Never stops a runtime that is in use. DRY=1: says what it would do.
cd "$(dirname "$0")/../.." || exit 1; export PATH=$HOME/.local/bin:$PATH
n=${1:?usage: watch.sh NAME}; S=ops/colab/state; LOG=${LOG:-$S/watch_$n.log}
POLL_S=${POLL_S:-60} IDLE_S=${IDLE_S:-600} PORT=${PORT:-11556} BATCH_RE=${BATCH_RE:-'run_nanbeige_batch|nanbeige\.ps1'} RUNS=${RUNS:-/mnt/c/Users/vha72/uw/runs/nanbeige-v8}
exec 8> "$LOG.lock"; flock -n 8 || { echo "a watcher is already running"; exit 2; }
say(){ echo "$(date '+%F %T') $*" >> "$LOG"; }
last=$(date +%s); bad=0; k=0; grep -q '"final"' /mnt/c/Users/vha72/uw/logs/nanbeige-v8-20261227/server/bench.jsonl 2>/dev/null && benched=1; say "watch start pid $$ idle limit ${IDLE_S}s"
while true; do
  now=$(date +%s); why=""
  pgrep -f "$BATCH_RE" > /dev/null && why="batch"
  ss -tn state established "( sport = :$PORT )" 2>/dev/null | grep -q ":$PORT" && why="$why client"
  [ -n "$(find "$RUNS"* -type f -newermt "@$((now - IDLE_S))" -print -quit 2>/dev/null)" ] && why="$why files"
  [ -n "$(find "$S/keep_$n" -mmin -60 2>/dev/null)" ] && why="$why kept"  # touch this file to hold the runtime for an hour
  [ -n "$why" ] && last=$now
  if curl -s -m 15 "http://127.0.0.1:$PORT/v1/models" | grep -q models; then [ $bad -ge 5 ] && say "server answers again"; bad=0; else bad=$((bad+1)); fi
  if [ $bad -ge 5 ] && [ $((bad % 5)) -eq 0 ]; then
    s=$(timeout 60 colab sessions 2>/dev/null); rc=$?
    if [ $rc -eq 0 ] && ! grep -q "$n" <<< "$s"; then say "ALERT runtime gone"; by=vm_self_stop; break; fi
    say "ALERT server does not answer for $bad polls, runtime listed (rc $rc)"
  fi
  [ $((k++ % 10)) -eq 0 ] && say "in use:${why:- no} bad=$bad idle=$((now-last))s"
  if [ $((now - last)) -ge "$IDLE_S" ] && [ -z "$benched$DRY" ]; then  # one speed test, then look again who uses the server
    benched=1; say "bench start"; say "$(timeout 2400 bash ops/colab/bench.sh "$n" 2>&1 8>&- | tail -1)"; last=$(( $(date +%s) - IDLE_S + 120 )); continue; fi
  if [ $((now - last)) -ge "$IDLE_S" ]; then say "finish: not used for $((now-last))s"; by=agent_stop; break; fi
  sleep "$POLL_S" 8>&-
done
[ -n "$DRY" ] && { say "DRY: would stop $n ($by)"; exit 0; }
listed(){ local s; s=$(timeout 60 colab sessions 2>/dev/null) || return 0; grep -q "$n" <<< "$s"; }  # no answer counts as listed
# The tunnel reconnects with `colab ssh --force`, which makes a new CPU runtime of the same name (2026-12-27): it ends before the stop.
helpers_off(){ pkill -f "ops/colab/(keepalive|tunnel).sh $n( |$)"; pkill -f "(ssh .*root@$n|colab ssh .*-s $n)( |$)"; return 0; }
if [ $by = agent_stop ]; then
  say "keep logs: $(timeout 900 bash ops/colab/keeplogs.sh "$n" final 2>&1 | tail -1)"
fi
helpers_off; gone=""
[ $by = agent_stop ] && timeout 120 colab stop -s "$n" >> "$LOG" 2>&1
for t in 1 2 3; do  # gone = still not listed RECHECK_S after the stop
  sleep "${RECHECK_S:-60}"; listed || { gone=1; break; }
  say "still listed, stop again ($t)"; helpers_off; timeout 120 colab stop -s "$n" >> "$LOG" 2>&1
done
[ -z "$gone" ] && ! listed && gone=1
[ -z "$gone" ] && { say "ALERT $n STILL LISTED: stop it by hand: colab stop -s $n"; exit 1; }
python3 ops/colab/reg.py "$n" status=stopped teardown_by=$by > /dev/null
u=$(timeout 60 colab usage 2>/dev/null)
python3 - "$n" "$by" "$RUNS" "$u" >> "$LOG" <<'P'
import csv, datetime as dt, glob, json, re, sys
n, by, runs, u = sys.argv[1:]
e = json.load(open("ops/colab/state/sessions.json"))[n]
rows = [json.loads(x) for p in glob.glob(runs + "*/*/results.jsonl") for x in open(p) if x.strip()]
ok = sum(r.get("status") == "completed" for r in rows)
bal = re.search(r"balance: ([\d.]+)", u); after = float(bal[1]) if bal else ""
used = round(e["units_before"] - after, 2) if bal else ""
h = (dt.datetime.now(dt.timezone.utc) - dt.datetime.fromisoformat(e["created"])).total_seconds() / 3600
csv.writer(open("ops/colab/ledger.csv", "a"), lineterminator="\n").writerow([n, e["created"][:10], e["gpu"], e["workers"], e["commit"][:8], e.get("batch", ""),
    ok, len(rows) - ok, round(h, 2), e["units_before"], after, used, "", round(used / ok, 2) if bal and ok else "", "", "", "", by, "jobs = tasks played"])
print("ledger row written: tasks", len(rows), "units used", used)
P
say "done: $n stopped ($by)"
