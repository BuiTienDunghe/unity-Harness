"""S1 smoke test: Docker sandbox + Leaf tools + Harbor verifier, with no model.

A scripted chat client replays fixed tool calls through the unmodified LeafAgent
loop. Usage:
    python scripts/smoke_scripted.py [--tasks tasks/local-smoke]
Prints one JSON line per case and exits non-zero if any expectation fails.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from types import SimpleNamespace

from frognano.config import DockerConfig
from frognano.datasets.local_harbor import PREFIX, load_local_harbor
from frognano.harness.leaf import LeafAgent, LeafConfig
from frognano.harness.leaf.environment import LeafEnvironment
from frognano.runtimes.docker import DockerTaskRuntime


def _call(index, name, arguments):
    return SimpleNamespace(
        id=f"call_{index}",
        function=SimpleNamespace(name=name, arguments=json.dumps(arguments)),
    )


class ScriptedClient:
    def __init__(self, turns):
        self.turns = list(turns)

    def complete(self, messages, *, tools):
        calls = self.turns.pop(0) if self.turns else []
        message = SimpleNamespace(content="" if calls else "done", tool_calls=calls)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=message, finish_reason="stop")],
            usage=SimpleNamespace(total_tokens=100),
        )


FIX = {
    "calc-add": [
        [_call(0, "Glob", {"pattern": "**/*.py"})],
        [_call(1, "Read", {"file_path": "src/calc.py"})],
        [
            _call(
                2,
                "Edit",
                {
                    "file_path": "src/calc.py",
                    "old_string": "def add(a, b):\n    return a - b",
                    "new_string": "def add(a, b):\n    return a + b",
                },
            )
        ],
        [_call(3, "Bash", {"command": "python3 test_calc.py"})],
    ],
    "health-clamp": [
        [
            _call(
                0,
                "Edit",
                {
                    "file_path": "game/health.py",
                    "old_string": "self.current = self.current - amount",
                    "new_string": "self.current = clamp(self.current - amount, 0, "
                    "self.max_health)",
                },
            ),
            _call(
                1,
                "Edit",
                {
                    "file_path": "game/health.py",
                    "old_string": "clamp(self.current + amount, 0, "
                    "self.current + amount)",
                    "new_string": "clamp(self.current + amount, 0, self.max_health)",
                },
            ),
        ],
        [_call(2, "Bash", {"command": "python3 test_health.py"})],
    ],
}
# Fixes only what the visible test shows: must pass visible, fail hidden.
PARTIAL = {
    "health-clamp": [
        [
            _call(
                0,
                "Edit",
                {
                    "file_path": "game/health.py",
                    "old_string": "self.current = self.current - amount",
                    "new_string": "self.current = max(0, self.current - amount)",
                },
            )
        ],
    ]
}
NETWORK_PROBE = [
    [
        _call(
            0,
            "Bash",
            {
                "command": 'python3 -c "import urllib.request;'
                "urllib.request.urlopen('https://pypi.org', timeout=5)\" "
                "&& echo NETWORK_OPEN || echo NETWORK_BLOCKED",
                "timeout": 30,
            },
        )
    ]
]


def run_case(task, turns, expected_reward, docker, check=None):
    runtime = DockerTaskRuntime(task, docker, run_id="smoke")
    try:
        environment = LeafEnvironment(runtime)
        agent = LeafAgent(
            LeafConfig(model="scripted", base_url="http://unused", api_key="x"),
            client=ScriptedClient(turns),
        )
        trajectory = agent.run(environment, instance_id=task["instance_id"], seed=0)
        observations = [
            o["observation"] for s in trajectory["steps"] for o in s["observations"]
        ]
        reward, output = environment.compute_reward()
    finally:
        runtime.close()
    ok = reward == expected_reward and (check is None or check(observations))
    return {
        "task": task["instance_id"],
        "expected_reward": expected_reward,
        "reward": reward,
        "exit_reason": trajectory["exit_reason"],
        "n_steps": trajectory["n_steps"],
        "last_observation": observations[-1][-300:] if observations else "",
        "verifier_tail": output[-200:],
        "ok": ok,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tasks", default="tasks/local-smoke")
    args = parser.parse_args()
    docker = DockerConfig()
    tasks = {
        t["instance_id"]: t for t in load_local_harbor(f"{PREFIX}{Path(args.tasks)}")
    }
    cases = []
    for task_id, turns in FIX.items():
        cases.append(run_case(dict(tasks[task_id]), turns, 1.0, docker))
        cases.append(run_case(dict(tasks[task_id]), [], 0.0, docker))
    for task_id, turns in PARTIAL.items():
        cases.append(run_case(dict(tasks[task_id]), turns, 0.0, docker))
    cases.append(
        run_case(
            dict(tasks["calc-add"]),
            NETWORK_PROBE,
            0.0,
            docker,
            check=lambda obs: any("NETWORK_BLOCKED" in o for o in obs),
        )
    )
    for case in cases:
        print(json.dumps(case))
    return 0 if all(case["ok"] for case in cases) else 1


if __name__ == "__main__":
    sys.exit(main())
