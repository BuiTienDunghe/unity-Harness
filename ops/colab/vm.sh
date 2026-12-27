#!/usr/bin/env bash
# Runs a shell command on the VM; tries again when the kernel link drops. Only for commands that may run twice. usage: vm.sh NAME 'COMMAND' [SECONDS]
export PATH=$HOME/.local/bin:$PATH; c=$(printf %s "$2" | base64 -w0); s=${3:-25}
for t in 1 2 3 4 5; do
  o=$(echo "import subprocess,base64; r=subprocess.run(['bash','-c',base64.b64decode('$c').decode()],capture_output=True,text=True); print(r.stdout+r.stderr+'\n@@END')" | timeout $((s+15)) colab exec -s "$1" --timeout "$s" 2>&1)
  grep -q '^@@END' <<< "$o" && { sed '/^@@END/,$d' <<< "$o"; exit 0; }
  sleep 2
done; echo "vm.sh: no answer after 5 tries: $(tail -1 <<< "$o" | cut -c1-150)"; exit 1
