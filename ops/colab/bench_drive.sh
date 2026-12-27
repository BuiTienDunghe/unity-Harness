#!/usr/bin/env bash
# Plays the runs of scripts/bench_harnesses.py one after the other until all are done or the units are used up; then stops the runtime.
# usage: bench_drive.sh NAME OUT MAX_UNITS    log: ops/colab/state/drive_NAME.log     Run it again after a stop: finished runs are skipped.
# Two lanes: start it twice. Each run is claimed by one lane; the lane that ends last stops the runtime.
R=/home/vha72/projects/unity-Harness; cd $R || exit 1; export PATH=$HOME/.local/bin:$PATH NO_DISTILL=1
n=$1; out=$2; max=$3; T=/mnt/c/Users/vha72/uw/bench; S=ops/colab/state; L=$S/drive_$n.log; mkdir -p $T/logs
say(){ echo "$(date '+%F %T') $*" | tee -a $L; }
units(){ local b; b=$(timeout 60 colab usage 2>/dev/null | grep -oE 'balance: [0-9.]+' | grep -oE '[0-9.]+'); [ -n "$b" ] && python3 -c "print(round($(cat $S/units_before)-$b,2))"; }
alive(){ curl -s -m 20 http://127.0.0.1:11600/r/ping/v1/models | grep -q 'qwen3.5-4b'; }
bash $T/go.sh $out plan < /dev/null | grep -E '^(ours|leaf|pi|claude) b9-' > $S/plan_$n.txt; say "drive start: $(grep -c todo $S/plan_$n.txt) runs to do, limit $max units"
end=done; miss=0; C=$S/claims_$n; mkdir -p $C
exec 7> $S/drive_$n.lanes; flock -s 7
while read -r h t state; do
  [ "$state" = todo ] && mkdir $C/$h-$t 2> /dev/null || continue
  u=$(units); [ -n "$u" ] && last=$u
  # a run may take 35 minutes: 1.6 units
  python3 -c "import sys; sys.exit(0 if ${last:-0}+1.6 <= $max else 1)" || { say "LIMIT: $last units used, no new run"; end=limit; break; }
  for k in $(seq 40); do alive && break; [ $k = 1 ] && say "ALERT server does not answer"; sleep 15; done
  alive || { say "ALERT server gone for 10 minutes: stop"; end=server; break; }
  for try in 1 2; do
    t0=$SECONDS; bash $T/go.sh $out run --harness $h --task $t > $T/logs/$h-$t.$try.log 2>&1 < /dev/null
    if grep -qE '^FINISHED|^done before' $T/logs/$h-$t.$try.log; then say "RUN $h $t $((SECONDS-t0)) s, units ${last:-?}"; miss=0; break; fi
    say "MISS $h $t try $try after $((SECONDS-t0)) s"; miss=$((miss+1)); [ $try = 2 ] && rmdir $C/$h-$t
  done
  [ $miss -ge 6 ] && { say "ALERT three runs in a row gave nothing: stop"; end=broken; break; }
done < $S/plan_$n.txt
say "drive end: $end"
[ "$end" = broken ] && exit 7
flock -u 7; flock -n -x 7 || { say "another lane still plays: it stops the runtime"; exit 0; }
colab stop -s $n || colab stop -s $n; sleep 5
if timeout 60 colab sessions | grep -q $n; then say "ALERT $n STILL LISTED"; exit 8; fi
python3 ops/colab/reg.py $n status=stopped teardown_by=agent_stop > /dev/null; say "runtime stopped, units used $(units)"
