#!/usr/bin/env bash
# On the VM: Ollama (pinned to the PC's version) + Nanbeige4.3-3B Q4_K_M, listening on 127.0.0.1 only.
# usage: serve.sh NUM_CTX   (131072 on L4; small on a CPU test VM)
set -euo pipefail
ctx=$1; T=nanbeige4.3-3b-q4-128k; SRC=nanbeige/Nanbeige4.3-3B:q4_k_m
export OLLAMA_HOST=127.0.0.1:11434 OLLAMA_FLASH_ATTENTION=1 OLLAMA_KV_CACHE_TYPE=q8_0 OLLAMA_NUM_PARALLEL=1 OLLAMA_MAX_LOADED_MODELS=1 OLLAMA_KEEP_ALIVE=24h
if ! command -v ollama >/dev/null; then
  command -v zstd >/dev/null || { apt-get -qq update >/dev/null; apt-get -qq install -y zstd >/dev/null; }
  curl -fsSL https://ollama.com/install.sh | OLLAMA_VERSION=0.40.19 sh 2>&1 | tail -3
fi
ollama --version 2>&1 | tail -1
curl -s -m 3 http://$OLLAMA_HOST/api/version || { setsid nohup ollama serve > /content/ollama.log 2>&1 < /dev/null & }
for i in $(seq 30); do curl -s -m 2 http://$OLLAMA_HOST/api/version && break; sleep 1; done; echo
ollama pull $SRC 2>&1 | tail -1
printf 'FROM %s\nPARAMETER num_ctx %s\nPARAMETER num_gpu 99\nPARAMETER temperature 0.6\nPARAMETER top_p 0.95\nPARAMETER top_k 20\nPARAMETER min_p 0\nPARAMETER repeat_penalty 1\nPARAMETER presence_penalty 0\n' "$SRC" "$ctx" > /content/Modelfile
ollama create $T -f /content/Modelfile 2>&1 | tail -1
ollama list; ollama show $T | head -40
nvidia-smi --query-gpu=name,memory.total --format=csv,noheader 2>/dev/null || echo "no GPU"
echo SERVE_READY
