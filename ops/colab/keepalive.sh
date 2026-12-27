#!/usr/bin/env bash
# Kernel call every 5 min so Colab does not reclaim the VM; ends when the runtime is gone. usage: keepalive.sh NAME
n=$1; export PATH=$HOME/.local/bin:$PATH
while true; do
  if echo 'print("ka")' | timeout 60 colab exec -s "$n" 2>&1 | grep -q '^ka'; then echo "ok $(date +%T)"; else echo "FAILED $(date +%T)"; colab sessions 2>/dev/null | grep -q "$n" || { echo "runtime gone"; exit; }; fi
  sleep 300
done
