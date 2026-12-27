#!/usr/bin/env bash
# Runs the two independent multi-fault tasks (mf-ca-7, mf-rr-10) with LFM3 1.7B in local Unity.
# usage: bash ops/gemini/run_multi_fault.sh v8-mf10 [mf-ca-7 mf-rr-10]
name=$1; shift || true; R=/mnt/c/Users/vha72/uw/runs/$name
[[ "$name" =~ ^v8-[a-z0-9-]+$ ]] || { echo "usage: run_multi_fault.sh v8-NAME [TASK...]"; exit 2; }
[ -e "$R" ] && { echo "$R exists: choose another name"; exit 2; }
curl -s -m 5 http://127.0.0.1:11555/api/tags | grep -q lfm3-1.7b-q8-128k || { echo "model server is not running"; exit 3; }
cd /mnt/c || exit 1
busy=$(powershell.exe -NoProfile -Command "Get-CimInstance Win32_Process -Filter \"Name='Unity.exe'\" | % { \$_.ProcessId }" < /dev/null | tr -d '\r')
[ -n "$busy" ] && { echo "Unity is in use (process $busy): wait"; exit 4; }
args=(); for t in "$@"; do args+=(--task "$t"); done
echo "start $(date +%T)"
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "
\$env:PYTHONUTF8='1'; \$env:PYTHONDONTWRITEBYTECODE='1'; \$env:HF_HUB_OFFLINE='1'; \$env:OPENAI_API_KEY='ollama'
\$env:NO_PROXY='localhost,127.0.0.1,::1'; \$env:no_proxy=\$env:NO_PROXY
\$env:FROGNANO_UNITY_WORKSPACES='C:\Users\vha72\uw'; \$env:FROGNANO_CACHE_DIR='C:\Users\vha72\uw\cache'
\$env:FROGNANO_GPU_TEMP_PAUSE_C='86'
\$env:Path = (Split-Path (Get-ChildItem \"\$env:LOCALAPPDATA\Microsoft\WinGet\Packages\astral-sh.uv*\uvx.exe\" | Select-Object -First 1).FullName) + ';' + \$env:Path
\$r='\\\\wsl.localhost\\Ubuntu\\home\\vha72'
& C:\Users\vha72\uw\venv\Scripts\python.exe -u \"\$r\projects\unity-Harness\ops\gemini\run_multi_fault.py\" --config \"\$r\projects\unity-Harness\configs\v8-multi-place.yaml\" --out \"C:\\Users\\vha72\\uw\\runs\\$name\" --model lfm3-1.7b-q8-128k --base-url http://127.0.0.1:11555/v1 --tokenizer \"\$r\lfm3-probe\tok\" ${args[*]} 2>&1
exit \$LASTEXITCODE
" < /dev/null 2>&1 | tr -d '\r'
echo "end $(date +%T)"
