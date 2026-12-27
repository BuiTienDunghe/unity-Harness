#!/usr/bin/env bash
# Keeps everything about the Nanbeige batch in uw\logs\nanbeige-v8-20261227: Unity Editor and MCP logs (hard links, so they
# stay whole after the harness deletes its workspace), model server and GPU logs of the VM, batch output, code and tasks used.
# usage: keeplogs.sh NAME          loop until the batch and the watcher are gone
#        keeplogs.sh NAME final    one full pass (the watcher does this before it stops the runtime)
cd "$(dirname "$0")/../.." || exit 1; export PATH=$HOME/.local/bin:$PATH
n=${1:?usage: keeplogs.sh NAME [final]}; U=/mnt/c/Users/vha72/uw; D=$U/logs/nanbeige-v8-20261227; T0=$(date -d "2026-12-27 02:32:00 +0700" +%s)  # start of the batch
mkdir -p $D/{unity,server,batch,code,metrics}
links(){ local f b d i; for f in $U/s/{mf-ca,mf-rr,mp-dev}-*.log; do
    [ -f "$f" ] && [ "$(stat -c %Y "$f")" -ge "$T0" ] || continue
    b=${f##*/}; d=$D/unity/$b; i=1; while [ -e "$d" ] && ! [ "$f" -ef "$d" ]; do i=$((i+1)); d=$D/unity/${b%.log}.$i.log; done
    [ -e "$d" ] || ln "$f" "$d" 2>/dev/null || cp "$f" "$d"; done; }
batch(){ cp /tmp/nanbeige-v8.log ops/colab/state/*_"$n".log ops/colab/state/sessions.json $D/batch/ 2>/dev/null; python3 ops/colab/readable.py > $D/batch/readable.txt 2>&1; ~/.venvs/unity-harness/bin/python ops/colab/metrics.py > $D/batch/metrics.txt 2>&1; }
# this PC: its own GPU, memory and load, every 10 s
pc(){ local o=$D/metrics/pc.csv; [ -s $o ] || echo "time,gpu_util,vram_mib,gpu_c,gpu_w,wsl_free_mib,load1" > $o; echo "$(date '+%F %T'),$(nvidia-smi --query-gpu=utilization.gpu,memory.used,temperature.gpu,power.draw --format=csv,noheader,nounits | tr -d ' '),$(awk '/MemAvailable/{print int($2/1024)}' /proc/meminfo),$(cut -d' ' -f1 /proc/loadavg)" >> $o; }
# after the last download: every file here at least as long as it was on the VM before the download
sizes(){ bash ops/colab/vm.sh "$n" "cd /content; wc -c ollama.log dflash.log serve.log gpu.csv gpu2.csv 2>/dev/null | grep -v total" 12; }
check(){ local bad="" b f; while read -r b f; do [ -n "$f" ] && [ "$(stat -c %s $D/server/$f 2>/dev/null || echo 0)" -lt "$b" ] && bad="$bad $f"; done <<< "$1"; [ -n "$1" ] && [ -z "$bad" ] && echo "VERIFIED: all server logs are on this PC" || echo "ALERT not complete:$bad"; }
server(){ local f; for f in ollama.log dflash.log serve.log gpu.csv gpu2.csv relay.log bench_part1.jsonl turns_draft_q8.json turns_plain_q8.json Modelfile; do for t in 1 2 3; do timeout 90 colab download -s "$n" /content/$f $D/server/$f.new > /dev/null 2>&1 && [ -s $D/server/$f.new ] && { mv $D/server/$f.new $D/server/$f; break; }; sleep 2; done; done; echo "$(date +%T) server logs: $(ls -s $D/server | tr '\n' ' ')"; }
if [ ! -e $D/code/start ]; then
  echo "batch start $(date -d @$T0)" > $D/code/start
  { git rev-parse HEAD; git status --short; } > $D/code/git.txt; git diff > $D/code/uncommitted.diff
  cp -r ops/gemini configs/v8-multi-place.yaml tasks/multi-fault-independent $U/nanbeige.ps1 $D/code/
fi
[ "$2" = final ] && { links; for t in 1 2 3; do z=$(sizes); server; v=$(check "$z"); [[ "$v" == VERIFIED* ]] && break; done; batch; echo "$v"; exit; }
exec 7> $D/.lock; flock -n 7 || { echo "already running"; exit 2; }
k=0; while true; do
  links; pc; [ $((k % 6)) -eq 5 ] && batch; [ $((k % 18)) -eq 6 ] && server >> $D/batch/keeplogs.log; k=$((k+1))
  pgrep -f run_nanbeige_batch > /dev/null || pgrep -f "^bash ops/colab/watch.sh $n" > /dev/null || { links; batch; exit; }
  sleep 10 7>&-
done
