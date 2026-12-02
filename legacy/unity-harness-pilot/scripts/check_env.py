"""Check what this machine can run: Python deps, dotnet, Unity Editor, GPU, model server.

  python scripts/check_env.py [--base-url http://localhost:11434/v1] [--model qwen3.5:4b]
"""
import argparse
import json
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ap = argparse.ArgumentParser()
ap.add_argument("--base-url", default="http://localhost:11434/v1")
ap.add_argument("--model", default="qwen3.5:4b")
a = ap.parse_args()


def run(cmd):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        return (p.stdout + p.stderr).strip()
    except Exception as e:  # noqa: BLE001
        return f"ERR {e}"


print("python", sys.version.split()[0])
try:
    import yaml  # noqa: F401
    print("pyyaml ok")
except ImportError:
    print("pyyaml MISSING  -> pip install -r requirements.txt")
print("dotnet", run(["dotnet", "--version"]) if shutil.which("dotnet") else "MISSING (needed only for the headless backend)")
from harness.backends.unity import find_unity  # noqa: E402
u = find_unity()
print("unity", u or "NOT FOUND (set UNITY_EDITOR_PATH)")
print("gpu", run(["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader"])
      if shutil.which("nvidia-smi") else "nvidia-smi not found")
print("ollama", run(["ollama", "list"]) if shutil.which("ollama") else "ollama CLI not found")
try:
    with urllib.request.urlopen(a.base_url.rstrip("/") + "/models", timeout=5) as r:
        models = [m["id"] for m in json.loads(r.read()).get("data", [])]
    print("model server", a.base_url, "models:", models)
    print("requested model available:", a.model in models)
except Exception as e:  # noqa: BLE001
    print("model server", a.base_url, "UNREACHABLE:", e)
