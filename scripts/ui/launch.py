"""Play one task for the run viewer. scripts/ui/jobs.py starts it with the Python of the harness.

    python scripts/ui/launch.py <runs>/<batch>/job.json

job.json says what to play. state.json, written here about once a second, says how it goes: the
viewer reads it to know that the run is alive. A file named `stop` in the same folder ends the run
between two pieces of the model's text; the harness then closes Unity and the container itself.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
GPU_PAUSE_C = "86"


def prepare_environment(home: Path, minutes: int | None) -> None:
    """What the start scripts of this machine set (uw/v8.ps1). `home`: the folder that holds runs/."""
    ours = {
        "OPENAI_API_KEY": "ollama",
        "HF_HUB_OFFLINE": "1",
        "NO_PROXY": "localhost,127.0.0.1,::1",
        "no_proxy": "localhost,127.0.0.1,::1",
        "FROGNANO_UNITY_WORKSPACES": str(home),
        "FROGNANO_CACHE_DIR": str(home / "cache"),
        "FROGNANO_GPU_TEMP_PAUSE_C": GPU_PAUSE_C,
    }
    os.environ.update(ours)
    if minutes:
        os.environ["FROGNANO_MAX_TOTAL_TIME_SEC"] = str(minutes * 60)
    packages = Path(os.environ.get("LOCALAPPDATA") or "") / "Microsoft/WinGet/Packages"
    uvx = next(iter(packages.glob("astral-sh.uv*/uvx.exe")), None)
    if uvx is not None:  # the MCP server of the Unity Editor is started with uvx
        os.environ["PATH"] = f"{uvx.parent}{os.pathsep}{os.environ.get('PATH', '')}"


class State:
    """state.json: written whole each time, so a reader never sees half of it."""

    def __init__(self, folder: Path) -> None:
        self.path = folder / "state.json"
        self.now: dict[str, Any] = {"state": "running", "pid": os.getpid(), "beat": 0, "error": ""}
        self._lock = threading.Lock()

    def write(self, **changes: Any) -> None:
        with self._lock:
            self.now.update(changes)
            self.now["beat"] += 1
            stage = self.path.with_name(".state.json.tmp")
            for _ in range(5):
                try:
                    stage.write_text(json.dumps(self.now, ensure_ascii=False), encoding="utf-8")
                    os.replace(stage, self.path)
                    return
                except OSError:  # Windows: a reader has the file open
                    time.sleep(0.05)


def watch(state: State, stop: threading.Event, over: threading.Event) -> None:
    wanted = state.path.with_name("stop")
    while not over.wait(1.0):
        if wanted.exists():
            stop.set()
        state.write()


def config_for(job: dict[str, Any], out: Path) -> Any:
    sys.path[:0] = [str(REPO), str(REPO / "scripts")]
    import run_multi_place

    from frognano.config import load_config

    args = argparse.Namespace(
        model=job["model"], base_url=job["base_url"], tokenizer=job["tokenizer"], out=str(out),
        seed=42, split="dev", no_grade=not job["graded"],
    )  # fmt: skip
    base = load_config(str(REPO / "configs" / "v8-multi-place.yaml"))
    config = run_multi_place.config_for(base, args, job["game"], [job["task"]])
    unity = config.unity
    if not job["graded"]:  # no test measures the wish: hand in what the model made
        unity = replace(unity, v8_off=(*unity.v8_off, "best"))
    return replace(config, dataset=f"local:{job['dataset']}", unity=unity)


def last_error(out: Path) -> str:
    try:
        rows = (out / "results.jsonl").read_text(encoding="utf-8").splitlines()
        row = json.loads(rows[-1])
    except (OSError, ValueError, IndexError):
        return ""
    if row.get("status") == "completed" or row.get("exit_reason") == "cancelled":
        return ""
    return str(row.get("error") or row.get("exit_reason") or "")


def main() -> int:
    folder = Path(sys.argv[1]).parent
    job = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    state, stop, over = State(folder), threading.Event(), threading.Event()
    state.write()
    threading.Thread(target=watch, args=(state, stop, over), daemon=True).start()
    error = ""
    try:
        prepare_environment(folder.parents[1], job.get("minutes"))
        config = config_for(job, folder)
        from frognano.runner import run_evaluation

        print(json.dumps(run_evaluation(config, stop_event=stop), default=str), flush=True)
        error = last_error(folder / job["game"])
    except BaseException as exc:  # noqa: BLE001 - the page shows it
        error = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        over.set()
        state.write(state="failed" if error else "done", error=error[:2000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
