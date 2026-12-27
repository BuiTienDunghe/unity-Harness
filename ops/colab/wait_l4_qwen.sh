#!/usr/bin/env bash
# Ask for an L4 once a minute until one is given; then arm the self-stop, set up Qwen3.5-4B, the relay, the tunnel and the keep-alive.
# usage: wait_l4_qwen.sh NAME HOURS     (HOURS: hard lifetime of the runtime)    Log lines: try / GOT L4 / READY / FAILED.
# State files stay in the main checkout, where the Colab guard reads them. Based on wait_l4.sh.
H=$(cd "$(dirname "$0")" && pwd); R=${BENCH_ROOT:-/home/vha72/projects/unity-Harness}; cd "$R" || exit 1
n=$1; h=$2; S=ops/colab/state; export PATH=$HOME/.local/bin:$PATH; i=0
[[ "$n" =~ ^gs-[0-9]{8}-[0-9]{4}$ ]] || { echo "bad name"; exit 2; }
exec 9> $S/wait_l4.lock; flock -n 9 || { echo "another wait loop is running"; exit 2; }
export COLAB_CLI_ASSIGN_RETRIES=0
while true; do
  i=$((i+1)); t0=$SECONDS; r=$(timeout 300 colab new -s "$n" --gpu L4 2>&1 | grep -v Creating | cut -c1-140 | tail -1); echo "try $i $(date '+%T') $r"
  s=$(colab sessions 2>/dev/null)
  if grep "$n" <<< "$s" | grep -q L4; then break; fi
  if grep -q "$n" <<< "$s"; then echo "not an L4: stopping"; colab stop -s "$n"
  elif grep -q "Hardware:" <<< "$s"; then echo "FAILED unknown runtime alive, not asking again: $s"; exit 6; fi
  w=$((60 - (SECONDS - t0))); [ $w -gt 0 ] && sleep $w
done
echo "GOT L4 $(date +%T)"
secs=$(python3 -c "print(int($h*3600))"); dl=$(date -u -d "+$secs sec" -Iseconds)
python3 ops/colab/reg.py "$n" gpu=L4 workers=1 mode=attached deadline=$dl batch=bench-v9-qwen commit=$(git -C "$H" rev-parse HEAD) units_before="$(cat $S/units_before)" > /dev/null
fail(){ echo "FAILED $1: stopping the runtime"; colab stop -s "$n" || colab stop -s "$n"; python3 ops/colab/reg.py "$n" status=stopped teardown_by=agent_stop > /dev/null; exit 5; }
for t in 1 2 3; do timeout 90 colab exec -s "$n" --env SELFSTOP_S=$secs -f ops/colab/remote/selfstop.py 2>&1 | grep "selfstop armed" && break; [[ $t == 3 ]] && fail selfstop; done
python3 ops/colab/reg.py "$n" mode=detached > /dev/null
for f in serve_qwen.sh relay.py bench_qwen.py; do for t in 1 2 3; do timeout 90 colab upload -s "$n" "$H/remote/$f" /content/$f > /dev/null 2>&1 && break; [[ $t == 3 ]] && fail "upload $f"; done; done
bash ops/colab/vm.sh "$n" "[ -e /content/setup.on ] || { touch /content/setup.on; setsid nohup bash /content/serve_qwen.sh setup > /content/setup.log 2>&1 < /dev/null & }; echo started" | grep -q started || fail setup
setsid nohup bash ops/colab/tunnel.sh "$n" 11557 11436 > $S/tunnel_$n.log 2>&1 9>&- < /dev/null &
setsid nohup python3 ops/colab/resume_proxy.py 11556 11557 > $S/resume_$n.log 2>&1 9>&- < /dev/null &
setsid nohup bash ops/colab/keepalive.sh "$n" > $S/keepalive_$n.log 2>&1 9>&- < /dev/null &
for k in $(seq 120); do curl -s -m 5 http://127.0.0.1:11556/v1/models | grep -q 'qwen3.5-4b-128k-fn' && { echo "READY $(date +%T) deadline $dl"; exit 0; }; sleep 5; done
fail "server not ready"
