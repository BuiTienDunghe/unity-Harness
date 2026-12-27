#!/usr/bin/env bash
# Plays practice tasks with LFM3 1.7B in local Unity, one after the other. At most 30 minutes of model time per task.
# usage: bash ops/gemini/run_lfm3.sh NAME mp-dev-02 [mp-dev-04 ...]    results: C:\Users\vha72\uw\runs\NAME
name=$1; shift; R=/mnt/c/Users/vha72/uw/runs/$name
[[ "$name" =~ ^v8-[a-z0-9-]+$ && $# -gt 0 ]] || { echo "usage: run_lfm3.sh v8-NAME TASK..."; exit 2; }
for t in "$@"; do [[ "$t" =~ ^mp-dev-0[1-8]$ ]] || { echo "not a practice task: $t"; exit 2; }; done
[ -e "$R" ] && { echo "$R exists: choose another name"; exit 2; }
curl -s -m 5 http://127.0.0.1:11555/api/tags | grep -q lfm3-1.7b-q8-128k || { echo "model server is not running: see the guide, section 4"; exit 3; }
cd /mnt/c || exit 1
busy=$(powershell.exe -NoProfile -Command "Get-CimInstance Win32_Process -Filter \"Name='Unity.exe'\" | % { \$_.ProcessId }" < /dev/null | tr -d '\r')
[ -n "$busy" ] && { echo "Unity is in use (process $busy): wait"; exit 4; }
args=(); for t in "$@"; do args+=(--task "$t"); done
echo "start $(date +%T)"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File 'C:\Users\vha72\uw\v8.ps1' --out "C:\\Users\\vha72\\uw\\runs\\$name" "${args[@]}" < /dev/null 2>&1 | tr -d '\r'
echo "end $(date +%T)"
