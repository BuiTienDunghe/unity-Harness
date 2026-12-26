"""v8 on a real Unity Editor, container and grader, with a scripted model (docs/harness-v8-plan.md).

    python scripts/smoke_v8.py --out DIR

mp-dev-02 has two places. The script repairs one, looks around, breaks the compile once and mends it, makes a wrong
change, repairs the other place, and looks around. Expected: the first half is set aside, combined with the second,
every visible test passes, the task ends, and the hidden tests agree. Prints one JSON line; exit code 1 if not.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
import multi_place_dev as dev  # noqa: E402
import run_multi_place as rmp  # noqa: E402

from frognano import runner  # noqa: E402
from frognano.config import load_config  # noqa: E402
from frognano.harness.leaf import LeafAgent  # noqa: E402

SPIKE = "/app/Assets/Scripts/RedRunner/Enemies/Spike.cs"
EYE = "/app/Assets/Scripts/RedRunner/Enemies/Eye.cs"
LOOK = ("Search", {"query": "OnCollisionEnter2D"})


def turns() -> list[list[tuple[str, dict]]]:
    kill = "AudioManager.Singleton.PlaySpikeSound (transform.position);"
    fixed = "target.Die (true);\n\t\t\t" + kill
    ready = {"file_path": "/app/Assets/Prefabs/Blocks/Middle.prefab"}
    return [
        [("read_file", {"path": SPIKE})],
        [("Edit", {"file_path": SPIKE, "old_string": kill, "new_string": fixed})],
        [LOOK],
        [LOOK],
        [("Edit", {"file_path": EYE, "old_string": "float speed = m_Speed;", "new_string": "float speed = m_Sped;"})],
        [("Edit", {"file_path": EYE, "old_string": "float speed = m_Sped;", "new_string": "float speed = m_Speed * 2f;"})],
        [("Bash", {"command": "cd /app && run_tests --mode PlayMode"})],
        [("Edit", {**ready, "ready": True})],  # the ready Edit of the first message
        [LOOK],
        [LOOK],
        [("run_tests", {})],
    ]


class Script:
    """Says the next line of the script; thinks for `pause` seconds first."""

    def __init__(self, pause: float) -> None:
        self.turns, self.pause = turns(), pause
        self.llm_sec = self.queue_wait_sec = self.thermal_wait_sec = 0.0
        self.stop_when, self.log = None, []

    def complete(self, messages, *, tools, plan=None):
        until = time.monotonic() + self.pause
        while time.monotonic() < until and not (self.stop_when and self.stop_when()):
            time.sleep(0.2)
        self.log.append(str(messages[-1]["content"]))
        calls = []
        for name, arguments in self.turns.pop(0) if self.turns else []:
            if arguments.pop("ready", False):
                text = messages[1]["content"]
                at = text.index('Edit {"file_path": "Assets/Prefabs/Blocks/Middle.prefab"')
                arguments, _ = json.JSONDecoder().raw_decode(text[at + 5 :])
            calls.append(SimpleNamespace(id=f"c{len(self.log)}", function=SimpleNamespace(name=name, arguments=json.dumps(arguments))))
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="" if calls else "done", tool_calls=calls or None), finish_reason="stop")],
            usage=SimpleNamespace(total_tokens=100),
        )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--pause", type=float, default=30.0)
    args = ap.parse_args()
    base = load_config(rmp.mp.REPO / "configs" / "v8-multi-place.yaml")
    options = argparse.Namespace(
        model="scripted", base_url="http://unused/v1", tokenizer="", split="dev", out=args.out, seed=42, no_grade=False
    )
    config = replace(rmp.config_for(base, options, "redrunner", ["mp-dev-02"]), max_attempts=1, resume=False)
    config = replace(config, unity=replace(config.unity, v8_rounds=1))
    assert "mp-dev-02" in dev.TRIAL
    scripts: list[Script] = []

    def create(_config, leaf_config):
        scripts.append(Script(args.pause))
        return LeafAgent(leaf_config, client=scripts[-1])

    runner._create_agent = create
    summary = runner.run_evaluation(config)
    folder = Path(args.out) / "redrunner" / "trajectories" / "mp-dev-02"
    done = json.loads((folder / "trajectory_seed-0.json").read_text(encoding="utf-8"))
    v8 = done["leaf_extension"]["v8"]
    ok = done["reward"] == 1.0 and v8["combined"] == 1 and v8["compile_errors"] == 1 and v8["green_sec"] is not None
    print(json.dumps({"ok": ok, "reward": done["reward"], "steps": done["n_steps"], "v8": v8, "timings": done["timings"], "summary": summary}, default=str))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
