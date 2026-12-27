import subprocess
s = open("/content/serve.log").read().replace("\r", "\n").splitlines()
print("\n".join([l for l in s if l.strip()][-14:]))
print(subprocess.run("nvidia-smi --query-gpu=memory.used,utilization.gpu --format=csv,noheader; free -m | sed -n 2p; tail -2 /content/ollama.log | cut -c1-200", shell=True, capture_output=True, text=True).stdout)
