#!/usr/bin/env bash
# Returns when there is news about the batch, or after MAX_S. usage: hold.sh NAME MAX_S
cd "$(dirname "$0")/../.." || exit 1
n=$1; W=ops/colab/state/watch_$n.log; R=/mnt/c/Users/vha72/uw/runs; e=$(( $(date +%s) + $2 )); r="no news"
res(){ cat $R/nanbeige-v8*/*/results.jsonl 2>/dev/null | wc -l; }
d0=$(res); a0=$(grep -c ALERT "$W"); b0=$(pgrep -fc 'run_nanbeige_batch')
while (( $(date +%s) < e )); do
  a=$(awk '/MemAvailable/{print int($2/1024)}' /proc/meminfo)
  (( a < ${LOW_MB:-1000} )) && { r="LOW RAM"; break; }
  [ "$(res)" != "$d0" ] && { r="TASK DONE"; break; }
  [ "$(grep -c ALERT "$W")" != "$a0" ] && { r="ALERT"; break; }
  pgrep -f "^bash ops/colab/watch.sh $n" > /dev/null || { r="WATCHER ENDED"; break; }
  [ "$b0" != 0 ] && ! pgrep -f 'run_nanbeige_batch' > /dev/null && { r="BATCH ENDED"; break; }
  [ -z "$(find $R/nanbeige-v8* -type f -mmin -${STALL_MIN:-20} -print -quit)" ] && [ "$b0" != 0 ] && { r="NO NEW TURN FOR ${STALL_MIN:-20} MIN"; break; }
  sleep 15
done
echo "$r $(date +%T) RAM free ${a}MB"; tail -3 "$W"; tail -1 ops/colab/state/keepalive_$n.log
python3 - <<'P'
import glob, json, os
R = "/mnt/c/Users/vha72/uw/runs/nanbeige-v8"
for p in sorted(glob.glob(R + "*/*/results.jsonl"), key=os.path.getmtime):
    for l in open(p):
        d = json.loads(l); print("DONE", d["instance_id"], "reward", d.get("reward"), d.get("status"), d.get("exit_reason"))
live = sorted(glob.glob(R + "*/*/trajectories/*/*partial.json"), key=os.path.getmtime)
if live:
    try:
        d = json.load(open(live[-1])); print("NOW", live[-1].split("/")[-2], "turns", d.get("n_steps"), "model sec", round(d.get("elapsed_sec") or 0))
    except ValueError: print("NOW", live[-1].split("/")[-2], "(being written)")
P
