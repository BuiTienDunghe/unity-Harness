#!/usr/bin/env bash
# Nanbeige4.3-3B Q4 with its draft model Dflash2, OpenAI API on 127.0.0.1:PORT. usage: serve_dflash.sh [PORT] [CTX] [test]
# Thinking comes back in reasoning_content (the harness reads it there), not inside the answer.
P=${1:-11434}; C=${2:-131072}; L=/usr/local/lib/ollama
M=$(ls -S /root/.ollama/models/blobs/sha256-* | head -1); D=/content/dflash2.gguf
[ -s $D ] || curl -sL -o $D https://huggingface.co/Nanbeige/Nanbeige4.3-3B-Dflash2-GGUF/resolve/main/Nanbeige4.3-3B-Dflash2-Q4_K_M.gguf
G="-ngl 99 -ngld 99"; export LD_LIBRARY_PATH=$L:$L/cuda_v13:/usr/lib64-nvidia GGML_BACKEND_PATH=$L/cuda_v13/libggml-cuda.so
[ "$3" = test ] && { G="-ngl 0 -ngld 0 -t 4"; export CUDA_VISIBLE_DEVICES=; unset GGML_BACKEND_PATH; }
exec $L/llama-server --model $M --alias nanbeige4.3-3b-q4-128k --host 127.0.0.1 --port $P --offline --no-webui -c $C -np 1 -b 2048 -ub 2048 -fa on -ctk q8_0 -ctv q8_0 $G \
  -md $D --spec-type draft-dflash2 --spec-draft-n-max 7 --jinja --reasoning-format deepseek --temp 0.6 --top-k 20 --top-p 0.95 --min-p 0
