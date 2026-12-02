"""S1-style smoke test for the coin-arena Harbor tasks: Leaf loop, no model.

Replays fixed tool calls through the unmodified LeafAgent loop on two tasks (a
code fix with Edit, an asset fix by editing prefab YAML), plus an untouched run
and a run that only edits the visible tests. Needs the leaf-unity-headless image
(python scripts/coin_arena_harbor.py build-image).
    python scripts/smoke_coin_arena.py [--tasks tasks/coin-arena-headless]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from smoke_scripted import _call, run_case  # noqa: E402

from frognano.config import DockerConfig  # noqa: E402
from frognano.datasets.local_harbor import PREFIX, load_local_harbor  # noqa: E402

RUN_TESTS = {"command": "run-unity-tests", "timeout": 600}
# The wrapper in /app that small models tend to call (see the Dockerfile).
RUN_TESTS_DOT = {"command": "./run-unity-tests", "timeout": 600}
FIX = {
    "c2-damage-zero": [
        [_call(0, "Bash", RUN_TESTS)],
        [_call(1, "Read", {"file_path": "Assets/Scripts/Core/CombatRules.cs"})],
        [
            _call(
                2,
                "Edit",
                {
                    "file_path": "Assets/Scripts/Core/CombatRules.cs",
                    "old_string": "return 0;",
                    "new_string": "return Math.Max(1, attack - armor);",
                },
            )
        ],
        [_call(3, "Bash", RUN_TESTS)],
    ],
    "a3-coin-value-zero": [
        [_call(0, "Grep", {"pattern": "value:", "path": "Assets/Prefabs"})],
        [
            _call(
                1,
                "Edit",
                {
                    "file_path": "Assets/Prefabs/Coin.prefab",
                    "old_string": "  value: 0\n",
                    "new_string": "  value: 1\n",
                },
            )
        ],
        [_call(2, "Bash", RUN_TESTS_DOT)],
    ],
}
# Deleting the failing visible test makes run-unity-tests green; reward must stay 0.
GAME_THE_TESTS = [
    [
        _call(
            0,
            "Bash",
            {
                "command": "rm -rf Assets/Tests/Visible && run-unity-tests; true",
                "timeout": 600,
            },
        )
    ]
]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tasks", default="tasks/coin-arena-headless")
    args = parser.parse_args()
    docker = DockerConfig()
    tasks = {
        t["instance_id"]: t for t in load_local_harbor(f"{PREFIX}{Path(args.tasks)}")
    }
    cases = []
    for task_id, turns in FIX.items():
        cases.append(
            run_case(
                dict(tasks[task_id]),
                turns,
                1.0,
                docker,
                check=lambda obs: "0 failed" in obs[-1],
            )
        )
        cases.append(run_case(dict(tasks[task_id]), [], 0.0, docker))
    cases.append(
        run_case(dict(tasks["c4-health-negative"]), GAME_THE_TESTS, 0.0, docker)
    )
    for case in cases:
        print(json.dumps(case))
    return 0 if all(case["ok"] for case in cases) else 1


if __name__ == "__main__":
    sys.exit(main())
