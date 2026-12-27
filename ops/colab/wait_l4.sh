#!/usr/bin/env bash
# Ask for an L4 until one is given; then arm the self-stop, start the server, the tunnel and the keep-alive.
# One request per minute (user, 2026-12-26). The CLI repeats a refused request 3 times by itself, with pauses of
# 10, 20 and 40 s: that is off here, so that one try is one request.
# usage: wait_l4.sh NAME HOURS   (HOURS: hard lifetime of the runtime). Log lines: try / GOT L4 / READY / FAILED.
cd "$(dirname "$0")/../.." || exit 1
n=$1; h=$2; S=ops/colab/state; export PATH=$HOME/.local/bin:$PATH; i=0
[[ "$n" =~ ^gs-[0-9]{8}-[0-9]{4}$ ]] || { echo "bad name"; exit 2; }
exec 9> $S/wait_l4.lock; flock -n 9 || { echo "another wait loop is running"; exit 2; }
export COLAB_CLI_ASSIGN_RETRIES=0
while true; do
  i=$((i+1)); t0=$SECONDS; r=$(timeout 300 colab new -s "$n" --gpu L4 2>&1 | grep -v Creating | cut -c1-140 | tail -1); echo "try $i $(date '+%T') $r"
  s=$(colab sessions 2>/dev/null)
  if grep "$n" <<< "$s" | grep -q L4; then break; fi
  if grep -q "$n" <<< "$s"; then echo "not an L4: stopping"; colab stop -s "$n"
  elif grep -q "Hardware:" <<< "$s"; then echo "FAILED unknown runtime alive, not asking again: $s"; exit 6; fi  # a request that timed out may still have been granted
  w=$((60 - (SECONDS - t0))); [ $w -gt 0 ] && sleep $w
done
echo "GOT L4 $(date +%T)"
secs=$(python3 -c "print(int($h*3600))"); dl=$(date -u -d "+$secs sec" -Iseconds)
python3 ops/colab/reg.py "$n" gpu=L4 workers=1 mode=attached deadline=$dl batch=nanbeige-q4 commit=$(git rev-parse HEAD) units_before="$(cat $S/units_before)" > /dev/null
fail(){ echo "FAILED $1: stopping the runtime"; colab stop -s "$n" || colab stop -s "$n"; python3 ops/colab/reg.py "$n" status=stopped teardown_by=agent_stop > /dev/null; exit 5; }
for t in 1 2 3; do timeout 90 colab exec -s "$n" --env SELFSTOP_S=$secs -f ops/colab/remote/selfstop.py 2>&1 | grep "selfstop armed" && break; [[ $t == 3 ]] && fail selfstop; done
python3 ops/colab/reg.py "$n" mode=detached > /dev/null
timeout 90 colab upload -s "$n" ops/colab/remote/serve.sh /content/serve.sh > /dev/null 2>&1 || fail upload
echo 'import subprocess; subprocess.Popen("bash /content/serve.sh 131072 > /content/serve.log 2>&1", shell=True, start_new_session=True, stdin=subprocess.DEVNULL); print("serve started")' | timeout 90 colab exec -s "$n" 2>&1 | grep "serve started" || fail serve
setsid nohup bash ops/colab/tunnel.sh "$n" > $S/tunnel_$n.log 2>&1 9>&- < /dev/null &
setsid nohup bash ops/colab/keepalive.sh "$n" > $S/keepalive_$n.log 2>&1 9>&- < /dev/null &
for k in $(seq 90); do curl -s -m 5 http://127.0.0.1:11556/api/tags | grep -q 'q4-128k' && { echo "READY $(date +%T) deadline $dl"; exit 0; }; sleep 5; done
fail "server not ready"
