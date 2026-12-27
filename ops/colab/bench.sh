#!/usr/bin/env bash
# Runs remote/bench.py on the runtime after the batch (about 15 minutes) and brings the results home. usage: bench.sh NAME
# Not run when less than 45 minutes are left before the self-stop; ended at once when somebody uses the server again.
cd "$(dirname "$0")/../.." || exit 1; export PATH=$HOME/.local/bin:$PATH
n=$1; D=/mnt/c/Users/vha72/uw/logs/nanbeige-v8-20261227/server
left=$(python3 -c "import json,datetime as d;print(int((d.datetime.fromisoformat(json.load(open('ops/colab/state/sessions.json'))['$n']['deadline'])-d.datetime.now(d.timezone.utc)).total_seconds()))")
[ "$left" -lt 2700 ] && { echo "bench not run: $left s left"; exit 3; }
ex(){ echo "$1" | timeout 60 colab exec -s "$n" 2>&1; }
timeout 60 colab upload -s "$n" ops/colab/remote/bench.py /content/bench.py > /dev/null 2>&1
bash ops/colab/vm.sh "$n" "[ -e /content/bench.on ] || { touch /content/bench.on; setsid nohup python3 /content/bench.py > /content/bench.log 2>&1 < /dev/null & }"
for i in $(seq 50); do
  sleep 30
  if pgrep -f 'run_nanbeige_batch|nanbeige\.ps1' > /dev/null || ss -tn state established "( sport = :11556 )" | grep -q ":11556"; then
    ex 'import subprocess; subprocess.run("pkill -f [b]ench.py; pkill -f [1]8099", shell=True); print("bench off")' | tail -1; echo "bench ended: server in use"; exit 4; fi
  timeout 60 colab download -s "$n" /content/bench.jsonl $D/bench.new > /dev/null 2>&1 && mv $D/bench.new $D/bench.jsonl
  grep -q '"final"' $D/bench.jsonl 2>/dev/null && { echo "bench done: $(grep -c points $D/bench.jsonl) settings"; exit 0; }
done
ex 'import subprocess; subprocess.run("pkill -f [b]ench.py; pkill -f [1]8099", shell=True); print("bench off")' | tail -1; echo "bench stopped after 25 min"; exit 5
