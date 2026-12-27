#!/usr/bin/env bash
# Runs Nanbeige4.3-3B Q4_K_M with the draft model Dflash2 on Colab L4 (127.0.0.1:11556) with latest v8 harness:
#   1) 2 independent multi-fault tasks (mf-ca-7, mf-rr-10) -> C:\Users\vha72\uw\runs\nanbeige-v8-df-mf10
#   2) All 8 multi-place dev tasks (mp-dev-01..08)          -> C:\Users\vha72\uw\runs\nanbeige-v8-df-mp8
set -u
curl -s -m 15 http://127.0.0.1:11556/v1/models | grep -q nanbeige4.3-3b-q4-128k || { echo "L4 Nanbeige server not ready"; exit 3; }
cd /mnt/c || exit 1
busy=$(powershell.exe -NoProfile -Command "Get-CimInstance Win32_Process -Filter \"Name='Unity.exe'\" | % { \$_.ProcessId }" < /dev/null | tr -d '\r')
[ -n "$busy" ] && { echo "Unity is in use (process $busy)"; exit 4; }

echo "=== START BATCH 1: mf-ca-7 + mf-rr-10 ($(date +%T)) ==="
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "
\$env:PYTHONUTF8='1'; \$env:PYTHONDONTWRITEBYTECODE='1'; \$env:HF_HUB_OFFLINE='1'; \$env:OPENAI_API_KEY='ollama'
\$env:NO_PROXY='localhost,127.0.0.1,::1'; \$env:no_proxy=\$env:NO_PROXY
\$env:FROGNANO_UNITY_WORKSPACES='C:\Users\vha72\uw'; \$env:FROGNANO_CACHE_DIR='C:\Users\vha72\uw\cache'
\$env:FROGNANO_GPU_TEMP_PAUSE_C='86'
\$env:Path = (Split-Path (Get-ChildItem \"\$env:LOCALAPPDATA\Microsoft\WinGet\Packages\astral-sh.uv*\uvx.exe\" | Select-Object -First 1).FullName) + ';' + \$env:Path
\$r='\\\\wsl.localhost\\Ubuntu\\home\\vha72'
& C:\Users\vha72\uw\venv\Scripts\python.exe -u \"\$r\projects\unity-Harness\ops\gemini\run_multi_fault.py\" --config \"\$r\projects\unity-Harness\configs\v8-multi-place.yaml\" --out 'C:\Users\vha72\uw\runs\nanbeige-v8-df-mf10' --model nanbeige4.3-3b-q4-128k --base-url http://127.0.0.1:11556/v1 --tokenizer \"\$r\lfm3-probe\tok-nanbeige\" 2>&1
exit \$LASTEXITCODE
" < /dev/null 2>&1 | tr -d '\r'
echo "=== END BATCH 1 ($(date +%T)) ==="

echo "=== START BATCH 2: mp-dev-01..08 ($(date +%T)) ==="
powershell.exe -NoProfile -ExecutionPolicy Bypass -File 'C:\Users\vha72\uw\nanbeige.ps1' --out 'C:\Users\vha72\uw\runs\nanbeige-v8-df-mp8' --all < /dev/null 2>&1 | tr -d '\r'
echo "=== END BATCH 2 ($(date +%T)) ==="
