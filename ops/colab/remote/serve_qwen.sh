#!/usr/bin/env bash
# On the VM: Qwen3.5-4B exactly as the main PC serves it (scripts/colab/ollama_remote.ipynb), and its draft model DFlash2.
# usage: serve_qwen.sh setup [NUM_CTX]        install Ollama 0.40.19, pull the model, make the tag, fetch the draft, start the relay
#        serve_qwen.sh ollama LANES [CTX]     serve with Ollama, LANES requests at once
#        serve_qwen.sh dflash LANES [CTX]     serve with the llama-server that comes with Ollama, plus the draft model
# The model answers on 127.0.0.1:11434 in both modes; the relay (relay.py) stands in front of it on 11436.
set -uo pipefail
T=qwen3.5-4b-128k-fn; L=/usr/local/lib/ollama; ctx=${3:-131072}
export OLLAMA_HOST=127.0.0.1:11434 OLLAMA_FLASH_ATTENTION=1 OLLAMA_KV_CACHE_TYPE=q8_0 OLLAMA_MAX_LOADED_MODELS=1 OLLAMA_KEEP_ALIVE=24h OLLAMA_NUM_PARALLEL=${2:-1}
HF=https://huggingface.co; DR=$HF/oneiron-dev/Qwen3.5-4B-DFlash2-GGUF/resolve/5253639948c42e6aeae90ed58914635125b26ff4/qwen3.5-4b-dflash2-Q4_K_M-d2t98k-Q4_0.gguf
up(){ for i in $(seq 120); do curl -s -m 2 http://127.0.0.1:11434/v1/models | grep -q '"data"' && return 0; sleep 1; done; return 1; }
off(){ pkill -x ollama; pkill -f '[l]lama-server'; for i in $(seq 30); do curl -s -m 1 http://127.0.0.1:11434/ > /dev/null || break; sleep 0.5; done; sleep 2; }
case $1 in
setup)
  ctx=${2:-131072}; export OLLAMA_NUM_PARALLEL=1
  command -v zstd > /dev/null || { apt-get -qq update > /dev/null; apt-get -qq install -y zstd > /dev/null; }
  command -v ollama > /dev/null || curl -fsSL https://ollama.com/install.sh | OLLAMA_VERSION=0.40.19 sh 2>&1 | tail -2
  setsid nohup ollama serve > /content/ollama.log 2>&1 < /dev/null &
  curl -sL -o /content/dflash2.gguf $DR & curl -sL -o /content/qwen.jinja $HF/Qwen/Qwen3.5-4B/resolve/851bf6e806efd8d0a36b00ddf55e13ccb7b8cd0a/chat_template.jinja &
  up; ollama pull qwen3.5:4b 2>&1 | tail -1
  printf 'FROM qwen3.5:4b\nRENDERER qwen3.5\nPARSER qwen3.5\nPARAMETER presence_penalty 0\nPARAMETER repeat_penalty 1\nPARAMETER temperature 0.6\nPARAMETER top_k 20\nPARAMETER top_p 0.95\nPARAMETER min_p 0\nPARAMETER num_ctx %s\n' "$ctx" > /content/Modelfile
  ollama create $T -f /content/Modelfile 2>&1 | tail -1
  while pgrep -x curl > /dev/null; do sleep 1; done
  ollama --version; sha256sum "$(ls -S /root/.ollama/models/blobs/sha256-* /usr/share/ollama/.ollama/models/blobs/sha256-* 2> /dev/null | head -1)" | tee /content/model.sha; ls -la /content/dflash2.gguf /content/qwen.jinja
  pgrep -f '[r]elay.py 11436' > /dev/null || setsid nohup python3 /content/relay.py 11436 11434 > /content/relay.log 2>&1 < /dev/null &
  echo SETUP_DONE;;
ollama)
  off; sed -i "s/^PARAMETER num_ctx .*/PARAMETER num_ctx $ctx/" /content/Modelfile
  setsid nohup ollama serve > /content/ollama.log 2>&1 < /dev/null &
  up; ollama create $T -f /content/Modelfile 2>&1 | tail -1
  curl -s -m 300 http://127.0.0.1:11434/api/generate -d "{\"model\":\"$T\",\"prompt\":\"hi\",\"options\":{\"num_predict\":1}}" > /dev/null; ollama ps; echo SERVING ollama "$2";;
dflash)
  off; M=$(ls -S /root/.ollama/models/blobs/sha256-* /usr/share/ollama/.ollama/models/blobs/sha256-* 2> /dev/null | head -1)
  export LD_LIBRARY_PATH=$L:$L/cuda_v13:/usr/lib64-nvidia; G="-ngl 99 -ngld 99"
  if nvidia-smi > /dev/null 2>&1; then export GGML_BACKEND_PATH=$L/cuda_v13/libggml-cuda.so; else G="-ngl 0 -ngld 0"; fi
  setsid nohup $L/llama-server --model "$M" --alias $T --host 127.0.0.1 --port 11434 --offline --no-webui -c $((ctx * $2)) -np "$2" -b 2048 -ub 2048 -fa on -ctk q8_0 -ctv q8_0 $G \
    -md /content/dflash2.gguf --spec-type draft-dflash2 --spec-draft-n-max 7 --spec-draft-p-min 0 --jinja --chat-template-file /content/qwen.jinja --reasoning-format deepseek \
    --temp 0.6 --top-k 20 --top-p 0.95 --min-p 0 > /content/dflash.log 2>&1 < /dev/null &
  up && echo SERVING dflash "$2" || { tail -20 /content/dflash.log; echo FAILED dflash; };;
esac
nvidia-smi --query-gpu=name,memory.used,memory.total --format=csv,noheader 2> /dev/null || echo "no GPU"
