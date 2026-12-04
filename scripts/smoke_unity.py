"""Leaf-Unity smoke test: real Unity Editor + Docker sandbox + verifier, no model.

A scripted chat client replays fixed tool calls through the unmodified LeafAgent
loop with the Leaf-Unity extension on, the same way the runner wires it. Needs
Docker, the leaf-unity-headless image, a licensed Unity 2022.3 Editor and `uvx`.
Usage:
    python scripts/smoke_unity.py [--tasks tasks/coin-arena-headless]
        [--workspace-root DIR] [--library-seed DIR] [--only CASE ...]
Prints one JSON line per case and exits non-zero if any expectation fails.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

from frognano.config import EvalConfig, load_config
from frognano.datasets.local_harbor import PREFIX, load_local_harbor
from frognano.datasets.workspace import task_workspace
from frognano.harness.leaf import LeafAgent, LeafConfig
from frognano.harness.leaf_unity.extension import LeafExtension
from frognano.harness.leaf_unity.tools import UNITY_TOOL_NAMES
from frognano.runtimes.docker import DockerTaskRuntime

REPO = Path(__file__).resolve().parents[1]
# The headless test command must be gone in a Unity episode (and the verifier
# must still grade: the cases below expect reward 1 after a fix).
NO_HEADLESS_COMMAND = (
    "command -v run-unity-tests || echo NO-COMMAND-ON-PATH; "
    "ls /app/run-unity-tests 2>/dev/null || echo NO-WRAPPER-IN-APP; "
    "ls /usr/lib/leaf-unity/rut.pyz 2>/dev/null || echo NO-RUNNER-ZIPAPP"
)
CONFIG_TEST = "CoinArena.Tests.VisibleKeypointTests.ConfigLoadsFromScene"
# Console lines of the bridge and of the harness's Boot package; the first
# gave the host OS and the bridge port.
NOT_SHOWN = ("MCP-FOR-UNITY", "StdioBridgeHost", "[LeafUnityBoot]")


def _call(index, name, arguments):
    return SimpleNamespace(
        id=f"call_{index}",
        function=SimpleNamespace(name=name, arguments=json.dumps(arguments)),
    )


class ScriptedClient:
    def __init__(self, turns):
        self.turns = list(turns)
        self.tool_names: set[str] = set()

    def complete(self, messages, *, tools):
        self.tool_names = {tool["function"]["name"] for tool in tools}
        calls = self.turns.pop(0) if self.turns else []
        message = SimpleNamespace(content="" if calls else "done", tool_calls=calls)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=message, finish_reason="stop")],
            usage=SimpleNamespace(total_tokens=100),
        )


def _solution(tasks_dir: Path, task_id: str, relative: str) -> str:
    return (tasks_dir / task_id / "solution" / "files" / relative).read_text(
        encoding="utf-8"
    )


def _line(text: str, containing: str) -> str:
    return next(line for line in text.splitlines() if containing in line)


def cases(tasks_dir: Path):
    collision = "Assets/Scripts/Core/CollisionRules.cs"
    scene = "Assets/Scenes/Main.unity"
    return {
        # Asset faults, each repaired with one Editor call.
        "a1-prefab-tool": (
            "a1-player-missing-health",
            [
                [_call(0, "run_tests", {})],
                [
                    _call(
                        1,
                        "manage_prefabs",
                        {
                            "action": "get_info",
                            "prefab_path": "Assets/Prefabs/Player.prefab",
                        },
                    )
                ],
                [
                    _call(
                        2,
                        "manage_prefabs",
                        {
                            "action": "modify_contents",
                            "prefab_path": "Assets/Prefabs/Player.prefab",
                            "components_to_add": ["Health"],
                        },
                    )
                ],
                [_call(3, "run_tests", {})],
                [_call(4, "run_tests", {"mode": "PlayMode"})],
            ],
            1.0,
            [
                "1/8 passed",
                "MissingComponentException",
                # The throw; Release code optimization reported line 76.
                "/app/Assets/Scripts/AssetConfigLoader.cs:33",
                "CoinArena.PlayerController",
                "8/8 passed",
                "This project has no PlayMode tests.",
            ],
        ),
        "a1-noop": (
            "a1-player-missing-health",
            [
                [_call(0, "read_console", {})],
                [_call(1, "Bash", {"command": NO_HEADLESS_COMMAND})],
            ],
            0.0,
            ["NO-COMMAND-ON-PATH", "NO-WRAPPER-IN-APP", "NO-RUNNER-ZIPAPP"],
        ),
        "a2-scene-tool": (
            "a2-coin-prefab-unassigned",
            [
                [_call(0, "find_gameobjects", {"search_term": "GameManager"})],
                [
                    _call(
                        1,
                        "manage_components",
                        {
                            "action": "set_property",
                            "target": "GameManager",
                            "component_type": "GameManager",
                            "property": "coinPrefab",
                            "value": "Assets/Prefabs/Coin.prefab",
                        },
                    )
                ],
                [_call(2, "run_tests", {})],
            ],
            1.0,
            ['"coinPrefab":null', "Scene saved.", "8/8 passed"],
        ),
        # A scene edit the Editor rejects, then the same fix written as text.
        # The rejected call must not leave a modified scene in the Editor: it
        # used to be saved over the text edit before the next test run. (The
        # rejected value was /app/Assets/Prefabs/Coin.prefab until the toolbox
        # learned to map container paths; a path without the extension is
        # still rejected.)
        "a2-rejected-tool-then-text": (
            "a2-coin-prefab-unassigned",
            [
                [
                    _call(
                        0,
                        "manage_components",
                        {
                            "action": "set_property",
                            "target": "GameManager",
                            "component_type": "GameManager",
                            "property": "coinPrefab",
                            "value": "Assets/Prefabs/Coin",
                        },
                    )
                ],
                [
                    _call(
                        1,
                        "Edit",
                        {
                            "file_path": scene,
                            "old_string": "  coinPrefab: {fileID: 0}",
                            "new_string": _line(
                                _solution(
                                    tasks_dir, "a2-coin-prefab-unassigned", scene
                                ),
                                "coinPrefab:",
                            ),
                        },
                    )
                ],
                [_call(2, "run_tests", {})],
                [_call(3, "Bash", {"command": f"grep -n coinPrefab {scene}"})],
            ],
            1.0,
            [
                # With the server's reason on the next line.
                "ERROR: Some properties failed to set on 'GameManager'.\n- ",
                "8/8 passed",
                "guid: ",
            ],
        ),
        # The agent's own paths and test names, as models wrote them in the
        # leaf-unity-128k run: a bare method name as a test filter, then the
        # full name, then an asset reference given as a container path.
        "a2-container-paths": (
            "a2-coin-prefab-unassigned",
            [
                [_call(0, "run_tests", {"test_names": ["ConfigLoadsFromScene"]})],
                [_call(1, "run_tests", {"test_names": [CONFIG_TEST]})],
                [
                    _call(
                        2,
                        "manage_components",
                        {
                            "action": "set_property",
                            "target": "GameManager",
                            "component_type": "GameManager",
                            "property": "coinPrefab",
                            "value": "/app/Assets/Prefabs/Coin.prefab",
                        },
                    )
                ],
                [_call(3, "run_tests", {})],
                [_call(4, "read_console", {"types": ["log"]})],
            ],
            1.0,
            [
                "No EditMode test matched test_names",
                f"\n- {CONFIG_TEST}",
                "EditMode tests: 0/1 passed, 1 failed.",
                "/app/Assets/Scripts/AssetConfigLoader.cs:21",
                "Scene saved.",
                "8/8 passed",
            ],
        ),
        "a3-prefab-field": (
            "a3-coin-value-zero",
            [
                [
                    _call(
                        0,
                        "manage_prefabs",
                        {
                            "action": "modify_contents",
                            "prefab_path": "Assets/Prefabs/Coin.prefab",
                            "component_properties": {"Coin": {"value": 1}},
                        },
                    )
                ],
                [
                    _call(
                        1,
                        "unity_reflect",
                        {"action": "get_type", "class_name": "CoinArena.Coin"},
                    )
                ],
                [_call(2, "run_tests", {})],
            ],
            1.0,
            ["modified and saved", "CoinArena.Coin", "8/8 passed"],
        ),
        # Code fault fixed from the container; the Editor must see each edit.
        "c1-container-edit": (
            "c1-collision-inverted",
            [
                [_call(0, "run_tests", {})],
                [_call(1, "Bash", {"command": f"echo 'not C#' >> {collision}"})],
                [_call(2, "run_tests", {})],
                [_call(3, "validate_script", {"path": collision})],
                [
                    _call(
                        4,
                        "Write",
                        {
                            "file_path": collision,
                            "content": _solution(
                                tasks_dir, "c1-collision-inverted", collision
                            ),
                        },
                    )
                ],
                [_call(5, "run_tests", {})],
                [_call(6, "execute_code", {"code": 'System.IO.File.Delete("x");'})],
            ],
            1.0,
            [
                "failed",
                "Compile errors (tests not run)",
                "Compile errors:\nAssets/Scripts/Core/CollisionRules.cs(",
                "8/8 passed",
                "Unknown tool: execute_code",
            ],
        ),
    }


def _differs(kept: Path, original: Path) -> bool:
    for path in original.rglob("*"):
        if path.is_file():
            copy = kept / path.relative_to(original)
            if not copy.is_file() or copy.read_bytes() != path.read_bytes():
                return True
    return False


def run_case(name, task, turns, expected_reward, expect, config):
    started = time.time()
    extension = LeafExtension.open(config, task, f"smoke-{int(started) % 100000}")
    runtime = None
    try:
        runtime = DockerTaskRuntime(
            {**task, **extension.task_overrides()}, config.docker, run_id="smoke"
        )
        environment = extension.environment(runtime)
        client = ScriptedClient(turns)
        agent = LeafAgent(
            LeafConfig(
                model="scripted",
                base_url="http://unused",
                api_key="x",
                max_steps=config.max_steps,
            ),
            client=client,
        )
        extension.attach(agent)
        trajectory = agent.run(environment, instance_id=task["instance_id"], seed=0)
        extension.annotate(trajectory)
        observations = [
            o["observation"] for s in trajectory["steps"] for o in s["observations"]
        ]
        reward, output = environment.compute_reward()
    finally:
        extension.close()
        if runtime is not None:
            runtime.close()
    joined = "\n".join(observations)
    missing = [text for text in expect if text not in joined]
    problems = []
    kept = (
        config.output_dir
        / "trajectories"
        / task["instance_id"]
        / trajectory["leaf_extension"].get("final_assets", "missing")
    )
    if not (kept / "Scenes" / "Main.unity").is_file():
        problems.append(f"final Assets were not kept in {kept}")
    elif expected_reward == 1.0 and not _differs(
        kept, task_workspace(Path(task["tests_dir"]).parent).path / "Assets"
    ):
        problems.append("kept Assets are the unfixed task project")
    if reward != expected_reward:
        problems.append(f"reward {reward}, expected {expected_reward}")
    if missing:
        problems.append(f"missing in observations: {missing}")
    if not UNITY_TOOL_NAMES <= client.tool_names:
        problems.append("Unity tools were not offered to the model")
    if "execute_code" in client.tool_names:
        problems.append("execute_code was offered to the model")
    if config.turns_left and observations and "turns left]" not in observations[-1]:
        problems.append("turns-left note missing")
    if "C:\\" in joined or "C:/" in joined:
        problems.append("host path leaked into an observation")
    shown = [text for text in NOT_SHOWN if text in joined]
    if shown:
        problems.append(f"bridge or harness console lines shown: {shown}")
    return {
        "case": name,
        "task": task["instance_id"],
        "ok": not problems,
        "problems": problems,
        "reward": reward,
        "exit_reason": trajectory["exit_reason"],
        "seconds": round(time.time() - started, 1),
        "tools_recorded": len(trajectory["tools"]),
        "unity_tool_calls": trajectory["leaf_extension"]["unity_tool_calls"],
        "observations": [o[:600] for o in observations],
        "verifier_tail": output[-160:],
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tasks", default="tasks/coin-arena-headless")
    parser.add_argument("--workspace-root", default="~/frognano-unity-workspaces")
    parser.add_argument("--library-seed", default=None)
    parser.add_argument("--only", nargs="*", default=None)
    parser.add_argument("--keep-workspace", action="store_true")
    args = parser.parse_args()
    tasks_dir = Path(args.tasks).resolve()
    preset = load_config(REPO / "configs" / "coin-arena-unity-128k.yaml")
    output_dir = Path(tempfile.mkdtemp(prefix="leaf-unity-smoke-"))
    config = EvalConfig.from_dict(
        {
            "dataset": f"{PREFIX}{tasks_dir}",
            "output_dir": str(output_dir),
            "model": {"name": "scripted", "base_url": "http://unused"},
            "runtime": "docker",
            "max_steps": 20,
            "turns_left": True,
            "unity": {
                "enabled": True,
                "workspace_root": args.workspace_root,
                "library_seed": args.library_seed
                or f"{args.workspace_root}/_library-seed",
                "open_scene": "Assets/Scenes/Main.unity",
                "keep_workspace": args.keep_workspace,
                # As in the comparison preset: no headless test command.
                "container_remove": list(preset.unity.container_remove),
            },
        }
    )
    tasks = {t["instance_id"]: t for t in load_local_harbor(f"{PREFIX}{tasks_dir}")}
    failed = False
    for name, (task_id, turns, reward, expect) in cases(tasks_dir).items():
        if args.only and name not in args.only:
            continue
        try:
            row = run_case(name, dict(tasks[task_id]), turns, reward, expect, config)
        except Exception as exc:  # noqa: BLE001 - report and keep going
            row = {
                "case": name,
                "ok": False,
                "problems": [f"{type(exc).__name__}: {exc}"],
            }
        failed |= not row["ok"]
        print(json.dumps(row), flush=True)
    if args.keep_workspace:
        print(json.dumps({"kept_assets": str(output_dir)}), flush=True)
    else:
        shutil.rmtree(output_dir, ignore_errors=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
