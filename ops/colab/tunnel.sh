#!/usr/bin/env bash
# Forward tunnel PC 127.0.0.1:PORT -> VM 127.0.0.1:11434 through the CLI's ProxyCommand bridge; reconnects until killed.
# usage: tunnel.sh NAME [PORT] [VM_PORT]
n=$1; p=${2:-11556}; export PATH=$HOME/.local/bin:$PATH
while true; do
  echo "tunnel up $(date +%T)"
  ssh -N -L 127.0.0.1:$p:127.0.0.1:${3:-11434} -o ExitOnForwardFailure=yes -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null \
    -o ServerAliveInterval=20 -o ServerAliveCountMax=4 -o ProxyCommand="colab ssh --proxy-mode --force -s $n" root@$n < /dev/null
  echo "tunnel down rc=$? $(date +%T)"; sleep 3
done
