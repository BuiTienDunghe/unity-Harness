#!/usr/bin/env bash
# Puts the resumable relay in front of the tunnel at the moment no task uses the model: when the results of batch 1 are written.
cd "$(dirname "$0")/../.." || exit 1; n=$1; L=/mnt/c/Users/vha72/uw/logs/nanbeige-v8-20261227/batch/nanbeige-v8-df.log; S=ops/colab/state
until grep -q "START BATCH 2" "$L" || [ -s /mnt/c/Users/vha72/uw/runs/nanbeige-v8-df-mf10/redrunner/results.jsonl ]; do sleep 1; done
echo "$(date +%T) swap"; pkill -f "^bash ops/colab/tunnel.sh $n"; pkill -f "ssh -N -L 127.0.0.1:11556"; pkill -f "colab ssh --proxy-mode --force -s $n"; sleep 1
setsid nohup bash ops/colab/tunnel.sh $n 11557 11436 > $S/tunnel_$n.log 2>&1 < /dev/null &
setsid nohup python3 ops/colab/resume_proxy.py 11556 11557 > $S/resume_$n.log 2>&1 < /dev/null &
for i in $(seq 60); do curl -s -m 3 http://127.0.0.1:11556/v1/models | grep -q nanbeige4.3 && { echo "$(date +%T) relay in place"; exit 0; }; sleep 1; done; echo "$(date +%T) ALERT relay not answering"; exit 1
