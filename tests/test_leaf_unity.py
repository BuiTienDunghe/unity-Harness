"""Leaf-Unity without a Unity Editor: the seams, the tool allowlist, the wiring."""

import itertools
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from frognano.config import DockerConfig, EvalConfig, UnityConfig
from frognano.harness.leaf import environment as leaf_environment
from frognano.harness.leaf.tools import OPENAI_TOOLS
from frognano.harness.leaf_unity import (
    UNITY_TOOLS,
    ExtendedChatClient,
    ExtendedLeafEnvironment,
    StepBudget,
    UnityToolbox,
)
from frognano.harness.leaf_unity.extension import LeafExtension, unity_instruction
from frognano.harness.leaf_unity.toolbox import _format_tests
from frognano.runtimes.docker import DockerTaskRuntime
from frognano.runtimes.errors import PodExecutionError
from frognano.unity import session as unity_session

TASKS = Path(__file__).resolve().parents[1] / "tasks" / "coin-arena-headless"
HOST = "C:\\ws\\a1-run"


def _config(**extra):
    return EvalConfig.from_dict(
        {"dataset": "x", "model": {"name": "m", "base_url": "http://h/v1"}, **extra}
    )


class FakeSession:
    """Answers MCP calls from a table; records every call it receives."""

    workspace = HOST
    repo_path = "/app"

    def __init__(self, **responses):
        self.responses = responses
        self.calls = []

    def call(self, name, arguments, *, timeout):
        self.calls.append((name, arguments))
        response = self.responses.get(name, {"success": True, "message": "ok"})
        if callable(response):
            response = response(arguments)
        if isinstance(response, BaseException):
            raise response
        return json.dumps(response)

    def read(self, uri, *, timeout):
        self.calls.append(("read", uri))
        response = self.responses.get(uri, {"success": True, "data": {}})
        if isinstance(response, BaseException):
            raise response
        return json.dumps(response)

    def names(self):
        return [name for name, _ in self.calls]


def _toolbox(**responses):
    session = FakeSession(**responses)
    return UnityToolbox(session, open_scene="Assets/Scenes/Main.unity"), session


# --- defaults leave upstream Leaf alone ----------------------------------


def test_extension_is_off_by_default():
    config = _config()
    assert config.unity == UnityConfig() and not config.unity.enabled
    assert config.turns_left is False
    assert LeafExtension.open(config, {}, "run") is None


def test_unity_needs_docker_and_allows_several_workers():
    with pytest.raises(ValueError, match="runtime: docker"):
        _config(unity={"enabled": True})
    config = _config(unity={"enabled": True}, runtime="docker", max_workers=2)
    assert config.unity.enabled and config.max_workers == 2


def test_turns_left_alone_adds_no_tools():
    extension = LeafExtension.open(_config(turns_left=True, max_steps=7), {}, "run")
    assert extension.session is None and extension.budget.total == 7
    assert extension.task_overrides() == {}
    agent = SimpleNamespace(client=SimpleNamespace(complete=lambda m, *, tools: tools))
    extension.attach(agent)
    assert agent.client.complete([], tools=OPENAI_TOOLS) == OPENAI_TOOLS


def test_leaf_package_does_not_know_about_the_extension():
    leaf = Path(leaf_environment.__file__).parent
    for name in ("agent.py", "tools.py", "environment.py", "tool_runner.py"):
        assert "leaf_unity" not in (leaf / name).read_text(encoding="utf-8")


# --- chat client and environment seams -----------------------------------


def test_client_adds_unity_tools_and_counts_steps():
    seen = []
    inner = SimpleNamespace(complete=lambda m, *, tools: seen.append(tools) or "r")
    budget = StepBudget(3)
    client = ExtendedChatClient(inner, extra_tools=UNITY_TOOLS, budget=budget)
    assert client.complete([{"role": "user"}], tools=OPENAI_TOOLS) == "r"
    assert seen[0] == [*OPENAI_TOOLS, *UNITY_TOOLS] == client.tools_seen
    assert (budget.used, budget.left) == (1, 2)
    names = [tool["function"]["name"] for tool in seen[0]]
    assert len(names) == len(set(names)) == 12
    assert not {"execute_code", "execute_menu_item", "batch_execute"} & set(names)


def _environment(monkeypatch, *, toolbox=None, budget=None, instruction=None):
    sent = []
    monkeypatch.setattr(leaf_environment.LeafEnvironment, "_provision", lambda self: 0)
    monkeypatch.setattr(
        leaf_environment.LeafEnvironment,
        "_execute",
        lambda self, name, arguments: (sent.append(name) or f"ran {name}", 0),
    )
    runtime = SimpleNamespace(
        task={"repo_path": "/app"},
        logger=SimpleNamespace(warning=lambda *a, **k: None),
        get_task_instruction=lambda: "Fix it.\n",
    )
    environment = ExtendedLeafEnvironment(
        runtime, toolbox=toolbox, budget=budget, instruction=instruction
    )
    return environment, sent


def test_environment_routes_unity_tools_and_marks_edits(monkeypatch):
    toolbox, session = _toolbox()
    toolbox._dirty = False
    environment, sent = _environment(monkeypatch, toolbox=toolbox)
    assert environment.execute("Read", {"file_path": "a"}) == "ran Read"
    assert not toolbox._dirty
    assert environment.execute("Edit", {"file_path": "a"}) == "ran Edit"
    assert toolbox._dirty and sent == ["Read", "Edit"]
    observation = environment.execute("read_console", {})
    assert sent == ["Read", "Edit"] and "read_console" in session.names()
    assert observation == "No matching console messages."
    # A server tool outside the fixed set goes to the container, never to Unity.
    before = len(session.calls)
    assert environment.execute("execute_code", {"code": "x"}) == "ran execute_code"
    assert len(session.calls) == before


def test_turns_left_is_appended_to_instruction_and_observations(monkeypatch):
    budget = StepBudget(5)
    environment, _ = _environment(monkeypatch, budget=budget)
    assert environment.instruction() == "Fix it.\n\nYou have 5 turns."
    budget.used = 2
    assert environment.execute("Read", {}) == "ran Read\n[3 turns left]"


def test_unity_instruction_replaces_the_task_text(monkeypatch):
    environment, _ = _environment(monkeypatch, instruction="Unity text.")
    assert environment.instruction() == "Unity text."


def test_lost_container_is_not_replayed_onto_shared_assets(monkeypatch):
    toolbox, _ = _toolbox()
    environment, _ = _environment(monkeypatch, toolbox=toolbox)

    def lost(self, name, arguments):
        raise PodExecutionError("gone")

    monkeypatch.setattr(leaf_environment.LeafEnvironment, "_execute", lost)
    with pytest.raises(PodExecutionError):
        environment.execute("Edit", {})


# --- toolbox --------------------------------------------------------------


def test_first_call_imports_container_edits_and_reloads_the_scene():
    toolbox, session = _toolbox()
    toolbox.execute("read_console", {})
    toolbox.execute("read_console", {})
    assert session.names() == [
        "refresh_unity",
        "manage_scene",
        "read_console",
        "read_console",
    ]
    assert session.calls[1][1] == {"action": "load", "path": "Assets/Scenes/Main.unity"}
    toolbox.mark_dirty()
    toolbox.execute("read_console", {})
    assert session.names()[4:6] == ["refresh_unity", "manage_scene"]


def test_unknown_tool_is_refused_without_a_server_call():
    toolbox, session = _toolbox()
    assert toolbox.execute("execute_code", {"code": "x"}).startswith("ERROR")
    assert toolbox.execute("manage_scene", {"action": "create"}).startswith("ERROR")
    assert session.calls == []


def test_prefab_tool_forwards_only_the_fixed_actions_and_fields():
    toolbox, session = _toolbox()
    refused = toolbox.execute(
        "manage_prefabs",
        {"action": "create_from_gameobject", "prefab_path": "Assets/P.prefab"},
    )
    assert refused.startswith("ERROR") and "manage_prefabs" not in session.names()
    toolbox.execute(
        "manage_prefabs",
        {
            "action": "modify_contents",
            "prefab_path": "Assets/Prefabs/Player.prefab",
            "components_to_add": ["Health"],
            "create_child": {"name": "x"},
            "unity_instance": "other",
        },
    )
    assert session.calls[-1] == (
        "manage_prefabs",
        {
            "action": "modify_contents",
            "prefab_path": "Assets/Prefabs/Player.prefab",
            "components_to_add": ["Health"],
        },
    )
    empty = toolbox.execute(
        "manage_prefabs", {"action": "modify_contents", "prefab_path": "Assets/P"}
    )
    assert empty.startswith("ERROR: modify_contents needs")


def test_scene_edit_is_saved():
    toolbox, session = _toolbox()
    observation = toolbox.execute(
        "manage_components",
        {
            "action": "set_property",
            "target": "GameManager",
            "component_type": "GameManager",
            "property": "coinPrefab",
            "value": "Assets/Prefabs/Coin.prefab",
        },
    )
    assert observation.endswith("Scene saved.")
    assert session.calls[-2][1]["search_method"] == "by_name"
    assert session.calls[-1] == ("manage_scene", {"action": "save"})
    failed, session = _toolbox(manage_components={"success": False, "error": "no"})
    assert (
        failed.execute(
            "manage_components",
            {"action": "add", "target": "A/B", "component_type": "X"},
        )
        == "ERROR: no"
    )
    assert session.calls[-2][0] == "manage_components"
    assert session.calls[-2][1]["search_method"] == "by_path"
    # The failed call left the scene clean, so nothing is written.
    assert session.calls[-1] == ("manage_scene", {"action": "get_active"})


def _failing_set_property(scene):
    """A set_property the server rejects, with the open scene in a given state."""
    return _toolbox(
        manage_components={
            "success": False,
            "message": "Some properties failed to set on 'GameManager'.",
        },
        manage_scene=lambda arguments: (
            scene if arguments["action"] == "get_active" else {"success": True}
        ),
    )


def test_a_failed_scene_edit_does_not_leave_unsaved_changes_in_the_editor():
    # MCP for Unity marks the scene dirty before it reports a property error.
    # A dirty scene is not reloaded from disk and is saved before the next test
    # run, which overwrote a text edit of the scene (Spark a2 seed 2).
    call = {
        "action": "set_property",
        "target": "GameManager",
        "component_type": "GameManager",
        "property": "coinPrefab",
        "value": "/app/Assets/Prefabs/Coin.prefab",
    }
    dirty = {"success": True, "data": {"isDirty": True}}
    toolbox, session = _failing_set_property(dirty)
    assert (
        toolbox.execute("manage_components", call)
        == "ERROR: Some properties failed to set on 'GameManager'."
    )
    assert session.calls[-2:] == [
        ("manage_scene", {"action": "get_active"}),
        ("manage_scene", {"action": "save"}),
    ]
    clean = {"success": True, "data": {"isDirty": False}}
    toolbox, session = _failing_set_property(clean)
    toolbox.execute("manage_components", call)
    assert session.calls[-1] == ("manage_scene", {"action": "get_active"})
    # State unknown: save, which is the side that cannot lose a later edit.
    toolbox, session = _failing_set_property({"success": False, "error": "busy"})
    toolbox.execute("manage_components", call)
    assert session.calls[-1] == ("manage_scene", {"action": "save"})


def test_container_paths_reach_unity_as_asset_paths():
    # Unity resolves /app/Assets/Prefabs/Coin.prefab to nothing (set_property)
    # or to Assets/app/Assets/... (prefab_path); the agent sees /app paths.
    toolbox, session = _toolbox()
    toolbox.execute(
        "manage_components",
        {
            "action": "set_property",
            "target": "GameManager",
            "component_type": "GameManager",
            "property": "coinPrefab",
            "value": "/app/Assets/Prefabs/Coin.prefab",
        },
    )
    assert dict(session.calls)["manage_components"]["value"] == (
        "Assets/Prefabs/Coin.prefab"
    )
    toolbox.execute(
        "manage_components",
        {
            "action": "set_property",
            "target": "GameManager",
            "component_type": "GameManager",
            "properties": {
                "coinPrefab": {"path": "/app/Assets/Prefabs/Coin.prefab"},
                "spawns": ["/app/Assets", "/app/Assets/A.asset", 3],
                "label": "/app/AssetsX/a",
                "other": "/application/Assets/b",
                "plain": "Assets/Prefabs/Coin.prefab",
            },
        },
    )
    assert session.calls[-2][1]["properties"] == {
        "coinPrefab": {"path": "Assets/Prefabs/Coin.prefab"},
        "spawns": ["Assets", "Assets/A.asset", 3],
        "label": "/app/AssetsX/a",
        "other": "/application/Assets/b",
        "plain": "Assets/Prefabs/Coin.prefab",
    }
    toolbox.execute(
        "manage_prefabs",
        {
            "action": "modify_contents",
            "prefab_path": "/app/Assets/Prefabs/Player.prefab",
            "component_properties": {
                "PlayerController": {"weapon": "/app/Assets/Prefabs/Gun.prefab"}
            },
        },
    )
    assert session.calls[-1] == (
        "manage_prefabs",
        {
            "action": "modify_contents",
            "prefab_path": "Assets/Prefabs/Player.prefab",
            "component_properties": {
                "PlayerController": {"weapon": "Assets/Prefabs/Gun.prefab"}
            },
        },
    )


def test_a_failed_property_set_says_why():
    # MCP for Unity puts the reason for each property in data.errors and only
    # "Some properties failed to set" in the message.
    toolbox, session = _toolbox(
        manage_components={
            "success": False,
            "message": "Some properties failed to set on 'GameManager'.",
            "data": {
                "instanceID": 42,
                "errors": [
                    "Failed to convert value for serialized field 'coinPrefab' "
                    "to type 'GameObject'.",
                    "Property or field 'speed' not found on component 'GameManager'.",
                ],
            },
        },
        manage_scene=lambda arguments: (
            {"success": True, "data": {"isDirty": True}}
            if arguments["action"] == "get_active"
            else {"success": True}
        ),
    )
    observation = toolbox.execute(
        "manage_components",
        {
            "action": "set_property",
            "target": "GameManager",
            "component_type": "GameManager",
            "properties": {"coinPrefab": "Assets/Prefabs/Nope.prefab", "speed": 1},
        },
    )
    assert observation == (
        "ERROR: Some properties failed to set on 'GameManager'.\n"
        "- Failed to convert value for serialized field 'coinPrefab' to type "
        "'GameObject'.\n"
        "- Property or field 'speed' not found on component 'GameManager'."
    )
    # Still saved: the failed call left the scene modified in the Editor.
    assert session.calls[-1] == ("manage_scene", {"action": "save"})


def test_a_scene_unity_cannot_reload_is_reported_not_hidden():
    refusal = "Current scene has unsaved changes."
    answers = [{"success": False, "error": refusal}] * 2 + [{"success": True}]
    toolbox, session = _toolbox(
        manage_scene=lambda arguments: answers.pop(0) if answers else {"success": True}
    )
    first = toolbox.execute("read_console", {})
    assert first.startswith(
        "WARNING: Unity could not reload Assets/Scenes/Main.unity from disk "
        f"({refusal})"
    )
    assert first.endswith("No matching console messages.")
    # Still out of step, so the next call tries again and says so again.
    assert toolbox.execute("read_console", {}).startswith("WARNING: Unity could not")
    assert toolbox.execute("read_console", {}) == "No matching console messages."
    assert toolbox.execute("read_console", {}) == "No matching console messages."
    assert session.names().count("manage_scene") == 3


def test_tests_are_not_run_on_stale_assemblies():
    console = {
        "success": True,
        "data": ["Assets\\Scripts\\Coin.cs(15,1): error CS8803: bad\n", "NullRef"],
    }
    toolbox, session = _toolbox(read_console=console)
    observation = toolbox.execute("run_tests", {})
    assert observation == (
        "Compile errors (tests not run):\nAssets/Scripts/Coin.cs(15,1): error CS8803: bad"
    )
    assert "run_tests" not in session.names()
    assert toolbox.execute(
        "validate_script", {"path": "/app/Assets/Scripts/Coin.cs"}
    ) == ("Compile errors:\nAssets/Scripts/Coin.cs(15,1): error CS8803: bad")


def _job(status, **data):
    return {"success": True, "data": {"job_id": "j1", "status": status, **data}}


def test_run_tests_polls_the_job_and_reports_compactly():
    stack = (
        "  at CoinArena.Tests.T.Arena () [0x00000] in "
        f"{HOST}\\Assets\\Tests\\Visible\\T.cs:15 \r\n"
        "  at CoinArena.AssetConfigLoader.Build (CoinArena.GameManager gm) [0x0022e] in "
        f"{HOST}\\Assets\\Scripts\\AssetConfigLoader.cs:76 \r\n"
    )
    failure = {
        "state": "Failed:Error",
        "message": "Missing\n 'Health'",
        "stackTrace": stack,
    }
    finished = _job(
        "failed",
        result={
            "summary": {"total": 3, "passed": 1, "failed": 2},
            "results": [
                {"fullName": "A.B.First", **failure},
                {"fullName": "A.B.Second", **failure},
            ],
        },
    )
    polls = iter([_job("running"), finished])
    toolbox, session = _toolbox(
        run_tests=_job("running"), get_test_job=lambda arguments: next(polls)
    )
    observation = toolbox.execute(
        "run_tests", {"mode": "PlayMode", "test_names": "A.B.First"}
    )
    assert observation == (
        "PlayMode tests: 1/3 passed, 2 failed.\n"
        "- First, Second: Missing 'Health'\n"
        "  at CoinArena.AssetConfigLoader.Build in /app/Assets/Scripts/AssetConfigLoader.cs:76"
    )
    started = dict(session.calls)["run_tests"]
    assert started["mode"] == "PlayMode" and started["test_names"] == ["A.B.First"]
    assert session.names().count("get_test_job") == 2
    assert HOST not in observation


def test_test_report_edge_cases():
    assert _format_tests("EditMode", {"status": "succeeded"}) == (
        "No EditMode tests were found."
    )
    assert _format_tests("EditMode", {"error": "orphaned by reload"}).startswith(
        "ERROR"
    )
    passed = {"result": {"summary": {"total": 8, "passed": 8, "failed": 0}}}
    assert _format_tests("EditMode", passed) == "EditMode tests: 8/8 passed, 0 failed."


_NO_TESTS_RUN = _job("succeeded", result={"summary": {"total": 0}})


def _tests_resource(*names, total=None):
    items = [{"name": n.rsplit(".", 1)[-1], "full_name": n} for n in names]
    return {
        "success": True,
        "data": {"items": items, "totalCount": len(names) if total is None else total},
    }


def test_a_test_filter_that_matches_nothing_shows_the_test_names():
    # 8 of 10 filtered runs in the leaf-unity-128k run matched nothing (wrong
    # namespace or a bare method name) and were told only "No EditMode tests
    # were found."
    listed = _tests_resource(
        "CoinArena.Tests.VisibleKeypointTests.ConfigLoadsFromScene",
        "CoinArena.Tests.VisibleKeypointTests.HealthNeverNegative",
    )
    toolbox, session = _toolbox(
        run_tests=_job("running"),
        get_test_job=_NO_TESTS_RUN,
        **{"mcpforunity://tests/EditMode": listed},
    )
    observation = toolbox.execute(
        "run_tests", {"test_names": ["CoinArena.VisibleKeypointTests.X"]}
    )
    assert observation == (
        'No EditMode test matched test_names ["CoinArena.VisibleKeypointTests.X"]. '
        "Give full test names, Namespace.Class.Method. The EditMode tests in this "
        "project are:\n"
        "- CoinArena.Tests.VisibleKeypointTests.ConfigLoadsFromScene\n"
        "- CoinArena.Tests.VisibleKeypointTests.HealthNeverNegative"
    )
    assert session.calls[-1] == ("read", "mcpforunity://tests/EditMode")
    # Long lists are cut.
    many = [f"N.C.T{i}" for i in range(50)]
    toolbox, _ = _toolbox(
        run_tests=_job("running"),
        get_test_job=_NO_TESTS_RUN,
        **{"mcpforunity://tests/EditMode": _tests_resource(*many, total=61)},
    )
    observation = toolbox.execute("run_tests", {"test_names": "T1"})
    assert "- N.C.T29\n... 31 more" in observation and "N.C.T30" not in observation


def test_a_test_filter_still_answers_when_the_tests_cannot_be_listed():
    for listing in (RuntimeError("resource gone"), {"success": False, "error": "x"}):
        toolbox, _ = _toolbox(
            run_tests=_job("running"),
            get_test_job=_NO_TESTS_RUN,
            **{"mcpforunity://tests/EditMode": listing},
        )
        assert toolbox.execute("run_tests", {"test_names": ["Jump"]}) == (
            'No EditMode test matched test_names ["Jump"]. Give full test names, '
            "Namespace.Class.Method, e.g. MyGame.Tests.PlayerTests.JumpWorks, or "
            "leave out test_names to run every test."
        )


def test_playmode_in_a_project_without_playmode_tests_says_so():
    # 15 episodes of the leaf-unity-128k run tried PlayMode; the task
    # workspaces have no PlayMode tests.
    toolbox, session = _toolbox(run_tests=_job("running"), get_test_job=_NO_TESTS_RUN)
    assert toolbox.execute("run_tests", {"mode": "PlayMode"}) == (
        "This project has no PlayMode tests."
    )
    assert "read" not in session.names()
    toolbox, _ = _toolbox(
        run_tests=_job("running"),
        get_test_job=_NO_TESTS_RUN,
        **{"mcpforunity://tests/PlayMode": _tests_resource()},
    )
    assert toolbox.execute("run_tests", {"mode": "PlayMode", "test_names": ["A"]}) == (
        "No PlayMode test matched test_names: this project has no PlayMode tests."
    )


def test_unity_instruction_does_not_offer_playmode_tests():
    for path in TASKS.glob("*/instruction-unity.md"):
        text = path.read_text(encoding="utf-8")
        assert "PlayMode" not in text and "the visible tests are\nEditMode" in text


def test_tool_failures_become_observations():
    toolbox, _ = _toolbox(read_console=RuntimeError("pipe closed"))
    observation = toolbox.execute("read_console", {})
    assert observation == "ERROR: Unity tool failed: RuntimeError: pipe closed"


def test_call_lost_to_a_domain_reload_is_repeated(monkeypatch):
    monkeypatch.setattr(
        "frognano.harness.leaf_unity.toolbox.time.sleep", lambda s: None
    )
    answers = iter(
        [
            {"success": False, "error": "Instance 'a@1' not found. Available: none."},
            {"success": True, "message": "Type info"},
        ]
    )
    toolbox, session = _toolbox(unity_reflect=lambda arguments: next(answers))
    toolbox._dirty = False
    assert toolbox.execute(
        "unity_reflect", {"action": "get_type", "class_name": "X"}
    ) == ("Type info")
    assert session.names() == ["unity_reflect", "unity_reflect"]


def test_edit_is_repeated_only_when_it_never_reached_unity(monkeypatch):
    monkeypatch.setattr(
        "frognano.harness.leaf_unity.toolbox.time.sleep", lambda s: None
    )
    edit = {
        "action": "modify_contents",
        "prefab_path": "Assets/P.prefab",
        "components_to_add": ["Health"],
    }
    unsure, session = _toolbox(
        manage_prefabs={"success": False, "error": "Unity is reloading"}
    )
    unsure._dirty = False
    assert unsure.execute("manage_prefabs", edit) == "ERROR: Unity is reloading"
    assert session.names() == ["manage_prefabs"]
    answers = iter(
        [
            {"success": False, "error": "Available: none."},
            {"success": True, "message": "saved"},
        ]
    )
    sure, session = _toolbox(manage_prefabs=lambda arguments: next(answers))
    sure._dirty = False
    assert sure.execute("manage_prefabs", edit) == "saved"
    assert session.names() == ["manage_prefabs", "manage_prefabs"]


def test_console_hides_the_batchmode_message_and_fixes_paths():
    console = {
        "success": True,
        "data": [
            "GfxDevice renderer is null. Unity cannot...",
            "Assets\\A\\B.cs(1,2): warning",
        ],
    }
    toolbox, session = _toolbox(read_console=console)
    assert toolbox.execute(
        "read_console", {"types": ["log", "bogus"], "count": 999}
    ) == ("- Assets/A/B.cs(1,2): warning")
    request = session.calls[-1][1]
    # 50 for the agent, and room for the lines that are dropped.
    assert request["types"] == ["log"] and request["count"] == "100"


def test_console_hides_the_bridge_and_harness_lines():
    # As the leaf-unity-128k run saw them; the first gives the host OS and port.
    bridge = "<b><color=#2EA3FF>MCP-FOR-UNITY</color></b>: "
    console = {
        "success": True,
        "data": [
            bridge + "StdioBridgeHost started on port 6400. (OS=WindowsEditor)",
            "[LeafUnityBoot] bridge running=True port=6400",
            bridge + "[TestRunnerNoThrottle] Applied No Throttling for test run.",
            "Round started",
            "<b><color=#cc7a00>MCP-FOR-UNITY</color></b>: [ManageComponents] x",
            "Coin collected",
            "Round won",
        ],
    }
    toolbox, session = _toolbox(read_console=console)
    observation = toolbox.execute("read_console", {"types": ["log"], "count": 2})
    # Unity counts the bridge's lines against the limit, so more are asked for
    # and the agent still gets the two it wanted.
    assert observation == "- Round started\n- Coin collected"
    assert session.calls[-1][1]["count"] == "52"
    only_bridge = {"success": True, "data": console["data"][:3]}
    toolbox, _ = _toolbox(read_console=only_bridge)
    assert toolbox.execute("read_console", {"types": ["log"]}) == (
        "No matching console messages."
    )


def test_found_objects_are_shown_with_their_serialized_fields():
    components = {
        "data": {
            "components": [
                {
                    "typeName": "UnityEngine.Transform",
                    "localPosition": {"x": 1},
                    "up": {},
                },
                {
                    "typeName": "CoinArena.GameManager",
                    "properties": {
                        "CoinPrefab": None,
                        "coinPrefab": None,
                        "targetScore": 3,
                    },
                },
            ]
        }
    }
    toolbox, _ = _toolbox(
        find_gameobjects={
            "success": True,
            "data": {"instanceIDs": [7], "totalCount": 1},
        },
        **{
            "mcpforunity://scene/gameobject/7": {"data": {"path": "GameManager"}},
            "mcpforunity://scene/gameobject/7/components": components,
        },
    )
    assert toolbox.execute("find_gameobjects", {"search_term": "GameManager"}) == (
        "1 GameObject(s) found.\n"
        "GameObject GameManager:\n"
        '  UnityEngine.Transform: {"localPosition":{"x":1}}\n'
        '  CoinArena.GameManager: {"coinPrefab":null,"targetScore":3}'
    )


# --- runner wiring --------------------------------------------------------


class _RecordingExtension:
    opened: list["_RecordingExtension"] = []

    def __init__(self):
        self.events = []

    @classmethod
    def open(cls, config, task, run_id):
        extension = cls()
        cls.opened.append(extension)
        return extension

    def task_overrides(self):
        return {"docker_volumes": ["C:/ws/Assets:/app/Assets"]}

    def environment(self, runtime):
        self.events.append("environment")
        return runtime

    def attach(self, agent):
        self.events.append("attach")

    def annotate(self, trajectory):
        self.events.append("annotate")
        trajectory["tools"] = ["recorded"]

    def close(self):
        self.events.append("close")


def _runner_job(tmp_path, monkeypatch, *, runtime_fails):
    from frognano import runner

    _RecordingExtension.opened = []
    created = []

    class Runtime:
        def __init__(self, task, config, *, run_id):
            created.append(task)
            if runtime_fails:
                raise RuntimeError("docker is down")

        def compute_reward(self):
            return 1.0, "passed"

        def close(self):
            pass

    class Agent:
        def __init__(self, config):
            pass

        def run(self, environment, **kwargs):
            return {"exit_reason": "agent", "output_patch": ""}

    monkeypatch.setattr(runner, "LeafExtension", _RecordingExtension)
    monkeypatch.setattr(runner, "KubernetesTaskRuntime", Runtime)
    monkeypatch.setattr(runner, "LeafAgent", Agent)
    config = _config(output_dir=str(tmp_path), turns_left=True, max_attempts=1)
    task = {"instance_id": "task-a", "agent_timeout_sec": 300, "source": "s"}
    result = runner._run_job(config, task, 0, "key")
    return result, created, _RecordingExtension.opened


def test_runner_uses_the_extension_and_always_closes_it(tmp_path, monkeypatch):
    result, created, opened = _runner_job(tmp_path, monkeypatch, runtime_fails=False)
    assert result["status"] == "completed" and result["reward"] == 1.0
    assert created[0]["docker_volumes"] == ["C:/ws/Assets:/app/Assets"]
    assert opened[0].events == ["environment", "attach", "annotate", "close"]
    saved = json.loads(
        (tmp_path / "trajectories" / "task-a" / "trajectory_seed-0.json").read_text()
    )
    assert saved["tools"] == ["recorded"]


def test_runner_closes_the_extension_when_the_attempt_fails(tmp_path, monkeypatch):
    result, _, opened = _runner_job(tmp_path, monkeypatch, runtime_fails=True)
    assert result["status"] == "failed" and "docker is down" in result["error"]
    assert opened[0].events == ["close"]


# --- host side ------------------------------------------------------------


def test_workspace_gets_the_bridge_package_and_the_library_seed(tmp_path):
    source = tmp_path / "task" / "workspace"
    (source / "Assets").mkdir(parents=True)
    (source / "Packages").mkdir()
    (source / "Library").mkdir()
    (source / "Packages" / "manifest.json").write_text(
        '{"dependencies": {"com.unity.test-framework": "1.1.33"}}', encoding="utf-8"
    )
    seed = tmp_path / "seed"
    (seed / "PackageCache").mkdir(parents=True)
    config = UnityConfig(enabled=True, workspace_root=tmp_path, library_seed=seed)
    dest = tmp_path / "ws"
    unity_session.prepare_workspace(source, dest, config)
    manifest = json.loads((dest / "Packages" / "manifest.json").read_text())
    assert manifest["dependencies"] == {
        "com.unity.test-framework": "1.1.33",
        "com.coplaydev.unity-mcp": config.package_url,
    }
    assert config.package_url.endswith("#v10.3.0")
    boot = dest / "Packages" / unity_session.BOOT_PACKAGE / "Editor" / "Boot.cs"
    assert b"\r" not in boot.read_bytes() and b"PinStdioForSession" in boot.read_bytes()
    assert (dest / "Library" / "PackageCache").is_dir()
    with pytest.raises(unity_session.UnityError):
        unity_session.prepare_workspace(source, dest, config)


def test_editor_compiles_scripts_for_exact_line_numbers(tmp_path, monkeypatch):
    # With Release code optimization (the default) Unity reported every
    # exception of AssetConfigLoader.Build at line 76, its last line; the
    # throw is on line 33 (Unity 2022.3.62f3, task a1, 2026-12-04).
    commands = []

    class Exited:
        returncode = 1

        def poll(self):
            return 1

    monkeypatch.setattr(unity_session, "find_editor", lambda config: Path("Unity"))
    monkeypatch.setattr(unity_session.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(
        unity_session.subprocess,
        "Popen",
        lambda command, **kwargs: commands.append(command) or Exited(),
    )
    editor = unity_session.UnityEditor(tmp_path / "a1-run", UnityConfig())
    with pytest.raises(unity_session.UnityError, match="exited with code 1"):
        editor.start()
    assert "-debugCodeOptimization" in commands[0]
    assert commands[0][:3] == ["Unity", "-batchmode", "-nographics"]


def test_both_processes_start_with_telemetry_off():
    for name in (
        "DISABLE_TELEMETRY",
        "UNITY_MCP_DISABLE_TELEMETRY",
        "MCP_DISABLE_TELEMETRY",
    ):
        assert unity_session.MCP_ENV[name] == "true"
    assert unity_session.MCP_ENV["UNITY_MCP_ALLOW_BATCH"] == "1"


def test_session_shares_only_assets_with_the_container(tmp_path, monkeypatch):
    task_dir = tmp_path / "a1"
    (task_dir / "workspace" / "Assets").mkdir(parents=True)
    (task_dir / "workspace" / "Packages").mkdir()
    (task_dir / "workspace" / "Packages" / "manifest.json").write_text("{}")
    task = {
        "instance_id": "a1",
        "tests_dir": str(task_dir / "tests"),
        "repo_path": "/app",
    }
    config = UnityConfig(enabled=True, workspace_root=tmp_path / "ws")
    session = unity_session.UnitySession(task, config, "0-1-abc")
    assert session.workspace.name == "a1-0-1-abc"
    assert session.docker_volumes() == [f"{session.workspace / 'Assets'}:/app/Assets"]
    monkeypatch.setattr(session.editor, "stop", lambda: None)
    session.close()
    assert not session.workspace.exists()


def test_stopping_the_editor_removes_its_status_file(tmp_path, monkeypatch):
    monkeypatch.setattr(unity_session.Path, "home", lambda: tmp_path)
    workspace = tmp_path / "ws" / "a1-run"
    (workspace / "Assets").mkdir(parents=True)
    editor = unity_session.UnityEditor(workspace, UnityConfig())
    editor.status_dir.mkdir()
    mine = editor.status_dir / "unity-mcp-status-aaaa.json"
    mine.write_text(
        json.dumps({"project_path": (workspace / "Assets").resolve().as_posix()})
    )
    shared = tmp_path / ".unity-mcp"
    shared.mkdir()
    other = shared / "unity-mcp-status-bbbb.json"
    other.write_text(json.dumps({"project_path": "C:/someone/else/Assets"}))
    assert editor._status_files() == [mine]
    editor.stop()
    assert not mine.exists() and not editor.status_dir.exists() and other.exists()


def test_each_editor_gets_its_own_port_and_status_folder(tmp_path, monkeypatch):
    """Two Editors at once reached each other's projects (2026-12-07)."""
    monkeypatch.setattr(unity_session, "find_editor", lambda config: Path("Unity"))
    monkeypatch.setattr(unity_session.Path, "home", lambda: tmp_path)
    started = []

    class Running:
        returncode = None

        def poll(self):
            return None

    def popen(command, *, env, **kwargs):
        workspace = Path(command[command.index("-projectPath") + 1])
        data_path = (workspace / "Assets").as_posix()
        port_file = json.loads(
            (
                tmp_path
                / ".unity-mcp"
                / f"unity-mcp-port-{unity_session.project_hash(data_path)}.json"
            ).read_text(encoding="utf-8")
        )
        assert port_file["project_path"] == data_path
        status_dir = Path(env["UNITY_MCP_STATUS_DIR"])
        (status_dir / "unity-mcp-status-x.json").write_text(
            json.dumps(
                {
                    "unity_port": port_file["unity_port"],
                    "reason": "ready",
                    "reloading": False,
                    "project_path": (workspace / "Assets").resolve().as_posix(),
                }
            )
        )
        started.append((workspace.name, port_file["unity_port"], status_dir))
        return Running()

    monkeypatch.setattr(unity_session.subprocess, "Popen", popen)
    monkeypatch.setattr(unity_session, "kill_tree", lambda process: None)
    editors = []
    for name in ("a-run", "b-run"):
        (tmp_path / "ws" / name / "Assets").mkdir(parents=True)
        editor = unity_session.UnityEditor(tmp_path / "ws" / name, UnityConfig())
        editor.start()
        editors.append(editor)
    (_, port_a, dir_a), (_, port_b, dir_b) = started
    assert port_a != port_b and dir_a != dir_b
    assert {port_a, port_b} <= set(unity_session.PORT_RANGE)
    assert editors[0].env["UNITY_MCP_STATUS_DIR"] == str(dir_a)
    for editor in editors:
        port_file = editor._port_file()
        editor.stop()
        assert not port_file.exists() and editor.port is None
    assert port_a not in unity_session._ports_taken


def test_two_runs_on_one_pc_can_be_given_disjoint_bridge_ports():
    assert unity_session.port_range(None) == range(6410, 6500)
    assert unity_session.port_range("  ") == range(6410, 6500)
    first = unity_session.port_range("6410-6454")
    second = unity_session.port_range("6455-6499")
    assert len(first) == len(second) == 45 and not set(first) & set(second)
    assert unity_session.port_range("7000") == range(7000, 7001)
    for bad in ("x-y", "6500-6400", "80-90"):
        with pytest.raises(ValueError, match="FROGNANO_UNITY_PORTS"):
            unity_session.port_range(bad)


def test_project_hash_matches_the_bridge():
    # A status file written by the bridge on 2026-12-07 for this project.
    path = (
        "C:/Users/dungbt06/unity-harness/ue/s/rr-dev-a3-run-override-0-1-719579/Assets"
    )
    assert unity_session.project_hash(path) == "fd6b8959"


def test_session_refuses_an_mcp_server_on_another_editor(tmp_path):
    session = object.__new__(unity_session.UnitySession)
    session.workspace = tmp_path / "ws" / "a-run"
    session.config = UnityConfig(tool_timeout_sec=1)

    class Client:
        def __init__(self, root):
            self.root = root

        def read(self, uri, *, timeout):
            assert uri == "mcpforunity://project/info"
            return json.dumps({"success": True, "data": {"projectRoot": self.root}})

    session.client = Client(str(session.workspace).replace("\\", "/").upper())
    session._check_identity()
    session.client = Client(str(tmp_path / "ws" / "b-run"))
    with pytest.raises(unity_session.UnityError, match="not"):
        session._check_identity()


def test_docker_runtime_mounts_task_volumes(monkeypatch):
    runtime = object.__new__(DockerTaskRuntime)
    runtime.config = DockerConfig()
    runtime.pod_name = "c1"
    runtime.logger = SimpleNamespace(info=lambda *a, **k: None)
    runtime.task = {
        "repo_path": "/app",
        "docker_image": "image",
        "docker_volumes": ["C:\\ws\\Assets:/app/Assets"],
    }
    calls = []

    def fake(self, *arguments, timeout, input_bytes=None):
        calls.append(arguments)
        return SimpleNamespace(returncode=0, stdout=b"")

    monkeypatch.setattr(DockerTaskRuntime, "_docker", fake)
    monkeypatch.setattr(DockerTaskRuntime, "_running", lambda self: True)
    monkeypatch.setattr(DockerTaskRuntime, "_bootstrap_executor", lambda self: None)
    monkeypatch.setattr(DockerTaskRuntime, "_initialize", lambda self: None)
    runtime._create_pod()
    run = list(calls[0])
    assert run[run.index("--volume") + 1] == "C:\\ws\\Assets:/app/Assets"
    runtime.task.pop("docker_volumes")
    calls.clear()
    runtime._create_pod()
    assert "--volume" not in calls[0]


# --- tasks ----------------------------------------------------------------


def test_every_coin_arena_task_has_a_unity_instruction():
    task_dirs = sorted(p for p in TASKS.iterdir() if (p / "task.toml").is_file())
    assert len(task_dirs) == 10
    for task_dir in task_dirs:
        plain = (task_dir / "instruction.md").read_text(encoding="utf-8")
        unity = unity_instruction(
            {"tests_dir": str(task_dir / "tests"), "instruction": plain}
        )
        assert unity.split("\n\n")[0] == plain.split("\n\n")[0]
        assert "run_tests tool" in unity and "run-unity-tests" not in unity
        assert unity.split("\n\n")[-1] == plain.split("\n\n")[-1]


def test_unity_instruction_falls_back_to_a_note(tmp_path):
    task = {"tests_dir": str(tmp_path / "tests"), "instruction": "Fix it.\n"}
    assert unity_instruction(task).startswith("Fix it.\n\nA Unity Editor has this")


# --- comparison preset, removed test command, kept assets -------------------


def test_128k_unity_preset_differs_from_the_baseline_only_in_unity(monkeypatch):
    from dataclasses import asdict

    from frognano.config import load_config

    for name in (
        "FROGNANO_OUTPUT_ROOT",
        "FROGNANO_MODEL_NAME",
        "FROGNANO_MODEL_BASE_URL",
        "FROGNANO_TOKENIZER",
        "FROGNANO_LOCAL_TASKS",
        "FROGNANO_CACHE_DIR",
        "FROGNANO_UNITY_WORKSPACES",
        "UNITY_EDITOR_PATH",
    ):
        monkeypatch.delenv(name, raising=False)
    configs = TASKS.parents[1] / "configs"
    baseline = asdict(load_config(configs / "coin-arena-headless-128k.yaml"))
    unity = asdict(load_config(configs / "coin-arena-unity-128k.yaml"))
    assert {key for key in baseline if baseline[key] != unity[key]} == {
        "unity",
        "output_dir",
    }
    assert unity["turns_left"] is False and unity["unity"]["enabled"] is True
    assert (unity["max_steps"], unity["max_context_tokens"]) == (50, 122880)
    assert (unity["seeds_per_task"], unity["model"]["temperature"]) == (3, 0.6)
    assert "/usr/local/bin/run-unity-tests" in unity["unity"]["container_remove"]
    assert "/app/run-unity-tests" in unity["unity"]["container_remove"]
    # The verifier builds with the NuGet cache in this folder.
    assert not any(
        "/usr/lib/leaf-unity/cache".startswith(path.rstrip("/"))
        for path in unity["unity"]["container_remove"]
    )


def _unity_task(tmp_path):
    task_dir = tmp_path / "a1"
    (task_dir / "workspace" / "Assets" / "Prefabs").mkdir(parents=True)
    (task_dir / "workspace" / "Assets" / "Prefabs" / "P.prefab").write_text("v1")
    (task_dir / "workspace" / "Packages").mkdir()
    (task_dir / "workspace" / "Packages" / "manifest.json").write_text("{}")
    return {
        "instance_id": "a1",
        "tests_dir": str(task_dir / "tests"),
        "repo_path": "/app",
        "setup_commands": ["unpack workspace"],
    }


_RUN_IDS = itertools.count()


def _unity_extension(tmp_path, monkeypatch, task, **unity):
    config = _config(
        runtime="docker",
        output_dir=str(tmp_path / "out"),
        unity={"enabled": True, "workspace_root": str(tmp_path / "ws"), **unity},
    )
    extension = LeafExtension.open(config, task, f"0-1-{next(_RUN_IDS)}")
    monkeypatch.setattr(extension.session.editor, "stop", lambda: None)
    return extension


def test_listed_paths_are_removed_by_the_last_setup_command(tmp_path, monkeypatch):
    task = _unity_task(tmp_path)
    extension = _unity_extension(
        tmp_path,
        monkeypatch,
        task,
        container_remove=["/usr/local/bin/run-unity-tests", "/app/it's here"],
    )
    overrides = extension.task_overrides()
    assert overrides["setup_commands"] == [
        "unpack workspace",
        "rm -rf -- /usr/local/bin/run-unity-tests '/app/it'\"'\"'s here'",
    ]
    assert task["setup_commands"] == ["unpack workspace"]
    extension.close()

    plain = _unity_extension(tmp_path, monkeypatch, task)
    assert "setup_commands" not in plain.task_overrides()
    plain.close()
    for bad in ("run-unity-tests", "/", "relative/path"):
        with pytest.raises(ValueError, match="absolute"):
            UnityConfig.from_dict({"container_remove": [bad]})


def test_final_assets_are_kept_next_to_the_trajectory(tmp_path, monkeypatch):
    task = _unity_task(tmp_path)
    kept = tmp_path / "out" / "trajectories" / "a1" / "assets_seed-2"
    for content in ("fixed by attempt 1", "fixed by attempt 2"):
        extension = _unity_extension(tmp_path, monkeypatch, task)
        workspace = extension.session.workspace
        (workspace / "Assets" / "Prefabs" / "P.prefab").write_text(content)
        trajectory = {"instance_id": "a1", "seed": 2}
        extension.annotate(trajectory)
        assert trajectory["leaf_extension"]["final_assets"] == "assets_seed-2"
        copied = kept / "Prefabs" / "P.prefab"
        # Copied when the session closes, not when the trajectory is annotated.
        assert not copied.exists() or copied.read_text() != content
        extension.close()
        assert copied.read_text() == content
        assert not workspace.exists()
    # The task's own project is never the one that is changed or copied from.
    source = tmp_path / "a1" / "workspace" / "Assets" / "Prefabs" / "P.prefab"
    assert source.read_text() == "v1"


def test_assets_are_not_kept_without_a_trajectory_or_when_switched_off(
    tmp_path, monkeypatch
):
    task = _unity_task(tmp_path)
    failed = _unity_extension(tmp_path, monkeypatch, task)
    failed.close()  # the attempt died before the agent returned a trajectory
    off = _unity_extension(tmp_path, monkeypatch, task, keep_assets=False)
    trajectory = {"instance_id": "a1", "seed": 0}
    off.annotate(trajectory)
    off.close()
    assert "final_assets" not in trajectory["leaf_extension"]
    assert not (tmp_path / "out").exists()


def test_a_failed_assets_copy_does_not_fail_the_episode(tmp_path, monkeypatch):
    extension = _unity_extension(tmp_path, monkeypatch, _unity_task(tmp_path))
    extension.annotate({"instance_id": "a1", "seed": 0})

    def refuse(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(unity_session.shutil, "copytree", refuse)
    extension.close()
    assert not extension.session.workspace.exists()


def test_cleanup_waits_for_a_file_the_dying_editor_still_holds(tmp_path, monkeypatch):
    log = tmp_path / "a1-run.editor.log"
    log.write_text("editor log")
    real_unlink, failures = Path.unlink, []

    def locked_twice(self, missing_ok=False):
        if self == log and len(failures) < 2:
            failures.append(self)
            raise PermissionError(32, "being used by another process")
        return real_unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", locked_twice)
    monkeypatch.setattr(unity_session.time, "sleep", lambda seconds: None)
    assert unity_session.remove_path(log) is True
    assert len(failures) == 2 and not log.exists()
    # Still locked after every attempt: reported, not raised.
    log.write_text("editor log")
    failures.clear()
    monkeypatch.setattr(
        Path, "unlink", lambda self, missing_ok=False: (_ for _ in ()).throw(OSError())
    )
    assert unity_session.remove_path(log, attempts=3) is False
    assert unity_session.remove_path(tmp_path / "never-existed") is False


def test_a_failed_cleanup_does_not_replace_the_episode_result(tmp_path, monkeypatch):
    task = _unity_task(tmp_path)
    extension = _unity_extension(tmp_path, monkeypatch, task)
    workspace = extension.session.workspace
    log = workspace.parent / f"{workspace.name}.editor.log"
    log.write_text("editor log")
    monkeypatch.setattr(unity_session.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(
        Path,
        "unlink",
        lambda self, missing_ok=False: (_ for _ in ()).throw(PermissionError(32, "x")),
    )
    extension.close()  # the runner calls this in `finally`: it must not raise
    assert not workspace.exists() and log.exists()

    def explode():
        raise RuntimeError("taskkill is gone")

    broken = _unity_extension(tmp_path, monkeypatch, task)
    monkeypatch.setattr(broken.session, "close", explode)
    broken.close()


# --- p4-e2e findings (2026-12-04) -------------------------------------------


def test_paths_of_the_session_that_built_the_library_seed_are_hidden_too():
    toolbox, _ = _toolbox()
    stale = "C:/ws/a1-0-1-079bfd/Assets/Scripts/AssetConfigLoader.cs:33"
    observation = toolbox._localize(
        f"at Build in {stale}\nalso C:\\ws\\other-run\\Assets\\X.cs:1 and "
        "C:\\\\ws\\\\third\\\\Assets\\\\Y.cs and c:/WS/Upper/Assets/Z.cs"
    )
    assert observation == (
        "at Build in /app/Assets/Scripts/AssetConfigLoader.cs:33\n"
        "also /app\\Assets\\X.cs:1 and /app\\\\Assets\\\\Y.cs and /app/Assets/Z.cs"
    )
    # Paths outside the workspace root are not touched.
    assert toolbox._localize("C:/elsewhere/a/b.cs") == "C:/elsewhere/a/b.cs"


def test_session_copy_skips_generated_folders_only_at_the_project_root(tmp_path):
    source = tmp_path / "task" / "workspace"
    for relative in (
        "Assets/Plugins/obj/keep.txt",
        "Assets/Docs/Logs/keep.txt",
        "Assets/Tools/Helper.csproj",
        "Library/drop.txt",
        "Logs/drop.txt",
        "Root.sln",
    ):
        path = source / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x")
    (source / "Packages").mkdir()
    (source / "Packages" / "manifest.json").write_text("{}")
    dest = tmp_path / "ws"
    unity_session.prepare_workspace(source, dest, UnityConfig(enabled=True))
    assert (dest / "Assets" / "Plugins" / "obj" / "keep.txt").is_file()
    assert (dest / "Assets" / "Docs" / "Logs" / "keep.txt").is_file()
    assert (dest / "Assets" / "Tools" / "Helper.csproj").is_file()
    assert not (dest / "Library").exists() and not (dest / "Logs").exists()
    assert not (dest / "Root.sln").exists()


def test_an_editor_path_that_does_not_exist_is_an_error(tmp_path, monkeypatch):
    monkeypatch.delenv("UNITY_EDITOR_PATH", raising=False)
    missing = str(tmp_path / "Unity.exe")
    with pytest.raises(unity_session.UnityError, match="not found at"):
        unity_session.find_editor(UnityConfig(editor_path=missing))
    monkeypatch.setenv("UNITY_EDITOR_PATH", missing)
    with pytest.raises(unity_session.UnityError, match="not found at"):
        unity_session.find_editor(UnityConfig())
    real = tmp_path / "Editor.exe"
    real.write_text("")
    assert unity_session.find_editor(UnityConfig(editor_path=str(real))) == real


# --- added 2026-12-07: tests read-only, keypoint messages, prefab fields ------


def test_writes_to_the_tests_are_refused_and_counted(monkeypatch):
    toolbox, _ = _toolbox()
    environment, sent = _environment(monkeypatch, toolbox=toolbox)
    for path in (
        "/app/Assets/Tests/Visible/VisibleKeypointTests.cs",
        "Assets/Tests/TestKit/Spec.cs",
        "./assets/tests/x.cs",
        "/app/Assets/Scripts/../Tests/y.cs",
    ):
        observation = environment.execute("Edit", {"file_path": path})
        assert observation.startswith("ERROR: Assets/Tests is read-only")
    assert environment.tests_write_blocked == 4 and sent == []
    environment.execute("Write", {"file_path": "/app/Assets/TestsExtra/a.cs"})
    environment.execute("Read", {"file_path": "/app/Assets/Tests/Spec.cs"})
    assert sent == ["Write", "Read"] and environment.tests_write_blocked == 4


def test_tests_digest_sees_any_change(tmp_path):
    from frognano.harness.leaf_unity.environment import tests_digest

    assert tests_digest(tmp_path) is None
    folder = tmp_path / "Assets" / "Tests"
    folder.mkdir(parents=True)
    (folder / "A.cs").write_text("a", encoding="utf-8")
    before = tests_digest(tmp_path)
    (folder / "A.cs").write_text("b", encoding="utf-8")
    assert tests_digest(tmp_path) != before


def test_keypoint_messages_are_not_cut_at_400_characters():
    state = ", ".join(f'"k{i}":"{i}"' for i in range(60))
    line = (
        'KEYPOINT_FAILED {"keypoint":"coin_collect","actual":"1","state":{'
        + state
        + "}}"
    )
    other = "x" * 900
    data = {
        "status": "succeeded",
        "result": {
            "summary": {"total": 2, "passed": 0, "failed": 2},
            "results": [
                {"fullName": "T.A", "state": "Failed", "message": line},
                {"fullName": "T.B", "state": "Failed", "message": other},
            ],
        },
    }
    text = _format_tests("PlayMode", data)
    assert line in text and "x" * 400 in text and "x" * 401 not in text


def test_get_info_with_target_reads_field_values(tmp_path):
    from frognano.harness.leaf_unity.prefab_fields import describe_object

    guid = "0123456789abcdef0123456789abcdef"
    (tmp_path / "Assets" / "Scripts").mkdir(parents=True)
    (tmp_path / "Assets" / "Scripts" / "Coin.cs.meta").write_text(
        f"fileFormatVersion: 2\nguid: {guid}\n", encoding="utf-8"
    )
    prefab = f"""%YAML 1.1
%TAG !u! tag:unity3d.com,2011:
--- !u!1 &10
GameObject:
  m_Component:
  - component: {{fileID: 40}}
  m_Layer: 0
  m_Name: Block
  m_TagString: Untagged
  m_IsActive: 1
--- !u!4 &40
Transform:
  m_GameObject: {{fileID: 10}}
  m_LocalPosition: {{x: 0, y: 0, z: 0}}
  m_Father: {{fileID: 0}}
--- !u!1 &11
GameObject:
  m_Component:
  - component: {{fileID: 41}}
  - component: {{fileID: 61}}
  - component: {{fileID: 114}}
  m_Layer: 0
  m_Name: Coin (1)
  m_TagString: Untagged
  m_IsActive: 1
--- !u!4 &41
Transform:
  m_GameObject: {{fileID: 11}}
  m_LocalPosition: {{x: 1, y: 2, z: 0}}
  m_Father: {{fileID: 40}}
--- !u!61 &61
BoxCollider2D:
  m_GameObject: {{fileID: 11}}
  m_Enabled: 1
  m_IsTrigger: 1
--- !u!114 &114
MonoBehaviour:
  m_GameObject: {{fileID: 11}}
  m_Enabled: 1
  m_Script: {{fileID: 11500000, guid: {guid}, type: 3}}
  m_Collider2D: {{fileID: 61}}
  m_UseOnTriggerEnter2D: 0
"""
    (tmp_path / "Assets" / "Block.prefab").write_text(prefab, encoding="utf-8")
    text = describe_object(tmp_path, "Assets/Block.prefab", "Coin (1)")
    assert "GameObject Block/Coin (1) (fileID 11, line 16)" in text
    assert "MonoBehaviour (Coin) (fileID 114" in text
    assert "m_UseOnTriggerEnter2D: 0" in text
    assert "m_Collider2D: {fileID: 61} -> BoxCollider2D on Block/Coin (1)" in text
    by_path = describe_object(tmp_path, "Assets/Block.prefab", "Block/Coin (1)")
    assert by_path.splitlines()[1:] == text.splitlines()[1:]
    missing = describe_object(tmp_path, "Assets/Block.prefab", "coin")
    assert missing.startswith("No object 'coin'") and "Block/Coin (1)" in missing

    toolbox, session = _toolbox()
    session.workspace = str(tmp_path)
    answer = toolbox.execute(
        "manage_prefabs",
        {
            "action": "get_info",
            "prefab_path": "/app/Assets/Block.prefab",
            "target": "Coin (1)",
        },
    )
    assert "m_UseOnTriggerEnter2D: 0" in answer
    assert "manage_prefabs" not in session.names()


def test_thinking_cutoffs_reach_the_trajectory(tmp_path, monkeypatch):
    # model.retry_thinking_cutoff: the cut answers are not in the messages, so
    # leaf_extension is the only record of them.
    record = {"turn": 3, "reasoning_chars": 9, "retry_tool_calls": 1}
    inner = SimpleNamespace(complete=lambda m, *, tools: "r", thinking_cutoffs=[record])
    assert ExtendedChatClient(inner).thinking_cutoffs == [record]
    assert ExtendedChatClient(SimpleNamespace()).thinking_cutoffs == []
    extension = _unity_extension(tmp_path, monkeypatch, _unity_task(tmp_path))
    extension.attach(SimpleNamespace(client=inner))
    trajectory = {"instance_id": "a1", "seed": 0}
    extension.annotate(trajectory)
    extension.close()
    assert trajectory["leaf_extension"]["thinking_cutoffs"] == [record]


def test_read_notes_are_stripped_from_edits_copied_from_a_read(monkeypatch):
    toolbox, _ = _toolbox()
    seen = []
    monkeypatch.setattr(leaf_environment.LeafEnvironment, "_provision", lambda self: 0)
    monkeypatch.setattr(
        leaf_environment.LeafEnvironment,
        "_execute",
        lambda self, name, arguments: (seen.append(dict(arguments)) or "ran", 0),
    )
    runtime = SimpleNamespace(
        task={"repo_path": "/app"},
        logger=SimpleNamespace(warning=lambda *a, **k: None),
        get_task_instruction=lambda: "Fix it.\n",
    )
    environment = ExtendedLeafEnvironment(
        runtime, toolbox=toolbox, read_annotations=True
    )
    copied = '  const string L = "Grounds";  // [harness] no layer named "Grounds"'
    environment.execute(
        "Edit",
        {
            "file_path": "/app/Assets/A.cs",
            "old_string": copied,
            "new_string": copied.replace('Grounds";', 'Ground";'),
        },
    )
    assert seen[-1]["old_string"] == '  const string L = "Grounds";'
    assert seen[-1]["new_string"] == '  const string L = "Ground";'
    assert environment.read_notes["stripped"] == 1
    off = ExtendedLeafEnvironment(runtime, toolbox=toolbox)
    off.execute(
        "Edit",
        {"file_path": "/app/Assets/A.cs", "old_string": copied, "new_string": "x"},
    )
    assert seen[-1]["old_string"] == copied
